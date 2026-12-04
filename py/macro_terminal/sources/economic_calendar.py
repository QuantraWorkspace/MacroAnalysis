"""USD calendar and per-event Gemini research. Secrets never leave this backend."""
from log_util import warn
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import Request
from http_util import open_url
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
import argparse
import json
import re
import sys

from forecast import config
from live_data import ROOT, atomic_json, stamp

from config import CALENDAR_DIR as CACHE, FF_FEED_URL as FEED_URL, FF_SOURCE_URL as SOURCE_URL, UA_FF_FEED
from file_lock import lock_exclusive
from calendar_events import ET, normalize, read_json  # noqa: F401 - re-exported
TTL = 900
ACTUALS_TTL = 120


def utcnow():
    return datetime.now(timezone.utc)




def safe_url(value):
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username




def actual_key(event):
    """Match the same provider's exact release, never a similar indicator."""
    return (event.get('currency'), ' '.join(event['title'].split()).casefold(),
            datetime.fromisoformat(event['date']).astimezone(timezone.utc))


def with_actuals(schedule, now):
    """Supplement the schedule export with results from the public calendar page."""
    from calendar_actuals import released_actuals

    coverage = schedule.get('coverageStart')
    if not coverage:
        return schedule
    cache_path = CACHE / 'actuals.json'
    saved = read_json(cache_path, {})
    if saved.get('coverageStart') != coverage:
        saved = {}
    try:
        age = (now - datetime.fromisoformat(saved['checkedAt'])).total_seconds()
    except (KeyError, TypeError, ValueError):
        age = ACTUALS_TTL
    if not 0 <= age < ACTUALS_TTL:
        try:
            values = released_actuals(coverage, now)
            prior = {actual_key(row): row for row in saved.get('values', [])}
            prior.update({actual_key(row): {**row, 'fetchedAt': now.isoformat()} for row in values})
            saved = dict(coverageStart=coverage, checkedAt=now.isoformat(),
                         fetchedAt=now.isoformat(), values=list(prior.values()), failed=False)
        except (OSError, ValueError, HTTPError, URLError):
            saved = {**saved, 'coverageStart': coverage, 'checkedAt': now.isoformat(), 'failed': True}
        atomic_json(cache_path, saved)

    values = {actual_key(row): row for row in saved.get('values', [])}
    events = []
    for original in schedule['events']:
        event = dict(original)
        result = values.get(actual_key(event))
        # A scheduled time passing does not establish that a result was published.
        if result and event.get('timeKnown') and datetime.fromisoformat(event['date']) <= now:
            event.update(actual=result['actual'], actualSource='Forex Factory calendar',
                         actualSourceUrl=result['sourceUrl'], actualFetchedAt=result.get('fetchedAt') or saved.get('fetchedAt'),
                         providerEventId=result['providerEventId'])
        events.append(event)
    result = {**schedule, 'events': events, 'actualsFetchedAt': saved.get('fetchedAt'),
              'actualsStatus': 'stale' if saved.get('failed') and saved.get('fetchedAt') else
                               'unavailable' if saved.get('failed') else 'current',
              'actualsPollSeconds': ACTUALS_TTL,
              'actualsSource': 'Forex Factory public calendar',
              'actualsWarning': ('Actual results could not be refreshed. Previously received results are kept; missing results remain pending.'
                                 if saved.get('failed') else '')}
    record_calendar_actuals(events, now)
    return result


def record_calendar_actuals(events, now=None):
    from accuracy import LEDGER, report, record_actual
    from gold_call import grade_gold
    if not LEDGER.exists():
        return
    try:
        grade_gold(now)
    except Exception as error:  # grading must never break the calendar
        warn(f'Gold grading skipped: {error}')
    tracked = {row['eventId']: row for row in report()['events']}
    for event in events:
        if event.get('actual') and event['id'] in tracked and tracked[event['id']].get('actual') is None:
            try:
                record_actual(event['id'], event['actual'], event.get('actualSourceUrl') or SOURCE_URL,
                              now=now, source_kind='calendar provider')
            except ValueError:
                pass


