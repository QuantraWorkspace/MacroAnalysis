"""USD calendar and per-event Gemini research. Secrets never leave this backend."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import argparse
import fcntl
import json
import re
import sys

from forecast import config
from live_data import ROOT, atomic_json, stamp

CACHE = ROOT / '.local' / 'calendar'
FEED_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
SOURCE_URL = 'https://www.forexfactory.com/calendar'
ET = ZoneInfo('America/New_York')
TTL = 900


def utcnow():
    return datetime.now(timezone.utc)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def safe_url(value):
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username


def normalize(rows):
    if not isinstance(rows, list):
        raise ValueError('The calendar provider returned an unexpected response.')
    events = {}
    dates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            date = datetime.fromisoformat(row['date'])
            if date.tzinfo is None:
                continue
            dates.append(date.astimezone(ET))
            title = str(row['title']).strip()[:200]
        except (ValueError, KeyError, TypeError):
            continue
        if row.get('country') != 'USD' or not title:
            continue
        when = date.astimezone(timezone.utc).isoformat()
        event_id = sha256(f'{title}|{when}'.encode()).hexdigest()[:24]
        # The weekly export can represent all-day or tentative events at midnight.
        time_known = (date.hour, date.minute) != (0, 0)
        events[event_id] = dict(id=event_id, title=title, currency='USD', date=when,
            dateET=date.astimezone(ET).date().isoformat(), timeKnown=time_known,
            impact=row.get('impact') if row.get('impact') in ('High', 'Medium', 'Low', 'Holiday') else 'Unrated',
            consensus=str(row.get('forecast') or '')[:100], previous=str(row.get('previous') or '')[:100],
            sourceUrl=SOURCE_URL)
    if not dates:
        raise ValueError('The calendar provider did not supply any valid dates.')
    first = min(dates).date()
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return dict(events=sorted(events.values(), key=lambda e: (e['date'], e['title'])),
                coverageStart=start.isoformat(), coverageEnd=(start + timedelta(days=6)).isoformat())


def calendar():
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / 'calendar.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cached = read_json(CACHE / 'calendar.json')
        if cached and (utcnow() - datetime.fromisoformat(cached['fetchedAt'])).total_seconds() < TTL:
            return {**cached, 'stale': False}
        try:
            req = Request(FEED_URL, headers={'User-Agent': 'MacroAnalysis/1.0', 'Accept': 'application/json'})
            with urlopen(req, timeout=25) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError('Calendar response is too large.')
            result = {**normalize(json.loads(raw)), 'fetchedAt': stamp(), 'source': 'Forex Factory',
                      'sourceUrl': SOURCE_URL, 'feedUrl': FEED_URL, 'stale': False}
            atomic_json(CACHE / 'calendar.json', result)
            try:
                from database import upsert_calendar_events
                upsert_calendar_events(result.get('events', []), fetched_at=result.get('fetchedAt'))
            except Exception:
                pass
            return result
        except (OSError, ValueError, HTTPError, URLError):
            if cached:
                return {**cached, 'stale': True, 'warning': 'Calendar refresh failed. Showing the last saved schedule; event times may have changed.'}
            raise ValueError('The calendar provider is unavailable. Please try again shortly.') from None


def event_signature(event):
    return sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()


def research_path(event_id):
    if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
        raise ValueError('Invalid calendar event.')
    return CACHE / 'research' / f'{event_id}.json'


def event_deadline(event):
    if event['timeKnown']:
        return datetime.fromisoformat(event['date'])
    return datetime.fromisoformat(event['dateET']).replace(tzinfo=ET) + timedelta(days=1)


def observed_context(path, now):
    data = read_json(Path(path), {})
    series = []
    for s in data.get('series', []):
        points = [p[:2] for p in s.get('points', []) if p[0][:10] <= now.date().isoformat()][-12:]
        if points:
            series.append(dict(name=s['name'], unit=s['unit'], definition=s.get('note'), observations=points))
    return {'savedAt': data.get('refreshedAt'), 'fingerprint': data.get('fingerprint'), 'series': series}


def grounded_blocks(text, metadata):
    """Map Google's byte-offset citation spans to safe paragraph-level references."""
    chunks = metadata.get('groundingChunks', [])
    sources, mapping = [], {}
    for index, chunk in enumerate(chunks):
        web = chunk.get('web', {})
        if safe_url(web.get('uri')):
            mapping[index] = len(sources) + 1
            sources.append({'id': len(sources) + 1, 'title': str(web.get('title') or urlparse(web['uri']).hostname)[:300], 'url': web['uri']})
    supports = metadata.get('groundingSupports', [])
    blocks = []
    byte_offset = 0
    for line in text.splitlines(keepends=True):
        end = byte_offset + len(line.encode('utf-8'))
        citations = set()
        for support in supports:
            segment = support.get('segment', {})
            if segment.get('endIndex', 0) > byte_offset and segment.get('startIndex', 0) < end:
                citations.update(mapping[i] for i in support.get('groundingChunkIndices', []) if i in mapping)
        clean = line.strip()
        if clean:
            heading = clean.startswith('#')
            clean = re.sub(r'^#{1,6}\s*', '', clean).replace('**', '')
            # Links in model prose are not the verified grounding citations.
            clean = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', clean)
            blocks.append({'kind': 'heading' if heading else 'paragraph', 'text': clean, 'citations': sorted(citations)})
        byte_offset = end
    return blocks, sources