def append_history(events, path=None):
    """Keep every released USD high-impact event we have seen, for event-day reaction stats."""
    path = path or CACHE / 'history.json'
    history = read_json(path) or {}
    changed = False
    for e in events or []:
        if e.get('currency') == 'USD' and e.get('impact') == 'High' and str(e.get('actual') or '').strip():
            row = {k: e.get(k) for k in ('title', 'date', 'dateET', 'consensus', 'previous', 'actual')}
            if history.get(e['id']) != row:
                history[e['id']] = row
                changed = True
    if changed:
        atomic_json(path, history)
    return history


def save_calendar(result):
    atomic_json(CACHE / 'calendar.json', result)
    try:
        from surprise_index import save_events
        save_events(result.get('events'))
    except Exception as error:
        warn('surprise history', error)
    try:
        from ff_archive import refresh as archive_week
        archive_week()
    except Exception as error:
        warn('ff archive', error)
    try:
        append_history(result.get('events'))
    except Exception:
        pass
    try:
        from database import upsert_calendar_events
        upsert_calendar_events(result.get('events', []), fetched_at=result.get('fetchedAt'))
    except Exception:
        pass
    return result


def calendar():
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / 'calendar.lock').open('a') as lock:
        lock_exclusive(lock)
        cached = read_json(CACHE / 'calendar.json')
        now = utcnow()
        if cached and 0 <= (now - datetime.fromisoformat(cached['fetchedAt'])).total_seconds() < TTL:
            result = with_actuals({**cached, 'stale': False}, now)
            return save_calendar(result) if result != cached else result
        try:
            req = Request(FEED_URL, headers={'User-Agent': UA_FF_FEED, 'Accept': 'application/json'})
            with open_url(req, timeout=15) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError('Calendar response is too large.')
            result = {**normalize(json.loads(raw)), 'fetchedAt': stamp(), 'source': 'Forex Factory',
                      'sourceUrl': SOURCE_URL, 'feedUrl': FEED_URL, 'stale': False}
            # The weekly JSON omits actuals. Preserve results already observed
            # until the independently cached public-page results refresh.
            prior = {e['id']: e for e in (cached or {}).get('events', [])}
            for event in result['events']:
                old = prior.get(event['id'], {})
                if not event['actual'] and old.get('actual'):
                    for field in ('actual', 'actualSource', 'actualSourceUrl', 'actualFetchedAt', 'providerEventId'):
                        if field in old:
                            event[field] = old[field]
            result = with_actuals(result, now)
            return save_calendar(result)
        except (OSError, ValueError, HTTPError, URLError):
            if cached:
                return with_actuals({**cached, 'stale': True, 'offline': True, 'cachedAt': cached.get('fetchedAt'),
                                     'warning': 'Calendar refresh failed. Showing the last saved schedule; event times may have changed.'}, now)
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
    """Only the designated forecast field can become a scored prediction."""
    from accuracy import numeric
    for i, block in enumerate(blocks or []):
        if block.get('kind') != 'heading' or not re.fullmatch(r'exact prediction value', block.get('text', '').strip(), re.I):
            continue
        following = blocks[i + 1] if i + 1 < len(blocks) else {}
        if following.get('kind') != 'paragraph':
            return None
        value = following.get('text', '').strip(" *`\"'\t")
        if numeric(value):
            return value
        return value if value and len(value) < 25 else None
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


_VALUE_TOKEN = re.compile(r"^([+-]?\$?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|[KkMmBbTt])?)(?=\s|$|[.,;(])")


def _labelled(blocks, text, block_pattern, text_pattern):
    """First 'Label: value' match in paragraph blocks, else in free text; value stripped of markup."""
    for b in (blocks or []):
        if b.get('kind') == 'paragraph':
            m = re.search(block_pattern, b.get('text', ''), re.I)
            if m:
                return m.group(1).strip(" *`\"'\t")
    if text:
        m = re.search(text_pattern, text, re.I)
        if m:
            return m.group(1).strip(" *`\"'\t")
    return None


def extract_actual_value(text, blocks):
    if not text and not blocks:
        return None
    val = _labelled(blocks, text, r'\*?\*?Official Actual Value\*?\*?\s*:\s*([^\n*]+)',
                    r'(?:Official Actual Value|Actual Released Value|Actual Value|Actual Result)\s*:\s*([^\n*]+)')
    if val is None:
        return None
    token = _VALUE_TOKEN.search(val)
    return token.group(1).strip() if token else None


def extract_prediction_outcome(text, blocks):
    if not text and not blocks:
        return None
    val = _labelled(blocks, text, r'\*?\*?Prediction Outcome\*?\*?\s*:\s*([^\n*]+)', r'(?:Prediction Outcome|Outcome)\s*:\s*([^\n*]+)')
    return val[:100] if val is not None else None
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
    forex_url = event.get('sourceUrl') or SOURCE_URL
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
                'title': 'U.S. Bureau of Labor Statistics (BLS) · Consumer Price Index (CPI) Summary ({event_name})',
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
                'title': 'Federal Reserve Board of Governors · FOMC Policy Statements, Minutes & SEP Projections',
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
                'title': 'U.S. Bureau of Economic Analysis (BEA) · Gross Domestic Product National Income Accounts',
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
                'title': 'Institute for Supply Management (ISM) · Manufacturing & Services Report On Business',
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
            'title': 'Federal Reserve Board of Governors · Economic Research & Statistical Releases',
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


# Why a report has no live sources, in words the reader can act on.
SEARCH_UNAVAILABLE = {
    'quota': ("Web search was not used: your Gemini API key has no web search quota left (Google answered 429). "
              "This report is the model's own analysis without live sources, so treat it as unverified. "
              "To get source-cited reports, enable billing for the key's project in Google AI Studio."),
    'rejected': 'Web search was not used: Google rejected the search request for this model. Treat this report as unverified analysis.',
    'unreachable': 'Web search was not used: the search request could not reach Google. Treat this report as unverified analysis.',
}


def research_evidence(text, metadata, event, search_used=None, search_unavailable=None):
    blocks, sources = grounded_blocks(text, metadata)
    supported = {sid for b in blocks for sid in b.get('citations', [])}
    # IDs stay stable: adding background links must never renumber grounding references.
    sources = [dict(source, evidence='search grounding') for source in sources if source['id'] in supported]
    urls = {source['url'] for source in sources}
    background = [source for source in extract_dynamic_sources(text, event) if safe_url(source.get('url')) and source['url'] not in urls]
    return dict(blocks=blocks, sources=sources, backgroundSources=background,
                evidenceVersion=1, groundingStatus='grounded' if supported else 'unverified',
                evidenceWarning=None if supported else ungrounded_warning(search_used, search_unavailable))


# Forward-looking report sections: predictions, never checkable facts.
ESTIMATE_SECTIONS = re.compile(r'exact prediction|gold direction|likely outcome|could mean for usd|could change the view|takeaway', re.I)
ACTUAL_LINE = re.compile(r'(?:Official Actual Value|Actual Released Value|Actual Value)\W*:\s*(.+)', re.I)