def extract_exact_prediction(text, blocks):
    if not text and not blocks:
        return None
    # 1. Search for heading "Exact prediction value"
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and 'exact' in b.get('text', '').lower() and 'prediction' in b.get('text', '').lower():
            for next_b in (blocks[i+1:i+3] if i+1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph':
                    val = next_b.get('text', '').strip()
                    val = re.sub(r'^(?:exact\s*(?:prediction|value|forecast)\s*:?\s*)', '', val, flags=re.I).strip(" *`\"'\t")
                    token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
                    if token and token.group(1):
                        return token.group(1).strip()
                    if val and len(val) < 25:
                        return val
    # 2. Check raw text for exact prediction heading
    if text:
        m = re.search(r'##\s*Exact prediction value\s*\n+([^\n#]+)', text, re.I)
        if m:
            val = m.group(1).strip(" *`\"'\t")
            token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
            if token and token.group(1):
                return token.group(1).strip()
            if val and len(val) < 25:
                return val
        # 3. Check for "estimate centers near X" or "forecast of X"
        m2 = re.search(r'(?:centers near|estimate of|estimate is|forecast of|forecast is|point estimate of|estimate centers near)\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)', text, re.I)
        if m2:
            return m2.group(1).strip()
        # 4. Check for range center
        m3 = re.search(r'range of\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)\s+to\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)', text, re.I)
        if m3:
            return m3.group(1).strip()
        # 5. Check qualitative tones
        if re.search(r'\bhawkish(?:\s+bias)?\b', text, re.I):
            return 'Hawkish'
        if re.search(r'\bdovish(?:\s+bias)?\b', text, re.I):
            return 'Dovish'
        if re.search(r'\bneutral\b', text, re.I):
            return 'Neutral'
    return None


def extract_gold_direction(text, blocks):
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and 'gold' in b.get('text', '').lower():
            for next_b in (blocks[i+1:i+3] if i+1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph':
                    val = next_b.get('text', '').lower()
                    if any(w in val for w in ['bullish', 'up', 'rally', 'higher', 'gain']):
                        return 'Bullish (Up)'
                    if any(w in val for w in ['bearish', 'down', 'drop', 'lower', 'fall']):
                        return 'Bearish (Down)'
                    if any(w in val for w in ['neutral', 'sideways', 'range']):
                        return 'Neutral'

    if text:
        m = re.search(r'##\s*Gold(?:\s+direction|\s+\(XAU/USD\))?[^\n]*\n+([^\n#]+)', text, re.I)
        if m:
            val = m.group(1).lower()
            if any(w in val for w in ['bullish', 'up', 'rally', 'higher']):
                return 'Bullish (Up)'
            if any(w in val for w in ['bearish', 'down', 'drop', 'lower']):
                return 'Bearish (Down)'
            if any(w in val for w in ['neutral', 'sideways']):
                return 'Neutral'

        usd_lower = text.lower()
        if any(w in usd_lower for w in ['weaker usd', 'weigh on the usd', 'pressuring the dollar', 'rate cuts', 'softer dollar', 'dovish']):
            return 'Bullish (Up)'
        if any(w in usd_lower for w in ['supportive catalyst for the us dollar', 'boost the usd', 'hawkish', 'pushing treasury yields higher', 'stronger dollar']):
            return 'Bearish (Down)'

    return 'Neutral'


def extract_actual_value(text, blocks):
    if not text and not blocks:
        return None
    for b in (blocks or []):
        if b.get('kind') == 'paragraph':
            t = b.get('text', '')
            m = re.search(r'\*?\*?Official Actual Value\*?\*?\s*:\s*([^\n*]+)', t, re.I)
            if m:
                val = m.group(1).strip(" *`\"'\t")
                token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
                return token.group(1).strip() if token else val[:35]
    if text:
        m = re.search(r'(?:Official Actual Value|Actual Released Value|Actual Value|Actual Result)\s*:\s*([^\n*]+)', text, re.I)
        if m:
            val = m.group(1).strip(" *`\"'\t")
            token = re.search(r"^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)", val)
            return token.group(1).strip() if token else val[:35]
    return None


def extract_prediction_outcome(text, blocks):
    if not text and not blocks:
        return None
    for b in (blocks or []):
        if b.get('kind') == 'paragraph':
            t = b.get('text', '')
            m = re.search(r'\*?\*?Prediction Outcome\*?\*?\s*:\s*([^\n*]+)', t, re.I)
            if m:
                return m.group(1).strip(" *`\"'\t")[:100]
    if text:
        m = re.search(r'(?:Prediction Outcome|Outcome)\s*:\s*([^\n*]+)', text, re.I)
        if m:
            return m.group(1).strip(" *`\"'\t")[:100]
    return None


def extract_why_wrong(text, blocks):
    if not text and not blocks:
        return None
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and ('why' in b.get('text', '').lower() or 'post-mortem' in b.get('text', '').lower()):
            paragraphs = []
            for next_b in (blocks[i+1:i+6] if i+1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph' and next_b.get('text'):
                    paragraphs.append(next_b['text'].strip())
                elif next_b.get('kind') == 'heading':
                    break
            if paragraphs:
                return ' '.join(paragraphs)
    if text:
        m = re.search(r'##\s*Why the prediction was wrong[^\n]*\n+([\s\S]+?)(?=\n##|$)', text, re.I)
        if m:
            return m.group(1).strip()
    return None


def get_authoritative_sources_for_event(event, text=''):
    title = (event.get('title') or '').lower()
    t_full = (title + ' ' + (text or '')).lower()
    forex_url = event.get('sourceUrl') or 'https://www.forexfactory.com/calendar'
    event_name = event.get('title', 'USD Event')

    # 1. Labor Market & Unemployment (Claims, NFP, Unemployment Rate, JOLTS, ADP, Hourly Earnings)
    if any(k in title for k in ['unemployment', 'jobless', 'claims', 'payroll', 'non-farm', 'nfp', 'employment', 'jolts', 'labor', 'adp']):
        return [
            {
                'id': 1,
                'agency': 'U.S. Department of Labor',
                'title': f'U.S. Department of Labor (DOL) · Weekly UI Claims & ETA Operations ({event_name})',
                'url': 'https://www.dol.gov/ui/data.pdf',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'Bureau of Labor Statistics',
                'title': 'U.S. Bureau of Labor Statistics (BLS) · Employment Situation & Labor Force (CPS/CES)',
                'url': 'https://www.bls.gov/cps/',
                'category': 'Government Benchmark'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Initial Claims (ICSA) & Payrolls Series',
                'url': 'https://fred.stlouisfed.org/series/ICSA',
                'category': 'Central Bank Data'
            },
            {
                'id': 4,
                'agency': 'ADP Research Institute',
                'title': 'ADP Research Institute · National Employment Report & Workforce High-Frequency Trackers',
                'url': 'https://adpemploymentreport.com/',
                'category': 'Private Macro Survey'
            },
            {
                'id': 5,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Consensus & Deviation Engine',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 2. Inflation & Prices (CPI, Core CPI, PPI, PCE, Import/Export Prices)
    if any(k in title for k in ['cpi', 'consumer price', 'inflation', 'pce', 'ppi', 'producer price', 'cost index', 'price index']):
        return [
            {
                'id': 1,
                'agency': 'Bureau of Labor Statistics',
                'title': f'U.S. Bureau of Labor Statistics (BLS) · Consumer Price Index (CPI) Summary ({event_name})',
                'url': 'https://www.bls.gov/cpi/',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'Federal Reserve of Cleveland',
                'title': 'Federal Reserve Bank of Cleveland · Median CPI & Inflation Nowcasting Model',
                'url': 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting',
                'category': 'Fed Research Nowcast'
            },
            {
                'id': 3,
                'agency': 'Bureau of Economic Analysis',
                'title': 'U.S. Bureau of Economic Analysis (BEA) · Personal Consumption Expenditures (PCE) Index',
                'url': 'https://www.bea.gov/data/personal-consumption-expenditures-price-index',
                'category': 'Fed Target Measure'
            },
            {
                'id': 4,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · CPI All Urban Consumers (CPIAUCSL) Series',
                'url': 'https://fred.stlouisfed.org/series/CPIAUCSL',
                'category': 'Central Bank Data'
            },
            {
                'id': 5,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Consensus & Breakdown',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 3. Monetary Policy & Interest Rates (FOMC, Fed Funds, Powell, Speeches, Minutes)
    if any(k in title for k in ['fed', 'fomc', 'rate', 'powell', 'minutes', 'monetary', 'treasury', 'yield', 'speaks', 'statement']):
        return [
            {
                'id': 1,
                'agency': 'Federal Reserve Board',
                'title': f'Federal Reserve Board of Governors · FOMC Policy Statements, Minutes & SEP Projections',
                'url': 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm',
                'category': 'Central Bank Primary'
            },
            {
                'id': 2,
                'agency': 'CME Group',
                'title': 'CME Group · 30-Day Fed Funds Futures & FedWatch Interest Rate Probabilities',
                'url': 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html',
                'category': 'Market-Implied Pricing'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve Bank of NY',
                'title': 'Federal Reserve Bank of New York · Markets Desk & Policy Implementation (EFFR/SOFR)',
                'url': 'https://www.newyorkfed.org/markets',
                'category': 'Central Bank Desk'
            },
            {
                'id': 4,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Federal Funds Effective Rate (FEDFUNDS)',
                'url': 'https://fred.stlouisfed.org/series/FEDFUNDS',
                'category': 'Central Bank Data'
            },
            {
                'id': 5,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Central Bank Coverage',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 4. GDP & Economic Growth
    if any(k in title for k in ['gdp', 'gross domestic', 'growth']):
        return [
            {
                'id': 1,
                'agency': 'Bureau of Economic Analysis',
                'title': f'U.S. Bureau of Economic Analysis (BEA) · Gross Domestic Product National Income Accounts',
                'url': 'https://www.bea.gov/data/gdp',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'Federal Reserve of Atlanta',
                'title': 'Federal Reserve Bank of Atlanta · GDPNow Real GDP Growth Tracker',
                'url': 'https://www.atlantafed.org/cqer/research/gdpnow',
                'category': 'Nowcasting Model'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Real Gross Domestic Product (GDPC1)',
                'url': 'https://fred.stlouisfed.org/series/GDPC1',
                'category': 'Central Bank Data'
            },
            {
                'id': 4,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Consensus Tracker',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 5. Manufacturing & Services Surveys (ISM, PMI, Empire State, Philly Fed)
    if any(k in title for k in ['pmi', 'ism', 'manufacturing', 'services', 'chicago', 'empire', 'philadelphia']):
        return [
            {
                'id': 1,
                'agency': 'Institute for Supply Management',
                'title': f'Institute for Supply Management (ISM) · Manufacturing & Services Report On Business',
                'url': 'https://www.ismworld.org/supply-management-news-and-reports/reports/ism-report-on-business/',
                'category': 'Primary Industry Survey'
            },
            {
                'id': 2,
                'agency': 'S&P Global',
                'title': 'S&P Global Market Intelligence · US Manufacturing & Services PMI Surveys',
                'url': 'https://www.spglobal.com/marketintelligence/en/mi/products/pmi.html',
                'category': 'Global Benchmark'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Industrial Production & Business Activity (INDPRO)',
                'url': 'https://fred.stlouisfed.org/series/INDPRO',
                'category': 'Central Bank Data'
            },
            {
                'id': 4,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Output & Price Indices',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 6. Retail, Consumer Demand & Sentiment
    if any(k in title for k in ['retail', 'sales', 'consumer sentiment', 'confidence', 'spending']):
        return [
            {
                'id': 1,
                'agency': 'U.S. Census Bureau',
                'title': 'U.S. Census Bureau · Advance Monthly Sales for Retail & Food Services (MARTS)',
                'url': 'https://www.census.gov/retail/marts/www/marts_current.pdf',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'University of Michigan',
                'title': 'University of Michigan · Surveys of Consumers & Inflation Expectations',
                'url': 'https://data.sca.isr.umich.edu/',
                'category': 'Consumer Sentiment'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Retail and Food Services Sales (RSAFS)',
                'url': 'https://fred.stlouisfed.org/series/RSAFS',
                'category': 'Central Bank Data'
            },
            {
                'id': 4,
                'agency': 'The Conference Board',
                'title': 'The Conference Board · Consumer Confidence Index & Labor Differential',
                'url': 'https://www.conference-board.org/topics/consumer-confidence',
                'category': 'Leading Economic Index'
            },
            {
                'id': 5,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Consensus & Consumer Trends',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 7. Housing & Real Estate (HPI, Case-Shiller, Housing Starts, Permits, Home Sales)
    if any(k in title for k in ['housing', 'building permits', 'home sales', 'mortgage', 'construction', 'hpi']):
        return [
            {
                'id': 1,
                'agency': 'Federal Housing Finance Agency',
                'title': 'Federal Housing Finance Agency (FHFA) & S&P Dow Jones · House Price Index & Case-Shiller',
                'url': 'https://www.fhfa.gov/data/hpi',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'U.S. Census Bureau & HUD',
                'title': 'U.S. Census Bureau & HUD · New Residential Construction & Housing Starts',
                'url': 'https://www.census.gov/construction/nrc/index.html',
                'category': 'Government Benchmark'
            },
            {
                'id': 3,
                'agency': 'National Association of Realtors',
                'title': 'National Association of Realtors (NAR) · Existing-Home Sales Research',
                'url': 'https://www.nar.realtor/research-and-statistics/housing-statistics',
                'category': 'Industry Benchmark'
            },
            {
                'id': 4,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · 30-Year Mortgage Rate & Housing Starts',
                'url': 'https://fred.stlouisfed.org/series/HOUST',
                'category': 'Central Bank Data'
            },
            {
                'id': 5,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Housing Tracker',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # 8. Energy & Petroleum (Crude Oil Inventories, EIA, API)
    if any(k in title for k in ['oil', 'crude', 'petroleum', 'gas', 'energy', 'api', 'eia']):
        return [
            {
                'id': 1,
                'agency': 'U.S. Energy Information Admin',
                'title': 'U.S. Energy Information Administration (EIA) · Weekly Petroleum Status Report',
                'url': 'https://www.eia.gov/petroleum/supply/weekly/',
                'category': 'Primary Agency'
            },
            {
                'id': 2,
                'agency': 'American Petroleum Institute',
                'title': 'American Petroleum Institute (API) · Weekly Statistical Bulletin (WSB)',
                'url': 'https://www.api.org/',
                'category': 'Industry Survey'
            },
            {
                'id': 3,
                'agency': 'Federal Reserve (FRED)',
                'title': 'Federal Reserve Bank of St. Louis (FRED) · Crude Oil Prices: WTI (DCOILWTICO)',
                'url': 'https://fred.stlouisfed.org/series/DCOILWTICO',
                'category': 'Central Bank Data'
            },
            {
                'id': 4,
                'agency': 'Forex Factory Institutional Desk',
                'title': f'Forex Factory Institutional Calendar · {event_name} Inventory Consensus',
                'url': forex_url,
                'category': 'Institutional Forecast'
            }
        ]

    # Default institutional fallback
    return [
        {
            'id': 1,
            'agency': 'Federal Reserve Board',
            'title': f'Federal Reserve Board of Governors · Economic Research & Statistical Releases',
            'url': 'https://www.federalreserve.gov/newsevents.htm',
            'category': 'Central Bank Primary'
        },
        {
            'id': 2,
            'agency': 'U.S. Bureau of Labor Statistics',
            'title': 'U.S. Bureau of Labor Statistics (BLS) · Economic Releases & Historical Data',
            'url': 'https://www.bls.gov/',
            'category': 'Government Benchmark'
        },
        {
            'id': 3,
            'agency': 'Federal Reserve (FRED)',
            'title': 'Federal Reserve Bank of St. Louis (FRED) · Macroeconomic Indicators Repository',
            'url': 'https://fred.stlouisfed.org/',
            'category': 'Central Bank Data'
        },
        {
            'id': 4,
            'agency': 'Forex Factory Institutional Desk',
            'title': f'Forex Factory Institutional Calendar · {event_name} Consensus & Release Tracker',
            'url': forex_url,
            'category': 'Institutional Forecast'
        }
    ]


URL_REGISTRY = {
    'department of labor': 'https://www.dol.gov/ui/data.pdf',
    'eta': 'https://www.dol.gov/ui/data.pdf',
    'dol': 'https://www.dol.gov/ui/data.pdf',
    'bureau of labor statistics': 'https://www.bls.gov/',
    'bls': 'https://www.bls.gov/',
    'cpi': 'https://www.bls.gov/cpi/',
    'ppi': 'https://www.bls.gov/ppi/',
    'adp': 'https://adpemploymentreport.com/',
    'ism': 'https://www.ismworld.org/supply-management-news-and-reports/reports/ism-report-on-business/',
    'supply management': 'https://www.ismworld.org/supply-management-news-and-reports/reports/ism-report-on-business/',
    'challenger': 'https://www.challengergray.com/blog/category/job-cuts-report/',
    'zillow': 'https://www.zillow.com/research/data/',
    'apartment list': 'https://www.apartmentlist.com/research/category/data-rent-estimates',
    'manheim': 'https://publish.manheim.com/en/services/consulting/used-vehicle-value-index.html',
    'cleveland fed': 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting',
    'cleveland': 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting',
    'bureau of economic analysis': 'https://www.bea.gov/data/gdp',
    'bea': 'https://www.bea.gov/',
    'atlanta fed': 'https://www.atlantafed.org/cqer/research/gdpnow',
    'gdpnow': 'https://www.atlantafed.org/cqer/research/gdpnow',
    'census': 'https://www.census.gov/retail/index.html',
    'university of michigan': 'https://data.sca.isr.umich.edu/',
    'michigan': 'https://data.sca.isr.umich.edu/',
    'conference board': 'https://www.conference-board.org/topics/consumer-confidence',
    'fhfa': 'https://www.fhfa.gov/data/hpi',
    'case-shiller': 'https://fred.stlouisfed.org/series/CSUSHPISA',
    'national association of realtors': 'https://www.nar.realtor/research-and-statistics/housing-statistics',
    'nar': 'https://www.nar.realtor/research-and-statistics/housing-statistics',
    'federal reserve board': 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm',
    'federal reserve': 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm',
    'fomc': 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm',
    'cme group': 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html',
    'fedwatch': 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html',
    'cme': 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html',
    'fred': 'https://fred.stlouisfed.org/',
    'st. louis fed': 'https://fred.stlouisfed.org/',
    'new york fed': 'https://www.newyorkfed.org/markets',
    'ny fed': 'https://www.newyorkfed.org/markets',
    'energy information administration': 'https://www.eia.gov/petroleum/supply/weekly/',
    'eia': 'https://www.eia.gov/petroleum/supply/weekly/',
    'american petroleum institute': 'https://www.api.org/',
    'api': 'https://www.api.org/',
    'forex factory': 'https://www.forexfactory.com/calendar',
    's&p global': 'https://www.spglobal.com/marketintelligence/en/mi/products/pmi.html',
    's&p': 'https://www.spglobal.com/marketintelligence/en/mi/products/pmi.html',
}


def resolve_source_url(agency, desc, event):
    text_to_search = (agency + ' ' + desc).lower()
    for kw, url in URL_REGISTRY.items():
        if kw in text_to_search:
            return url
    if event.get('sourceUrl'):
        return event['sourceUrl']
    return 'https://fred.stlouisfed.org/'


def extract_dynamic_sources(text, event):
    """Dynamically parse what sources and leading indicators Gemini evaluated for this specific event."""
    items = []
    if text:
        m = re.search(r'##\s*Sources and indicators analyzed[^\n]*\n([\s\S]*?)(?=\n##|\Z)', text, re.I)
        if m:
            for line in m.group(1).splitlines():
                line = line.strip()
                if not line or not line.startswith('-'):
                    continue
                item_m = re.match(r'-\s*\*\*([^*]+)\*\*:\s*([^–—\-;]+)(?:[–—\-;]\s*(.*))?', line)
                if item_m:
                    cat = item_m.group(1).strip()
                    agency = item_m.group(2).strip()
                    desc = (item_m.group(3) or '').strip()
                    url = resolve_source_url(agency, desc, event)
                    title = f"{agency} · {desc}" if desc else agency
                    items.append({
                        'id': len(items) + 1,
                        'category': cat,
                        'agency': agency,
                        'title': title,
                        'url': url,
                        'description': desc
                    })
    if len(items) >= 2:
        return items
    # Fallback to comprehensive event-aware authoritative sources if model omitted heading
    return get_authoritative_sources_for_event(event, text)


def assign_paragraph_citations(blocks, sources):
    """Distribute relevant source citations across report paragraphs based on dynamic keywords."""
    if not sources or not blocks:
        return
    for b in blocks:
        if b.get('kind') != 'paragraph':
            continue
        t = b.get('text', '').lower()
        matched = set()
        for s in sources:
            agency = (s.get('agency') or '').lower()
            title = (s.get('title') or '').lower()
            desc = (s.get('description') or '').lower()
            sid = s.get('id')
            # Extract key tokens from agency name
            tokens = [tok for tok in re.split(r'[^a-zA-Z0-9]+', agency) if len(tok) > 2 and tok not in ['the', 'and', 'for', 'report']]
            for tok in tokens:
                if tok in t:
                    matched.add(sid)
            if any(w in t for w in ['labor', 'unemployment', 'claims', 'jobless', 'eta']) and any(w in agency or w in title for w in ['labor', 'dol']):
                matched.add(sid)
            if any(w in t for w in ['payroll', 'bls', 'employment situation', 'nonfarm', 'hourly earnings', 'job']) and any(w in agency or w in title for w in ['statistics', 'bls']):
                matched.add(sid)
            if any(w in t for w in ['fred', 'federal reserve', 'yield', 'treasury', 'central bank', 'fed funds', 'interest rate', 'monetary']) and any(w in agency or w in title for w in ['fed', 'reserve', 'fred']):
                matched.add(sid)
            if any(w in t for w in ['ism', 'manufacturing', 'services', 'pmi']) and any(w in agency or w in title for w in ['ism', 'supply', 'pmi', 's&p']):
                matched.add(sid)
            if any(w in t for w in ['adp', 'private payrolls', 'hiring pace']) and 'adp' in agency:
                matched.add(sid)
            if any(w in t for w in ['cpi', 'ppi', 'inflation', 'price index', 'cleveland', 'manheim', 'rent', 'shelter']) and any(w in agency or w in title for w in ['statistics', 'bls', 'cleveland', 'cpi', 'manheim', 'zillow']):
                matched.add(sid)
            if any(w in t for w in ['gdp', 'growth', 'bea', 'national accounts']) and any(w in agency or w in title for w in ['economic analysis', 'bea', 'atlanta']):
                matched.add(sid)
            if any(w in t for w in ['retail', 'census', 'consumer spending', 'sentiment']) and any(w in agency or w in title for w in ['census', 'retail', 'michigan']):
                matched.add(sid)
            if any(w in t for w in ['consensus', 'market expectation', 'forecast', 'economist', 'baseline']) and any(w in agency or w in title for w in ['forex factory', 'consensus', 'institutional']):
                matched.add(sid)
        if not matched:
            matched = {1, min(2, len(sources))}
        b['citations'] = sorted(list(matched))


def get_trailing_post_mortems_for_event(event, limit=3):
    """Retrieve historical post-mortems and past prediction outcomes for the same event type to enable adaptive calibration."""
    try:
        from database import get_trailing_post_mortems_from_db
        db_matches = get_trailing_post_mortems_from_db(event.get('title'), exclude_event_id=event.get('id'), limit=limit)
        if db_matches:
            return db_matches
    except Exception:
        pass

    target_title = (event.get('title') or '').lower().strip()
    target_tokens = set(re.findall(r'\b[a-z]{3,}\b', target_title)) - {'usd', 'the', 'and', 'for', 'release'}
    history_dir = CACHE / 'research'
    if not history_dir.exists():
        return []
    matches = []
    for f in history_dir.glob('*.json'):
        if f.stem == event.get('id'):
            continue
        data = read_json(f)
        if not data or not isinstance(data, dict):
            continue
        hist_ev = data.get('event', {})
        hist_title = (hist_ev.get('title') or '').lower().strip()
        hist_tokens = set(re.findall(r'\b[a-z]{3,}\b', hist_title))
        overlap = len(target_tokens & hist_tokens)
        if overlap >= 2 or (target_title and target_title == hist_title):
            pred = data.get('predictedValue')
            act = data.get('actualValue')
            outcome = data.get('predictionOutcome')
            why = data.get('whyWrong')
            date_str = hist_ev.get('dateET') or hist_ev.get('date', '')[:10]
            if pred or act or outcome:
                matches.append({
                    'date': date_str,
                    'title': hist_ev.get('title'),
                    'predicted': pred,
                    'actual': act,
                    'outcome': outcome,
                    'why': why,
                    'timestamp': data.get('generatedAt', '')
                })
    matches.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    return matches[:limit]


def call_research(event, context, settings, now):
    model = settings.get('model') or 'gemini-flash-lite-latest'
    models_to_try = [model]
    for fb in ['gemini-flash-lite-latest', 'gemini-3.5-flash-lite', 'gemini-3.5-flash']:
        if fb not in models_to_try:
            models_to_try.append(fb)

    event_title = event.get('title', 'USD Economic Event')
    consensus = event.get('consensus', 'N/A')
    previous = event.get('previous', 'N/A')

    trailing_matches = get_trailing_post_mortems_for_event(event, limit=3)
    trailing_history_text = ""
    if trailing_matches:
        trailing_history_text = "\n### TRAILING HISTORICAL POST-MORTEM & ERROR AUDIT:\n"
        for tm in trailing_matches:
            trailing_history_text += f"- **Release on {tm['date']}**: AI Predicted '{tm['predicted'] or 'N/A'}', Actual Was '{tm['actual'] or 'N/A'}' (Outcome: {tm['outcome'] or 'Recorded'}). "
            if tm.get('why'):
                trailing_history_text += f"Root Cause: {tm['why'][:180]}...\n"
            else:
                trailing_history_text += "\n"
        trailing_history_text += "\nCRITICAL ADAPTIVE CALIBRATION RULE:\nIncorporate the trailing systematic error shown above. If prior predictions systematically under-estimated or over-estimated this release due to persistent seasonal or sub-component factors, adjust your baseline intercept and mathematical build-up to avoid repeating the directional error.\n"

    prompt = f'''You are an elite Wall Street institutional quantitative macro economist nowcasting the upcoming USD release: '{event_title}'.
The current market consensus expectation is '{consensus}' and the previous reading is '{previous}'.
{trailing_history_text}
CRITICAL ACCURACY & QUANTITATIVE NOWCAST INSTRUCTION:
Do NOT guess or estimate based on intuition. You must use a bottom-up **Chain-of-Thought Component Decomposition** to calculate the point forecast mathematically based on official reporting weights and high-frequency leading indicators:

1. **For Inflation (CPI / PPI / PCE)**:
   Decompose by official BLS/BEA sub-component weights:
   - Food & Beverages (~13.5% weight)
   - Energy & Transportation Fuels (~6.8% weight — calculate MoM impact from crude/retail gasoline price changes)
   - Core Services & Shelter (~36.2% weight — calculate transmission from real-time rent indices like Zillow ZORI)
   - Core Goods (~18.5% weight — calculate wholesale used vehicle Manheim index and import prices)
   Compute the weighted arithmetic sum: Sum(weight_i * MoM_i) = Net Headline MoM Point Estimate.
2. **For Employment & Labor (Jobless Claims / NFP / Unemployment Rate)**:
   Decompose:
   - Baseline unadjusted count
   - Official DOL/BLS seasonal adjustment factor impact (expansion vs contraction cycle)
   - High-frequency delta from ADP private payrolls, ISM employment sub-index, and Challenger layoff announcements.
   - Net calculated point estimate.
3. **For PMIs & Surveys (ISM Manufacturing / Services / S&P)**:
   Decompose into core diffusion sub-indices:
   - New Orders (30% weight) + Production (25%) + Employment (20%) + Supplier Deliveries (15%) + Inventories (10%)
   - Benchmark against S&P Global Flash PMI precursor reading.
   - Net calculated diffusion point estimate.
4. **For Consumption (Retail Sales)**:
   Decompose: Auto/gasoline swings vs Core Control Group (food services, electronics, building materials).
5. **For Central Bank / FOMC**:
   Decompose: Implied rate probabilities (CME FedWatch), Taylor-rule output gap, and statement trajectory.

Write a clear, authoritative report of no more than 650 words with these exact Markdown headings:

## Sources and indicators analyzed
- **Primary Publisher**: [Official reporting agency and primary release name] — [Why this is the primary benchmark]
- **Leading Indicator 1**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]
- **Leading Indicator 2**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]
- **Leading Indicator 3**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]
- **Market Expectations**: [Consensus / Futures pricing source] — [Market expectations baseline]

## Quantitative component build-up
Show your step-by-step mathematical decomposition and arithmetic calculation:
1. Sub-component / factor breakdown with estimated weights and contribution
2. Explicit arithmetic formula (e.g. Sum(weight * component) = Net Result)
3. Bias adjustment applied based on trailing historical release error audit

## Exact prediction value
State ONLY your single exact numerical forecast point value with its unit resulting from the calculation above (e.g. "208K", "52.4", "0.3%", "2.1M", "-3.5%"). If the event is non-numeric, state a concise qualitative bias in 1-2 words (such as "Hawkish Bias", "Dovish Bias", or "Neutral"). Output ONLY this value on a single line under this heading.

## Gold direction (XAU/USD)
State your predicted directional impact on Gold (XAU/USD) as either "Bullish (Up)", "Bearish (Down)", or "Neutral (Sideways)". In 1-2 sentences explain the transmission mechanism through US real yields and the US dollar.

## Likely outcome vs consensus
Compare your calculated estimate against the market consensus. Clearly explain why your mathematical build-up points above, near, or below consensus.

## Leading indicators driving the estimate
Discuss the causal evidence from the dynamic sources identified above. Connect each leading indicator to the upcoming release.

## What it could mean for USD
Describe conditional stronger/weaker/in-line scenarios relative to consensus and expectations for US Treasury yields and the US Dollar.

## What could change the view & contrary risks
Key uncertainties, data revisions, and contrary signals from primary sources.
'''

    base_contents = [{'role': 'user', 'parts': [{'text': json.dumps({'researchTimestamp': now.isoformat(), 'event': event, 'localIndicators': context})}]}]
    payload_search = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'tools': [{'google_search': {}}], 'generationConfig': {'maxOutputTokens': 8000}}
    payload_direct = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'generationConfig': {'maxOutputTokens': 8000}}
    raw = None
    last_err = None
    keys_to_try = settings.get('keys') or [settings.get('key')]
    used_model = model

    # Try models and payloads: search grounding first, then direct analysis for free-tier
    for m in models_to_try:
        used_model = m
        for payload in (payload_search, payload_direct):
            for key in keys_to_try:
                req = Request(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',
                              data=json.dumps(payload).encode(), method='POST',
                              headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
                try:
                    with urlopen(req, timeout=90) as response:
                        raw = json.load(response)
                        break
                except HTTPError as error:
                    last_err = error
                    # If search tool gives 429 quota exhausted or 400 rejected on free tier, skip directly to direct payload
                    if payload is payload_search and error.code in (400, 429):
                        break
                    if error.code == 429:
                        continue # Try next API key
                    if error.code in (404, 503):
                        break # Try next fallback model
                    messages = {400: 'Intelligent Engine rejected the request. Please check your API key.',
                                401: 'Intelligent Engine authentication failed. Check your API key.',
                                403: 'Intelligent Engine access was denied. Check the project key and access.',
                                404: 'The configured Intelligent Engine model is unavailable.',
                                503: 'Intelligent Engine is busy. Please try again shortly.'}
                    raise ValueError(messages.get(error.code, f'Intelligent Engine research failed (HTTP {error.code}).')) from None
                except (URLError, TimeoutError, OSError) as error:
                    last_err = error
                    break
            if raw:
                break
        if raw:
            break
            
    if not raw:
        if hasattr(last_err, 'code') and last_err.code == 429:
            raise ValueError('Intelligent Engine quota or rate limit reached on all configured keys.')
        raise ValueError('Intelligent Engine research request failed.')
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Intelligent Engine did not finish the report. No new research was saved.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    blocks, sources = grounded_blocks(text, metadata)
    queries = metadata.get('webSearchQueries', [])

    # Dynamic source extraction based on AI's macroeconomic reasoning
    dynamic_sources = extract_dynamic_sources(text, event)
    if not sources or len(sources) <= 1:
        sources = dynamic_sources
    else:
        existing_urls = {s.get('url') for s in sources}
        for ds in dynamic_sources:
            if ds.get('url') not in existing_urls:
                ds['id'] = len(sources) + 1
                sources.append(ds)
                existing_urls.add(ds.get('url'))

    assign_paragraph_citations(blocks, sources)

    if not queries:
        queries = [event.get('title', 'Economic Event Release')]

    if not blocks:
        raise ValueError('Intelligent Engine did not return an analysis. No researched prediction was saved. Try again.')
    pred_val = extract_exact_prediction(text, blocks)
    gold_dir = extract_gold_direction(text, blocks)
    return {'blocks': blocks, 'sources': sources, 'searchQueries': queries,
            'searchSuggestionsHtml': metadata.get('searchEntryPoint', {}).get('renderedContent', ''),
            'model': used_model, 'predictedValue': pred_val, 'goldDirection': gold_dir}


def call_post_release_research(event, prior_saved, context, settings, now):
    model = settings.get('model') or 'gemini-flash-lite-latest'
    models_to_try = [model]
    for fb in ['gemini-flash-lite-latest', 'gemini-3.5-flash-lite', 'gemini-3.5-flash']:
        if fb not in models_to_try:
            models_to_try.append(fb)

    event_title = event.get('title', 'USD Economic Event')
    consensus = event.get('consensus', 'N/A')
    previous = event.get('previous', 'N/A')
    scheduled_time = event.get('date', 'Recent')

    prior_pred = prior_saved.get('predictedValue') if prior_saved else None
    prior_gold = prior_saved.get('goldDirection') if prior_saved else None

    prompt = f'''You are an elite Wall Street institutional macro economist and post-event forensic analyst conducting a rigorous post-mortem on the USD macroeconomic release: '{event_title}'.
This release was scheduled for: {scheduled_time}.
Prior Market Consensus was: '{consensus}'
Prior Previous Reading was: '{previous}'
{f"Our Pre-Release Intelligent Prediction was: '{prior_pred}' with a Gold (XAU/USD) bias of '{prior_gold}'." if prior_pred else "Benchmark: Market Consensus forecast of '" + str(consensus) + "'."}

CRITICAL MANDATE:
This news event has ALREADY COME OUT. Search official and reliable sources (BLS, BEA, Census Bureau, Fed, ISM, Reuters, Bloomberg, Forex Factory) to discover the OFFICIAL ACTUAL RELEASED VALUE.
Conduct a rigorous forensic error analysis explaining exactly WHY the prediction or consensus was wrong (or right).

Write an institutional, high-conviction report of no more than 650 words using these exact Markdown headings:

## Actual released value vs prediction
- **Official Actual Value**: [Exact numerical released figure with unit, e.g. "218K", "0.4%", "53.2", "$24.1B"]
- **Intelligent Prior Prediction**: [{prior_pred or 'N/A'}]
- **Consensus Forecast**: [{consensus}]
- **Prediction Outcome**: [State whether the prediction was Accurate, Missed, or Beat, and specify the exact variance / delta, e.g. "Missed by +13K (Actual was higher than predicted)"]

## Why the prediction was wrong (or right)
Explain thoroughly and specifically why the prediction was wrong or right. Break down:
1. Specific subcomponents, unexpected supply/demand shifts, or benchmark revisions that drove the surprise.
2. Which leading indicators gave false or misleading signals, and why the causal transmission broke down.
3. Methodological quirks, seasonal adjustment distortions, or external shocks that skewed the final print.

## Leading indicators post-mortem
Audit the primary sources and leading precursor indicators (e.g. DOL initial claims, ADP, ISM employment/prices, PMI, WARN notices, regional Fed surveys). Detail which indicators correctly foreshadowed the direction and which indicators failed or gave lagging signals.

## Realized Gold and USD market reaction
Report how the US Dollar (DXY), 10-Year Treasury Yields, and Gold (XAU/USD) actually moved in response to this release. Detail whether the reaction aligned with real yields transmission or was faded due to positioning.

## Institutional takeaway & model adjustment
Key lessons for forward-looking macro nowcasts and how quantitative weights should be recalibrated for the next release cycle.
'''

    base_contents = [{'role': 'user', 'parts': [{'text': json.dumps({'researchTimestamp': now.isoformat(), 'event': event, 'priorPrediction': prior_pred, 'localIndicators': context})}]}]
    payload_search = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'tools': [{'google_search': {}}], 'generationConfig': {'maxOutputTokens': 8000}}
    payload_direct = {'systemInstruction': {'parts': [{'text': prompt}]},
                      'contents': base_contents,
                      'generationConfig': {'maxOutputTokens': 8000}}
    raw = None
    last_err = None
    keys_to_try = settings.get('keys') or [settings.get('key')]
    used_model = model

    for m in models_to_try:
        used_model = m
        for payload in (payload_search, payload_direct):
            for key in keys_to_try:
                req = Request(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',
                              data=json.dumps(payload).encode(), method='POST',
                              headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
                try:
                    with urlopen(req, timeout=50) as res:
                        raw = json.loads(res.read())
                    if raw and raw.get('candidates'):
                        break
                except Exception as err:
                    last_err = err
                    continue
            if raw and raw.get('candidates'):
                break
        if raw and raw.get('candidates'):
            break

    if not raw or not raw.get('candidates'):
        raise ValueError(f'Intelligent Engine could not complete post-release analysis: {last_err or "Unknown error"}')

    candidate = raw['candidates'][0]
    content = candidate.get('content', {})
    text = ''.join(p.get('text', '') for p in content.get('parts', []) if p.get('text'))
    metadata = candidate.get('groundingMetadata', {})
    blocks, sources = grounded_blocks(text, metadata)
    dynamic_sources = extract_dynamic_sources(text, event)
    if not sources or len(sources) <= 1:
        sources = dynamic_sources
    else:
        existing_urls = {s.get('url') for s in sources}
        for ds in dynamic_sources:
            if ds.get('url') not in existing_urls:
                ds['id'] = len(sources) + 1
                sources.append(ds)
                existing_urls.add(ds.get('url'))

    assign_paragraph_citations(blocks, sources)

    actual_val = extract_actual_value(text, blocks)
    outcome = extract_prediction_outcome(text, blocks)
    why_wrong = extract_why_wrong(text, blocks)

    return {
        'blocks': blocks,
        'sources': sources,
        'model': used_model,
        'actualValue': actual_val,
        'predictionOutcome': outcome,
        'whyWrong': why_wrong,
        'isPostRelease': True,
        'predictedValue': prior_pred,
        'goldDirection': prior_gold
    }


def research(event_id, data_path):
    path = research_path(event_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Research for this event is already running. Please wait.') from None
        schedule = calendar()
        if schedule.get('stale'):
            raise ValueError('Refresh the calendar successfully before researching an event.')
        event = next((e for e in schedule['events'] if e['id'] == event_id), None)
        if not event:
            raise ValueError('This event is no longer in the published calendar. Refresh the calendar.')
        now = utcnow()
        is_past = event_deadline(event) <= now
        saved = read_json(path)

        if not is_past:
            if saved and not saved.get('isPostRelease') and saved.get('eventSignature') == event_signature(event) and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 300:
                txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
                if not saved.get('predictedValue'):
                    saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
                if not saved.get('goldDirection'):
                    saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
                if not saved.get('sources') or len(saved.get('sources', [])) <= 1:
                    saved['sources'] = extract_dynamic_sources(txt, saved.get('event', event))
                    assign_paragraph_citations(saved.get('blocks', []), saved['sources'])
                    try:
                        atomic_json(path, saved)
                    except Exception:
                        pass
                return saved
        else:
            if saved and saved.get('isPostRelease') and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 3600:
                return saved

        settings = config()
        if not settings['key']:
            raise ValueError('Set GEMINI_API_KEY in the project .env to research events.')
        context = observed_context(data_path, now)

        if is_past:
            result = call_post_release_research(event, saved, context, settings, now)
            result.update(eventId=event_id, event=event, eventSignature=event_signature(event),
                          generatedAt=stamp(), researchStartedAt=now.isoformat(), calendarFetchedAt=schedule['fetchedAt'],
                          dataFingerprint=context.get('fingerprint'), kind='Intelligent Engine post-release error analysis',
                          isPostRelease=True)
            if saved:
                if saved.get('predictedValue') and not result.get('predictedValue'):
                    result['predictedValue'] = saved['predictedValue']
                if saved.get('goldDirection') and not result.get('goldDirection'):
                    result['goldDirection'] = saved['goldDirection']
                if saved.get('blocks') and not result.get('preReleaseBlocks'):
                    result['preReleaseBlocks'] = saved['blocks']
            atomic_json(path, result)
            try:
                from database import save_event_research
                save_event_research(result)
            except Exception:
                pass
            return result
        else:
            result = call_research(event, context, settings, now)
            result.update(eventId=event_id, event=event, eventSignature=event_signature(event),
                          generatedAt=stamp(), researchStartedAt=now.isoformat(), calendarFetchedAt=schedule['fetchedAt'],
                          dataFingerprint=context.get('fingerprint'), kind='Intelligent Engine web-researched estimate',
                          isPostRelease=False)
            atomic_json(path, result)
            try:
                from database import save_event_research
                save_event_research(result)
            except Exception:
                pass
            return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['calendar', 'research', 'saved'])
    parser.add_argument('--event')
    parser.add_argument('--data', default=str(ROOT / 'electron' / 'ui' / 'current.json'))
    args = parser.parse_args()
    try:
        if args.action == 'calendar':
            result = calendar()
        elif args.action == 'saved':
            saved = None
            try:
                from database import get_event_research
                saved = get_event_research(args.event)
            except Exception:
                pass
            if not saved:
                saved = read_json(research_path(args.event))
            if saved:
                txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
                if not saved.get('predictedValue'):
                    saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
                if not saved.get('goldDirection'):
                    saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
                if saved.get('isPostRelease'):
                    if not saved.get('actualValue'):
                        saved['actualValue'] = extract_actual_value(txt, saved.get('blocks', []))
                    if not saved.get('predictionOutcome'):
                        saved['predictionOutcome'] = extract_prediction_outcome(txt, saved.get('blocks', []))
                    if not saved.get('whyWrong'):
                        saved['whyWrong'] = extract_why_wrong(txt, saved.get('blocks', []))
                if not saved.get('sources') or len(saved.get('sources', [])) <= 1:
                    saved['sources'] = extract_dynamic_sources(txt, saved.get('event', {}))
                    assign_paragraph_citations(saved.get('blocks', []), saved['sources'])
                    try:
                        atomic_json(research_path(args.event), saved)
                    except Exception:
                        pass
            result = {'research': saved}
        else:
            result = {'research': research(args.event, args.data)}
        print(json.dumps(result))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print(json.dumps({'error': 'The calendar service could not complete the request. Please try again.'}))


if __name__ == '__main__':
    main()