def check_report(result, event, context=None):
    """Mark every paragraph of a research report: checked (a web source matched it through search grounding, or
    every number in it is in the app's data), estimate (a forward-looking section) or unchecked. A post-release
    'actual value' line is checked against the actual the calendar recorded."""
    from claim_check import CHECKED, UNCHECKED, ESTIMATE, check_sentence, pool, summarise
    from accuracy import numeric
    numbers = pool(context or {}, {k: event.get(k) for k in ('actual', 'consensus', 'previous', 'forecast')},
                   result.get('predictedValue'))
    section, claims = '', []
    for block in result.get('blocks', []):
        if block.get('kind') == 'heading':
            section = block.get('text', '')
            block.update(status='label', why='')
            continue
        text = block.get('text', '')
        actual = ACTUAL_LINE.search(text)
        if actual:
            said, recorded = numeric(actual.group(1)), numeric(event.get('actual') or '')
            if not recorded:
                block.update(status=UNCHECKED, why='The calendar has no recorded actual yet to check this against.')
            elif said and said[1] == recorded[1] and abs(said[0] - recorded[0]) < 1e-9:
                block.update(status=CHECKED, why=f"Matches the actual the calendar recorded ({event['actual']}).")
            else:
                block.update(status=UNCHECKED, why=f"Differs from the actual the calendar recorded ({event['actual']}).")
        elif ESTIMATE_SECTIONS.search(section):
            block.update(status=ESTIMATE, why='A prediction: it cannot be checked until the number is released. The accuracy tracker grades it afterwards.')
        elif block.get('citations'):
            block.update(status=CHECKED, why='Matched to the cited web source by Google Search grounding.')
        else:
            c = check_sentence(text, numbers, "the app's indicator data or this event's consensus and previous reading")
            block.update(status=c['status'], why=c['why'])
        claims.append({'text': text, 'status': block['status'], 'why': block['why']})
    result['check'] = {k: v for k, v in summarise(claims).items() if k != 'claims'}
    return result


def ungrounded_warning(search_used, search_unavailable):
    if search_unavailable in SEARCH_UNAVAILABLE:
        return SEARCH_UNAVAILABLE[search_unavailable]
    if search_used:
        return 'Web search ran, but no statement in this report could be matched to a source. Treat it as unverified analysis.'
    return 'Live source support is unavailable. Treat this report as unverified analysis.'


def safe_saved_report(saved):
    if not saved:
        return saved
    if saved.get('evidenceVersion') != 1:
        # Older citations were assigned heuristically; their provenance cannot be reconstructed.
        saved = {**saved, 'sources': [], 'backgroundSources': saved.get('sources', []),
                 'groundingStatus': 'unverified', 'evidenceVersion': 1,
                 'evidenceWarning': 'Legacy report: citations were not verified. Re-run research for source-grounded references.',
                 'blocks': [{**b, 'citations': []} for b in saved.get('blocks', [])]}
    if 'check' not in saved:
        # Written before claims were checked: the app's data at the time was not kept, so only web-matched
        # paragraphs and forecasts can be marked; the rest is unchecked.
        saved = check_report({**saved, 'blocks': [dict(b) for b in saved.get('blocks', [])]}, saved.get('event') or {})
    return saved


def saved_report(event_id):
    saved = read_json(research_path(event_id))
    if not saved:
        try:
            from database import get_event_research
            saved = get_event_research(event_id)
        except Exception:
            pass
    return safe_saved_report(saved)


# 2 = blind to the consensus (version 1 rows had it in the prompt). 3 = leading indicators fetched from FRED are in the input.
PROMPT_VERSION = 3


def blind_event(event):
    """The event as the model may see it: no consensus, and nothing about the released value or its source."""
    return {key: value for key, value in event.items() if key != 'consensus' and not key.startswith('actual')}


def build_research_request(event, context, now):
    """System prompt and user contents for a pre-release estimate.

    The model forecasts from the previous reading and primary evidence only. It is never given the
    consensus, so its number is independent and the accuracy ledger can show whether it adds anything.
    """
    event_title = event.get('title', 'USD Economic Event')
    previous = event.get('previous', 'N/A')
    prompt = f'''You are an elite Wall Street institutional quantitative macro economist nowcasting the upcoming USD release: '{event_title}'.
The previous reading is '{previous}'. The market consensus is not provided, and you must not look it up, estimate it, or cite analyst forecast surveys for this release: give your own independent estimate from primary data and leading indicators.

INPUT DATA: the JSON input field localIndicators.leadingIndicators holds leading indicators downloaded from FRED for this release just now. Each series has its FRED ID, a label, and its latest readings as [date, value, change from the prior reading]. Build your estimate on these readings first and cite them by FRED ID. Readings flagged "available": false could not be downloaded. Never state a value for an indicator that is neither in this input nor in a search result you cite; if a component you need is missing, say so and show how you handled it.

CRITICAL ACCURACY & QUANTITATIVE NOWCAST INSTRUCTION:
Do NOT guess or estimate based on intuition. You must use a reproducible component calculation summary to calculate the point forecast mathematically based on official reporting weights and high-frequency leading indicators:

1. **For Inflation (CPI / PPI / PCE)**:
   Decompose by official BLS/BEA sub-component weights:
   - Retrieve the current official weights for the specific index; CPI, PPI, and PCE use different definitions.
   - Use verified food, energy, shelter/services, and goods component readings.
   - Weights must cover the index without overlaps; distinguish measured inputs from proxy assumptions.
   Compute the weighted arithmetic sum: Sum(weight_i * MoM_i) = Net Headline MoM Point Estimate.
2. **For Employment & Labor (Jobless Claims / NFP / Unemployment Rate)**:
   Decompose:
   - Baseline unadjusted count
   - Official DOL/BLS seasonal adjustment factor impact (expansion vs contraction cycle)
   - High-frequency delta from ADP private payrolls, ISM employment sub-index, and Challenger layoff announcements.
   - Net calculated point estimate.
3. **For PMIs & Surveys (ISM Manufacturing / Services / S&P)**:
   Decompose into core diffusion sub-indices:
   - Retrieve the published composition of the particular survey; manufacturing and services use different components and weights.
   - Benchmark against S&P Global Flash PMI precursor reading.
   - Net calculated diffusion point estimate.
4. **For Consumption (Retail Sales)**:
   Decompose: Auto/gasoline swings vs Core Control Group (food services, electronics, building materials).
5. **For Central Bank / FOMC**:
   Decompose: Implied rate probabilities (CME FedWatch), Taylor-rule output gap, and statement trajectory.

If source-backed inputs or required weights are unavailable, say insufficient evidence rather than inventing numbers.
Write a clear, evidence-based report of no more than 650 words with these exact Markdown headings:

## Sources and indicators analyzed
- **Primary Publisher**: [Official reporting agency and primary release name] — [Why this is the primary benchmark]
- **Leading Indicator 1**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]
- **Leading Indicator 2**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]
- **Leading Indicator 3**: [Agency / Dataset name] — [Specific high-frequency precursor dataset and causal transmission]

## Quantitative component build-up
Show your step-by-step mathematical decomposition and arithmetic calculation:
1. Sub-component / factor breakdown with estimated weights and contribution
2. Explicit arithmetic formula (e.g. Sum(weight * component) = Net Result)
3. Sensitivity: the single input that would move the estimate most, and by how much

## Exact prediction value
If verified inputs are insufficient, output 'Insufficient evidence' under this heading. Otherwise state ONLY your single numerical forecast point value with its unit resulting from the calculation above (e.g. "208K", "52.4", "0.3%", "2.1M", "-3.5%"). If the event is non-numeric, state a concise qualitative bias in 1-2 words (such as "Hawkish Bias", "Dovish Bias", or "Neutral"). Output ONLY this value on a single line under this heading.

## Gold direction (XAU/USD)
State your predicted directional impact on Gold (XAU/USD) as either "Bullish (Up)", "Bearish (Down)", or "Neutral (Sideways)". In 1-2 sentences explain the transmission through US real yields and the US dollar, for a print stronger than expected and for one weaker than expected.

## Likely outcome vs the previous reading
Compare your calculated estimate against the previous reading and explain what drives the change.

## Leading indicators driving the estimate
Discuss the causal evidence from the dynamic sources identified above. Connect each leading indicator to the upcoming release.

## What it could mean for USD
Describe conditional stronger/weaker/in-line scenarios relative to your own estimate and expectations for US Treasury yields and the US Dollar.

## What could change the view & contrary risks
Key uncertainties, data revisions, and contrary signals from primary sources.
'''
    contents = [{'role': 'user', 'parts': [{'text': json.dumps({'researchTimestamp': now.isoformat(), 'event': blind_event(event), 'localIndicators': context})}]}]
    return prompt, contents


RESEARCH_MODELS = ['gemini-flash-lite-latest', 'gemini-3.5-flash-lite', 'gemini-3.5-flash']
GEMINI_ERRORS = {400: 'Intelligent Engine rejected the request. Please check your API key.',
                 401: 'Intelligent Engine authentication failed. Check your API key.',
                 403: 'Intelligent Engine access was denied. Check the project key and access.',
                 404: 'The configured Intelligent Engine model is unavailable.',
                 503: 'Intelligent Engine is busy. Please try again shortly.'}


def generate_report(prompt, contents, settings, timeout, search=True, generation=None):
    """Ask Gemini for a report: with Google Search on every key first, then without search.

    Returns (raw response, model, search_used, search_unavailable). search_unavailable says why search was not
    used ('quota', 'rejected', 'unreachable') so the report can tell the reader instead of failing silently.
    search=False skips Google Search (closed-book answers over the documents in contents); generation adds to
    generationConfig, for example a JSON response schema.
    """
    models = [settings.get('model') or RESEARCH_MODELS[0]]
    models += [m for m in RESEARCH_MODELS if m not in models]
    keys = settings.get('keys') or [settings.get('key')]
    base = {'systemInstruction': {'parts': [{'text': prompt}]}, 'contents': contents,
            'generationConfig': {'maxOutputTokens': 8000, **(generation or {})}}
    search_unavailable = None
    last_err = None
    for model in models:
        for with_search in ((True, False) if search else (False,)):
            payload = {**base, 'tools': [{'google_search': {}}]} if with_search else base
            for key in keys:
                req = Request(f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                              data=json.dumps(payload).encode(), method='POST',
                              headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
                try:
                    with open_url(req, timeout=timeout) as response:
                        raw = json.load(response)
                    return raw, model, with_search, None if with_search else search_unavailable
                except HTTPError as error:
                    last_err = error
                    if with_search and error.code == 429:
                        search_unavailable = 'quota'
                        continue                  # another key may still have search quota
                    if with_search and error.code == 400:
                        search_unavailable = 'rejected'
                        break                     # this model refuses search: answer without it
                    if error.code == 429:
                        continue                  # next key
                    if error.code in (404, 503):
                        break                     # next payload, then the next fallback model
                    raise ValueError(GEMINI_ERRORS.get(error.code, f'Intelligent Engine research failed (HTTP {error.code}).')) from None
                except (URLError, TimeoutError, OSError) as error:
                    last_err = error
                    if with_search:
                        search_unavailable = 'unreachable'
                    break
    if getattr(last_err, 'code', None) == 429:
        raise ValueError('Intelligent Engine quota or rate limit reached on all configured keys.')
    raise ValueError('Intelligent Engine research request failed.')


def call_research(event, context, settings, now):
    prompt, base_contents = build_research_request(event, context, now)
    raw, used_model, search_used, search_unavailable = generate_report(prompt, base_contents, settings, timeout=90)
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Intelligent Engine did not finish the report. No new research was saved.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    evidence = research_evidence(text, metadata, event, search_used, search_unavailable)
    blocks = evidence['blocks']
    queries = metadata.get('webSearchQueries', [])

    if not blocks:
        raise ValueError('Intelligent Engine did not return an analysis. No researched prediction was saved. Try again.')
    pred_val = extract_exact_prediction(text, blocks)
    return {**evidence, 'searchQueries': queries,
            'searchSuggestionsHtml': metadata.get('searchEntryPoint', {}).get('renderedContent', ''),
            'model': used_model, 'predictedValue': pred_val,
            **gold_fields(event, pred_val, extract_gold_direction(text, blocks)),
            'searchUsed': search_used, 'searchUnavailable': search_unavailable, 'promptVersion': PROMPT_VERSION}


def gold_fields(event, predicted, model_direction):
    """The gold call shown and frozen for an estimate. Where the release type has a rule, the call is the rule
    applied to the estimate against the consensus (the model never sees the consensus); otherwise the model's call."""
    from gold_call import call
    ruled = call(event.get('title'), predicted, event.get('consensus'))
    conditional = {'goldIfAbove': ruled['ifAbove'], 'goldIfBelow': ruled['ifBelow']} if ruled else {}
    if ruled and ruled['direction']:
        return {'goldDirection': ruled['direction'], 'goldBasis': 'rule', 'goldLean': ruled['lean'],
                'modelGoldDirection': model_direction, **conditional}
    return {'goldDirection': model_direction, 'goldBasis': 'model' if model_direction else None, **conditional}


def call_post_release_research(event, prior_saved, context, settings, now):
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

If evidence is missing, explicitly say insufficient evidence. Do not invent actuals or observed market moves.
Write an evidence-based report of no more than 650 words using these exact Markdown headings:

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
    raw, used_model, search_used, search_unavailable = generate_report(prompt, base_contents, settings, timeout=50)
    if not raw.get('candidates'):
        raise ValueError('Intelligent Engine could not complete post-release analysis.')

    candidate = raw['candidates'][0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Post-release research did not finish. Previous analysis was preserved.')
    content = candidate.get('content', {})
    text = ''.join(p.get('text', '') for p in content.get('parts', []) if p.get('text') and not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    evidence = research_evidence(text, metadata, event, search_used, search_unavailable)
    blocks = evidence['blocks']

    actual_val = extract_actual_value(text, blocks)
    outcome = extract_prediction_outcome(text, blocks)
    why_wrong = extract_why_wrong(text, blocks)

    return {
        **evidence,
        'model': used_model,
        'actualValue': actual_val,
        'predictionOutcome': outcome,
        'whyWrong': why_wrong,
        'isPostRelease': True,
        'searchUsed': search_used,
        'searchUnavailable': search_unavailable,
        'predictedValue': prior_pred,
        'goldDirection': prior_gold
    }


def research(event_id, data_path):
    path = research_path(event_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        try:
            lock_exclusive(lock, blocking=False)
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
        saved = saved_report(event_id)

        if not is_past:
            if saved and not saved.get('isPostRelease') and saved.get('eventSignature') == event_signature(event) and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 300:
                txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
                if not saved.get('predictedValue'):
                    saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
                if not saved.get('goldDirection'):
                    saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
                return saved
        else:
            if saved and saved.get('isPostRelease') and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 3600:
                return saved

        settings = config()
        if not settings['key']:
            raise ValueError('Set GEMINI_API_KEY in the project .env to research events.')
        context = observed_context(data_path, now)
        if not is_past:
            from leading_indicators import for_event
            context['leadingIndicators'] = for_event(event, now)

        if is_past:
            result = check_report(call_post_release_research(event, saved, context, settings, now), event, context)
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
            result = check_report(call_research(event, context, settings, now), event, context)
            result['leadingInputs'] = context['leadingIndicators'].get('used', [])
            result.update(eventId=event_id, event=event, eventSignature=event_signature(event),
                          generatedAt=stamp(), researchStartedAt=now.isoformat(), calendarFetchedAt=schedule['fetchedAt'],
                          dataFingerprint=context.get('fingerprint'), kind='Intelligent Engine web-researched estimate',
                          isPostRelease=False)
            from accuracy import freeze
            freeze(event, result, result['generatedAt'])
            atomic_json(path, result)
            try:
                from database import save_event_research
                save_event_research(result)
            except Exception:
                pass
            return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['calendar', 'research', 'saved', 'accuracy', 'record-actual'])
    parser.add_argument('--event')
    parser.add_argument('--data', default=str(ROOT / 'electron' / 'ui' / 'current.json'))
    args = parser.parse_args()
    try:
        if args.action == 'accuracy':
            from accuracy import report
            result = report()
        elif args.action == 'record-actual':
            from accuracy import record_actual, report
            body = json.load(sys.stdin)
            record_actual(args.event, body.get('actual', ''), body.get('sourceUrl', ''))
            result = report()
        elif args.action == 'calendar':
            result = calendar()
        elif args.action == 'saved':
            saved = saved_report(args.event)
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
