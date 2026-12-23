"""USD calendar and per-event Gemini research. Secrets never leave this backend."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import inspect
import json
import math
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request
import argparse

from calendar_events import ET, normalize, read_json  # noqa: F401 - re-exported
from config import (
    CALENDAR_DIR as _CALENDAR_DIR,
    CALENDAR_CURRENCIES,
    FF_FEED_URL as FEED_URL,
    FF_SOURCE_URL as SOURCE_URL,
    GEMINI_DEFAULT_MODELS,
    RESEARCH_ENSEMBLE_N,
    RESEARCH_TEMPERATURE,
    UA_FF_FEED,
)
from dates import shift_ym
from file_lock import lock_exclusive
from forecast import config
from http_util import open_url
from live_data import ROOT, atomic_json, stamp
from log_util import warn
from research_stream import emit as _stream_emit

CACHE = _CALENDAR_DIR
TTL = 900
ACTUALS_TTL = 120
# When a timed release is already past but still missing an actual, hunt harder.
HOT_ACTUALS_TTL = 15
HOT_ACTUALS_WINDOW_S = 8 * 3600
FEED_429_BACKOFF_S = 900


def _in_feed_backoff(now):
    saved = read_json(CACHE / 'feed-backoff.json', {})
    try:
        until = datetime.fromisoformat(saved['until'])
    except (KeyError, TypeError, ValueError):
        return False
    return now < until


def _record_feed_backoff(now, retry_after=None):
    wait_s = FEED_429_BACKOFF_S
    if retry_after is not None:
        try:
            wait_s = max(300, min(3600, int(float(retry_after))))
        except (TypeError, ValueError):
            pass
    atomic_json(CACHE / 'feed-backoff.json', {
        'until': (now + timedelta(seconds=wait_s)).isoformat(),
        'recordedAt': now.isoformat(),
        'reason': 'HTTP 429',
    })


def _seed_actuals_cache(coverage, values, now):
    if not coverage:
        return
    cache_path = CACHE / 'actuals.json'
    saved = read_json(cache_path, {})
    if saved.get('coverageStart') != coverage:
        saved = {}
    prior = {actual_key(row): row for row in saved.get('values', [])}
    prior.update({actual_key(row): {**row, 'fetchedAt': now.isoformat()} for row in (values or [])})
    atomic_json(cache_path, dict(
        coverageStart=coverage, checkedAt=now.isoformat(),
        fetchedAt=now.isoformat(), values=list(prior.values()), failed=False,
    ))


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


def soft_actual_key(event):
    """Fallback match when feed vs page timestamps disagree by minutes."""
    when = datetime.fromisoformat(event['date']).astimezone(ET).date().isoformat()
    return (event.get('currency'), ' '.join(event['title'].split()).casefold(), when)


def _soft_actual_index(rows):
    soft, ambiguous = {}, set()
    for row in rows:
        try:
            key = soft_actual_key(row)
        except (TypeError, ValueError):
            continue
        prior = soft.get(key)
        if prior and prior.get('actual') != row.get('actual'):
            ambiguous.add(key)
        soft[key] = row
    for key in ambiguous:
        soft.pop(key, None)
    return soft


def _recent_pending_without_actual(schedule_events, saved_values, now):
    """True when a timed release is past but still has no cached actual (hunt window)."""
    have = set()
    soft_have = set()
    for row in saved_values or []:
        try:
            have.add(actual_key(row))
            soft_have.add(soft_actual_key(row))
        except (TypeError, ValueError):
            continue
    for event in schedule_events or []:
        if not event.get('timeKnown'):
            continue
        try:
            when = datetime.fromisoformat(event['date'])
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None or when > now:
            continue
        if (now - when).total_seconds() > HOT_ACTUALS_WINDOW_S:
            continue
        if event.get('actual'):
            continue
        try:
            if actual_key(event) in have or soft_actual_key(event) in soft_have:
                continue
        except (TypeError, ValueError):
            continue
        return True
    return False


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
    hunting = _recent_pending_without_actual(schedule.get('events'), saved.get('values'), now)
    ttl = HOT_ACTUALS_TTL if hunting else ACTUALS_TTL
    try:
        age = (now - datetime.fromisoformat(saved['checkedAt'])).total_seconds()
    except (KeyError, TypeError, ValueError):
        age = ttl
    if not 0 <= age < ttl:
        try:
            values = released_actuals(coverage, now)
            prior = {actual_key(row): row for row in saved.get('values', [])}
            prior.update({actual_key(row): {**row, 'fetchedAt': now.isoformat()} for row in values})
            saved = dict(coverageStart=coverage, checkedAt=now.isoformat(),
                         fetchedAt=now.isoformat(), values=list(prior.values()), failed=False)
        except (OSError, ValueError, HTTPError, URLError) as error:
            warn('actuals refresh failed', error)
            saved = {**saved, 'coverageStart': coverage, 'checkedAt': now.isoformat(), 'failed': True}
        atomic_json(cache_path, saved)

    values = {actual_key(row): row for row in saved.get('values', [])}
    soft_values = _soft_actual_index(saved.get('values', []))
    events = []
    for original in schedule['events']:
        event = dict(original)
        result = values.get(actual_key(event)) or soft_values.get(soft_actual_key(event))
        # A scheduled time passing does not establish that a result was published.
        if result and event.get('timeKnown') and datetime.fromisoformat(event['date']) <= now:
            source = 'Forex Factory calendar' if 'forexfactory.com' in str(result.get('sourceUrl') or '') else (
                'FRED' if str(result.get('providerEventId') or '').startswith('fred:') else 'Forex Factory calendar')
            event.update(actual=result['actual'], actualSource=source,
                         actualSourceUrl=result['sourceUrl'], actualFetchedAt=result.get('fetchedAt') or saved.get('fetchedAt'),
                         providerEventId=result['providerEventId'])
        events.append(event)

    # Cloud Run often cannot scrape ForexFactory HTML; fill gaps from FRED for known USD prints.
    try:
        from fred_actuals import fill_missing_actuals
        fred_rows = fill_missing_actuals(events, now)
    except Exception as error:  # never break the calendar on a FRED outage
        warn('fred actuals fallback', error)
        fred_rows = []
    if fred_rows:
        prior = {actual_key(row): row for row in saved.get('values', [])}
        prior.update({actual_key(row): row for row in fred_rows})
        saved = dict(
            coverageStart=coverage,
            checkedAt=saved.get('checkedAt') or now.isoformat(),
            fetchedAt=now.isoformat(),
            values=list(prior.values()),
            failed=bool(saved.get('failed')) and not any(e.get('actual') for e in events),
        )
        atomic_json(cache_path, saved)

    pending_actuals = sum(
        1 for e in events
        if e.get('timeKnown') and not e.get('actual')
        and datetime.fromisoformat(e['date']) <= now
        and (now - datetime.fromisoformat(e['date'])).total_seconds() <= HOT_ACTUALS_WINDOW_S
    )
    have_any = any(e.get('actual') for e in events) or bool(saved.get('fetchedAt'))
    ff_failed = bool(saved.get('failed'))
    result = {**schedule, 'events': events, 'actualsFetchedAt': saved.get('fetchedAt'),
              'actualsStatus': (
                  'current' if have_any and (not ff_failed or fred_rows) else
                  'stale' if ff_failed and saved.get('fetchedAt') else
                  'unavailable' if ff_failed else 'current'
              ),
              'actualsPollSeconds': HOT_ACTUALS_TTL if pending_actuals else ACTUALS_TTL,
              'pendingActuals': pending_actuals,
              'actualsSource': 'Forex Factory public calendar + FRED fallback',
              'actualsWarning': (
                  'Forex Factory actuals could not be refreshed; showing FRED prints where available, otherwise pending.'
                  if ff_failed and fred_rows else
                  'Actual results could not be refreshed. Previously received results are kept; missing results remain pending.'
                  if ff_failed else ''
              )}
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


def save_calendar(result, refresh_archive=True):
    atomic_json(CACHE / 'calendar.json', result)
    try:
        from surprise_index import save_events
        save_events(result.get('events'))
    except Exception as error:
        warn('surprise history', error)
    if refresh_archive:
        try:
            from ff_archive import refresh as archive_week
            archive_week(skip_if_fresh_s=TTL)
        except TypeError:
            try:
                from ff_archive import refresh as archive_week
                archive_week()
            except Exception as error:
                warn('ff archive', error)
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
        cache_current = cached and cached.get('currencies') == list(CALENDAR_CURRENCIES)
        if cache_current and 0 <= (now - datetime.fromisoformat(cached['fetchedAt'])).total_seconds() < TTL:
            result = with_actuals({**cached, 'stale': False}, now)
            return save_calendar(result, refresh_archive=False) if result != cached else result

        last_error = None
        result = None
        if not _in_feed_backoff(now):
            try:
                req = Request(FEED_URL, headers={'User-Agent': UA_FF_FEED, 'Accept': 'application/json'})
                with open_url(req, timeout=15) as response:
                    raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError('Calendar response is too large.')
                result = {**normalize(json.loads(raw)), 'fetchedAt': stamp(), 'source': 'Forex Factory',
                          'sourceUrl': SOURCE_URL, 'feedUrl': FEED_URL, 'stale': False}
            except HTTPError as error:
                last_error = error
                if error.code == 429:
                    retry_after = error.headers.get('Retry-After') if getattr(error, 'headers', None) else None
                    _record_feed_backoff(now, retry_after)
                    warn('calendar feed rate-limited (HTTP 429); falling back to public calendar page', error)
            except (OSError, ValueError, URLError) as error:
                last_error = error

        if result is None:
            try:
                from calendar_actuals import weekly_schedule
                sched, page_actuals, page_url = weekly_schedule(now, currencies=CALENDAR_CURRENCIES, opener=open_url)
                _seed_actuals_cache(sched.get('coverageStart'), page_actuals, now)
                result = {**sched, 'fetchedAt': stamp(), 'source': 'Forex Factory',
                          'sourceUrl': SOURCE_URL, 'feedUrl': page_url, 'stale': False}
            except (OSError, ValueError, HTTPError, URLError):
                if cached:
                    reason = 'rate-limited (HTTP 429)' if getattr(last_error, 'code', None) == 429 else 'provider unreachable'
                    return with_actuals({**cached, 'stale': True, 'offline': True, 'offlineReason': reason,
                                         'cachedAt': cached.get('fetchedAt'),
                                         'warning': 'Calendar refresh failed. Showing the last saved schedule; event times may have changed.'}, now)
                raise ValueError('The calendar provider is unavailable. Please try again shortly.') from None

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
        return save_calendar(result, refresh_archive=not _in_feed_backoff(now))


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
    conditional_re = re.compile(r'\bif\s+(?:the\s+actual\b|it\s+prints\b|above\b|below\b|stronger\b|weaker\b)', re.I)
    for i, b in enumerate(blocks or []):
        if b.get('kind') == 'heading' and 'gold' in b.get('text', '').lower():
            for next_b in (blocks[i + 1:i + 3] if i + 1 < len(blocks) else []):
                if next_b.get('kind') == 'paragraph':
                    val = next_b.get('text', '').lower()
                    if conditional_re.search(val):
                        return None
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
            if conditional_re.search(val):
                return None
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
        if re.search(rf'(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])', text_to_search):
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


_CRAWL_STOPWORDS = {
    'about', 'after', 'against', 'also', 'been', 'before', 'between', 'both', 'could', 'data',
    'during', 'economic', 'economy', 'from', 'have', 'higher', 'index', 'into', 'latest', 'level',
    'lower', 'market', 'month', 'more', 'most', 'next', 'over', 'percent', 'period', 'previous',
    'price', 'prices', 'prior', 'rate', 'rates', 'reading', 'readings', 'recent', 'release',
    'report', 'should', 'since', 'some', 'such', 'than', 'that', 'their', 'them', 'then', 'there',
    'these', 'they', 'this', 'through', 'under', 'united', 'states', 'using', 'very', 'week',
    'were', 'what', 'when', 'where', 'which', 'while', 'will', 'with', 'would', 'year',
}
_INLINE_CIT_RE = re.compile(r'\[(?:C)?(\d+(?:\s*,\s*(?:C)?\d+)*)\]', re.I)


def _crawled_docs_from_context(context):
    raw = (context or {}).get('crawledSources')
    docs = raw.get('docs') if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out = []
    for d in docs or []:
        if not isinstance(d, dict):
            continue
        try:
            doc_id = int(d.get('id'))
        except (TypeError, ValueError):
            continue
        if doc_id <= 0 or not safe_url(d.get('url')) or not str(d.get('excerpt') or '').strip():
            continue
        out.append({
            'id': doc_id,
            'tag': d.get('tag') or f'C{doc_id}',
            'agency': str(d.get('agency') or urlparse(d['url']).hostname or 'Primary Source')[:120],
            'title': str(d.get('title') or urlparse(d['url']).hostname)[:300],
            'url': d['url'],
            'published': str(d.get('published') or '')[:20],
            'kind': str(d.get('kind') or 'crawled'),
            'excerpt': str(d.get('excerpt') or ''),
        })
    return out


def _inline_citation_ids(text, valid_ids):
    found = set()
    for match in _INLINE_CIT_RE.finditer(text or ''):
        for tok in match.group(1).split(','):
            num_s = re.sub(r'[^0-9]', '', tok)
            if num_s:
                val = int(num_s)
                if val in valid_ids:
                    found.add(val)
    return sorted(found)


def _content_tokens(text):
    return {
        tok for tok in re.findall(r'[a-z][a-z0-9]{3,}', (text or '').lower())
        if tok not in _CRAWL_STOPWORDS
    }


def _match_crawled_citations(paragraph_text, crawled_docs, fallback_cited_ids=None):
    """Resolve verified crawled source IDs supporting a paragraph (explicit [id] markers or deterministic content match)."""
    if not crawled_docs or not paragraph_text:
        return []
    valid_ids = {d['id'] for d in crawled_docs}
    explicit = _inline_citation_ids(paragraph_text, valid_ids)
    if explicit:
        return explicit

    from claim_check import number_found, numbers_in, pool
    para_nums = numbers_in(paragraph_text)
    para_tokens = _content_tokens(paragraph_text)
    fallback_set = set(fallback_cited_ids or ())
    scored = []
    for doc in crawled_docs:
        doc_blob = f"{doc['agency']} {doc['title']} {doc['excerpt']}"
        doc_tokens = _content_tokens(doc_blob)
        overlap = len(para_tokens & doc_tokens)
        num_hit = False
        if para_nums:
            doc_pool = pool(doc['excerpt'])
            if doc_pool and any(number_found(raw, val, doc_pool) for raw, val in para_nums):
                num_hit = True
        score = (3 if num_hit else 0) + overlap + (1 if doc['id'] in fallback_set else 0)
        if num_hit or overlap >= 3 or (doc['id'] in fallback_set and overlap >= 2):
            scored.append((score, doc['id']))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return sorted(doc_id for _, doc_id in scored[:3])


def _crawled_sources_payload(crawled_docs, supported_ids, fallback_background):
    """Split crawled docs into verified cited `sources` and remaining `backgroundSources` (URL-deduplicated)."""
    supported_set = set(supported_ids)
    sources = [
        {
            'id': d['id'],
            'agency': d['agency'],
            'title': d['title'],
            'url': d['url'],
            'published': d.get('published') or '',
            'kind': d.get('kind') or 'crawled',
            'evidence': 'crawled source',
        }
        for d in crawled_docs if d['id'] in supported_set
    ]
    used_urls = {s['url'] for s in sources}
    background = []
    for d in crawled_docs:
        if d['url'] not in used_urls:
            used_urls.add(d['url'])
            background.append({
                'id': d['id'],
                'agency': d['agency'],
                'title': d['title'],
                'url': d['url'],
                'category': 'Crawled Primary Source',
            })
    for s in (fallback_background or []):
        if safe_url(s.get('url')) and s['url'] not in used_urls:
            used_urls.add(s['url'])
            background.append(s)
    return sources, background


def _crawled_prompt_section(crawled_docs, is_past=False):
    if not crawled_docs:
        return ''
    if is_past:
        return '''
CRAWLED PRIMARY SOURCES (LOCAL FREE CRAWL — CLOSED-BOOK GROUNDING):
- The JSON field crawledSources contains live crawled official agency releases, Federal Reserve documents, and trusted news headlines fetched for this release.
- Use crawledSources (alongside verifiedActual and realizedGoldMoves when present) as your authoritative live evidence base. Do NOT rely on unverified memory.
- Cite supporting sources inline using their exact numeric ID in square brackets (e.g., [1], [2]) immediately after each fact or figure drawn from crawledSources. Never invent IDs not present in crawledSources.
'''
    return '''
CRAWLED PRIMARY SOURCES (LOCAL FREE CRAWL — CLOSED-BOOK GROUNDING):
- The JSON field crawledSources contains live crawled official agency pages, regional Fed nowcasts, Federal Reserve documents, and consensus-scrubbed macro news headlines fetched locally.
- Use crawledSources together with localIndicators.leadingIndicators and localIndicators.quantNowcast as your authoritative live evidence base.
- Cite the exact numeric IDs of crawledSources that support your analysis both inline as [1], [2] in componentBuildUp / drivers / risks AND in the JSON array citedSources (integers matching crawledSources[].id). Never cite IDs that are not in crawledSources.
- All crawledSources have been scrubbed of market consensus surveys; never guess or cite market consensus.
'''


def _crawled_payload_summary(crawled_docs):
    return [
        {
            'id': d['id'],
            'agency': d['agency'],
            'title': d['title'],
            'url': d['url'],
            'published': d['published'],
            'kind': d['kind'],
            'excerpt': d['excerpt'],
        }
        for d in crawled_docs
    ]


def research_evidence(text, metadata, event, search_used=None, search_unavailable=None, crawled_docs=None):
    blocks, sources = grounded_blocks(text, metadata)
    supported = {sid for b in blocks for sid in b.get('citations', [])}
    if supported:
        # IDs stay stable: adding background links must never renumber grounding references.
        sources = [dict(source, evidence='search grounding') for source in sources if source['id'] in supported]
        urls = {source['url'] for source in sources}
        background = [source for source in extract_dynamic_sources(text, event) if safe_url(source.get('url')) and source['url'] not in urls]
        return dict(blocks=blocks, sources=sources, backgroundSources=background,
                    evidenceVersion=1, groundingStatus='grounded', evidenceWarning=None)

    if crawled_docs:
        section = ''
        for b in blocks:
            if b.get('kind') == 'heading':
                section = b.get('text', '')
                continue
            if ESTIMATE_SECTIONS.search(section):
                b['citations'] = _inline_citation_ids(b.get('text', ''), {d['id'] for d in crawled_docs})
            else:
                b['citations'] = _match_crawled_citations(b.get('text', ''), crawled_docs)
        supported = sorted({sid for b in blocks for sid in b.get('citations', [])})
        sources, background = _crawled_sources_payload(crawled_docs, supported, extract_dynamic_sources(text, event))
        warning = (
            None if supported
            else 'Local primary-source crawl ran, but no statement in this report matched a crawled source. Treat it as unverified analysis.'
        )
        return dict(blocks=blocks, sources=sources, backgroundSources=background,
                    evidenceVersion=1, groundingStatus='grounded' if supported else 'unverified',
                    evidenceWarning=warning)

    background = [source for source in extract_dynamic_sources(text, event) if safe_url(source.get('url'))]
    return dict(blocks=blocks, sources=[], backgroundSources=background,
                evidenceVersion=1, groundingStatus='unverified',
                evidenceWarning=ungrounded_warning(search_used, search_unavailable))


# Forward-looking report sections: predictions, never checkable facts.
ESTIMATE_SECTIONS = re.compile(r'exact prediction|gold direction|likely outcome|could mean for usd|could change the view|takeaway', re.I)
ACTUAL_LINE = re.compile(r'(?:Official Actual Value|Actual Released Value|Actual Value)\W*:\s*(.+)', re.I)


def check_report(result, event, context=None):
    """Mark every paragraph of a research report: checked (a web source matched it through search grounding, or
    every number in it is in the app's data), estimate (a forward-looking section) or unchecked. A post-release
    'actual value' line is checked against the actual the calendar recorded."""
    from claim_check import CHECKED, UNCHECKED, ESTIMATE, check_sentence, numbers_in, pool, summarise
    from accuracy import numeric
    numbers = pool(
        context or {},
        {k: event.get(k) for k in ('actual', 'consensus', 'previous', 'forecast')},
        result.get('predictedValue'),
        result.get('quantBaseline'),
        result.get('appliedAdjustment'),
        result.get('rangeLow'),
        result.get('rangeHigh'),
    )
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
            if result.get('crawlUsed'):
                c = check_sentence(text, numbers, 'the crawled primary sources and indicator data')
                if c['status'] == UNCHECKED and numbers_in(text):
                    block.update(status=UNCHECKED, why=c['why'])
                else:
                    block.update(status=CHECKED, why='Supported by the cited crawled primary source.')
            else:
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


def frozen_lookup(event_id):
    """Read-only lookup of the immutable scored prediction from accuracy.LEDGER."""
    if not isinstance(event_id, str) or not re.fullmatch(r'[a-f0-9]{24}', event_id):
        return {}
    try:
        from accuracy import LEDGER
        if not LEDGER.exists():
            return {}
        data = read_json(LEDGER) or {}
        row = (data.get('events') or {}).get(event_id)
        if not isinstance(row, dict):
            return {}
        hours = row.get('hoursBeforeRelease')
        if hours is None and row.get('scheduledAt') and row.get('predictedAt'):
            try:
                hours = round(
                    (datetime.fromisoformat(row['scheduledAt']) - datetime.fromisoformat(row['predictedAt'])).total_seconds() / 3600.0,
                    2,
                )
            except (TypeError, ValueError):
                hours = None
        return {
            'frozenPrediction': row.get('prediction'),
            'frozenPredictedAt': row.get('predictedAt'),
            'frozenGoldDirection': row.get('goldDirection'),
            'hoursBeforeRelease': hours,
        }
    except Exception:
        return {}


def saved_report(event_id):
    saved = read_json(research_path(event_id))
    if not saved:
        try:
            from database import get_event_research
            saved = get_event_research(event_id)
        except Exception:
            pass
    saved = safe_saved_report(saved)
    if saved:
        frozen = frozen_lookup(event_id)
        if frozen:
            saved = {**saved, **frozen}
    return saved


# 2 = blind to consensus. 3 = FRED leading indicators. 4 = structured JSON schema, quant nowcaster overlay, conditional Gold.
# 5 = published quant point and calibrated range, live-input confidence cap, claims nowcast.
PROMPT_VERSION = 5

RESEARCH_MODELS = list(GEMINI_DEFAULT_MODELS)
GEMINI_ERRORS = {400: 'Intelligent Engine rejected the request. Please check your API key.',
                 401: 'Intelligent Engine authentication failed. Check your API key.',
                 403: 'Intelligent Engine access was denied. Check the project key and access.',
                 404: 'The configured Intelligent Engine model is unavailable.',
                 503: 'Intelligent Engine is busy. Please try again shortly.'}

RESEARCH_RESPONSE_SCHEMA = {
    'type': 'object',
    'properties': {
        'abstain': {'type': 'boolean'},
        'abstentionReason': {'type': 'string'},
        'predictedValue': {'type': 'string'},
        'unit': {'type': 'string'},
        'rangeLow': {'type': 'number', 'nullable': True},
        'rangeHigh': {'type': 'number', 'nullable': True},
        'confidence': {'type': 'string', 'enum': ['low', 'medium', 'high']},
        'drivers': {'type': 'array', 'items': {'type': 'string'}},
        'risks': {'type': 'array', 'items': {'type': 'string'}},
        'qualitativeAdjustment': {'type': 'number', 'nullable': True},
        'adjustmentRationale': {'type': 'string'},
        'shockCategory': {'type': 'string', 'enum': ['none', 'strike', 'weather', 'shutdown', 'tariff', 'calendar', 'other']},
        'sourcesAnalyzed': {'type': 'array', 'items': {'type': 'string'}},
        'citedSources': {'type': 'array', 'items': {'type': 'integer'}},
        'estimateRationale': {'type': 'string'},
        'componentBuildUp': {'type': 'string'},
        'likelyVsPrevious': {'type': 'string'},
        'usdTransmission': {'type': 'string'},
        'goldConditional': {
            'type': 'object',
            'properties': {
                'ifAbove': {'type': 'string'},
                'ifBelow': {'type': 'string'},
                'transmission': {'type': 'string'},
            },
            'required': ['ifAbove', 'ifBelow', 'transmission'],
        },
    },
    'required': ['abstain', 'predictedValue', 'unit', 'confidence', 'estimateRationale', 'drivers', 'risks', 'componentBuildUp', 'goldConditional'],
}

BUNDLE_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {
        'eventId': {'type': 'string'},
        'title': {'type': 'string'},
        'abstain': {'type': 'boolean'},
        'abstentionReason': {'type': 'string'},
        'predictedValue': {'type': 'string'},
        'unit': {'type': 'string'},
        'rangeLow': {'type': 'number', 'nullable': True},
        'rangeHigh': {'type': 'number', 'nullable': True},
        'confidence': {'type': 'string', 'enum': ['low', 'medium', 'high']},
        'drivers': {'type': 'array', 'items': {'type': 'string'}},
        'risks': {'type': 'array', 'items': {'type': 'string'}},
        'qualitativeAdjustment': {'type': 'number', 'nullable': True},
        'adjustmentRationale': {'type': 'string'},
        'shockCategory': {'type': 'string', 'enum': ['none', 'strike', 'weather', 'shutdown', 'tariff', 'calendar', 'other']},
        'sourcesAnalyzed': {'type': 'array', 'items': {'type': 'string'}},
        'citedSources': {'type': 'array', 'items': {'type': 'integer'}},
        'estimateRationale': {'type': 'string'},
        'componentBuildUp': {'type': 'string'},
        'likelyVsPrevious': {'type': 'string'},
        'usdTransmission': {'type': 'string'},
    },
    'required': ['eventId', 'title', 'abstain', 'predictedValue', 'unit', 'confidence', 'estimateRationale', 'drivers', 'risks', 'componentBuildUp'],
}

BUNDLE_RESPONSE_SCHEMA = {
    'type': 'object',
    'properties': {
        'items': {'type': 'array', 'items': BUNDLE_ITEM_SCHEMA},
        'accountingCheck': {'type': 'string'},
        'goldConditional': {
            'type': 'object',
            'properties': {
                'ifAbove': {'type': 'string'},
                'ifBelow': {'type': 'string'},
                'transmission': {'type': 'string'},
            },
            'required': ['ifAbove', 'ifBelow', 'transmission'],
        },
    },
    'required': ['items', 'accountingCheck', 'goldConditional'],
}

OVERLAY_MAX_ADJ = {
    'payrolls': 25.0,
    'nfp': 25.0,
    'unrate': 0.1,
    'ahe': 0.10,
    'cpi': 0.10,
    'core_cpi': 0.10,
    'pce': 0.10,
    'core_pce': 0.10,
    'ppi': 0.10,
    'retail': 0.20,
    'ism': 1.0,
    'gdp': 0.30,
    'fomc': 0.25,
    'claims': 15.0,
}


def _overlay_max_adj(quant_nowcast):
    if not isinstance(quant_nowcast, dict) or not quant_nowcast.get('available'):
        return 0.0
    sid = quant_nowcast.get('targetSeries') or ''
    if sid == 'PAYEMS':
        return OVERLAY_MAX_ADJ['payrolls']
    if sid == 'UNRATE':
        return OVERLAY_MAX_ADJ['unrate']
    if sid == 'CES0500000003':
        return OVERLAY_MAX_ADJ['ahe']
    fam = (quant_nowcast.get('family') or '').lower()
    return OVERLAY_MAX_ADJ.get(fam, 0.10)


def _format_quant_value(val, unit, target_series=None):
    if unit == 'K':
        return f'{round(val):.0f}K'
    if unit == '%':
        decimals = 2 if target_series == 'DFEDTARU' else 1
        return f'{val:.{decimals}f}%'
    return f'{val:.1f}'


def _is_primary_grounded(context):
    ctx = context or {}
    li = ctx.get('leadingIndicators') or {}
    official = li.get('officialNowcasts') or {}
    has_official = bool((official.get('clevelandFed') or {}).get('available') or official.get('gdpNow'))
    has_quant = bool((ctx.get('quantNowcast') or {}).get('available'))
    has_crawl = bool(_crawled_docs_from_context(ctx))
    return bool(li.get('used') or has_official or has_quant or has_crawl)


def should_abstain(event, context, search_used):
    """Abstain when a mapped release has no live inputs, or an unmapped release has no usable evidence."""
    ctx = context or {}
    li = ctx.get('leadingIndicators') or {}
    used = li.get('used') or []
    official = li.get('officialNowcasts') or {}
    has_official = bool((official.get('clevelandFed') or {}).get('available') or official.get('gdpNow'))
    has_quant = bool((ctx.get('quantNowcast') or {}).get('available'))
    has_crawl = bool(_crawled_docs_from_context(ctx))
    has_live = bool(used or has_official or has_quant)
    if li.get('kind') and not has_live and not has_crawl:
        return True, 'Insufficient evidence: this mapped release has no live FRED inputs, official nowcast, quantitative baseline, or crawled primary source.'
    if not search_used and not used and not has_official and not has_quant and not has_crawl:
        return True, 'Insufficient evidence: no primary leading indicators, official nowcasts, crawled sources, or live web search results are available.'
    if not search_used and li.get('kind') is None and not has_quant and not has_official and not has_crawl:
        return True, 'Insufficient evidence: unsupported release without mapped leading indicators, crawled sources, or live web search.'
    return False, None


_CONFIDENCE_RANK = {'low': 0, 'medium': 1, 'high': 2}


def _required_live_inputs_present(event, context):
    ctx = context or {}
    li = ctx.get('leadingIndicators') or {}
    used = set(li.get('used') or [])
    official = li.get('officialNowcasts') or {}
    kind = li.get('kind')
    title = str((event or {}).get('title') or '').lower()
    if kind in ('cpi', 'pce', 'inflation_exp'):
        return bool((official.get('clevelandFed') or {}).get('available') or used)
    if kind in ('gdp', 'gdp_price'):
        return bool(official.get('gdpNow') or 'GDPNOW' in used)
    if kind == 'payrolls':
        return 'ICSA' in used
    if kind == 'claims':
        return bool(used & {'ICSA', 'CCSA'})
    if kind == 'fed' or 'federal funds' in title:
        return bool(used & {'DFEDTARU', 'DFEDTARL', 'DTB3', 'DGS2', 'FEDTARMD', 'DFF'})
    if kind:
        return bool(used)
    return bool(used or official.get('clevelandFed') or official.get('gdpNow') or (ctx.get('quantNowcast') or {}).get('available'))


def confidence_cap(event, context, search_used):
    """Highest confidence the live evidence can support."""
    ctx = context or {}
    li = ctx.get('leadingIndicators') or {}
    used = li.get('used') or []
    official = li.get('officialNowcasts') or {}
    has_official = bool((official.get('clevelandFed') or {}).get('available') or official.get('gdpNow'))
    has_quant = bool((ctx.get('quantNowcast') or {}).get('available'))
    has_crawl = bool(_crawled_docs_from_context(ctx))
    if has_quant and _required_live_inputs_present(event, ctx):
        return 'high', None
    if has_quant or used or has_official:
        return 'medium', 'High confidence needs the quantitative nowcast and the mapped live inputs.'
    if search_used or has_crawl:
        return 'low', 'Only web or crawled evidence is available, so confidence stays low.'
    return 'low', 'Live inputs are missing, so confidence stays low.'


def apply_confidence_cap(report, event, context, search_used):
    if not isinstance(report, dict) or report.get('abstained'):
        return report
    cap, reason = confidence_cap(event, context, search_used)
    current = str(report.get('confidence') or 'medium').strip().lower()
    if current not in _CONFIDENCE_RANK:
        current = 'medium'
    if _CONFIDENCE_RANK[current] > _CONFIDENCE_RANK[cap]:
        report['confidenceCappedFrom'] = current
        report['confidence'] = cap
        report['confidenceCapReason'] = reason
    else:
        report['confidence'] = current
    return report


def _is_blinded_key(key):
    k = str(key).strip().lower()
    return k in {'consensus', 'forecast'} or k.startswith('actual')


def blind_event(event):
    """The event as the model may see it: recursively strip consensus, forecast, and actual* fields."""
    if isinstance(event, dict):
        return {
            key: blind_event(value)
            for key, value in event.items()
            if not _is_blinded_key(key)
        }
    if isinstance(event, list):
        return [blind_event(item) for item in event]
    if isinstance(event, tuple):
        return [blind_event(item) for item in event]
    return event


def build_research_request(event, context, now):
    """System prompt and user contents for a pre-release estimate.

    The model forecasts from the previous reading and primary evidence only. It is never given the
    consensus, so its number is independent and the accuracy ledger can show whether it adds anything.
    """
    event_title = event.get('title', 'USD Economic Event')
    previous = event.get('previous', 'N/A')
    quant = (context or {}).get('quantNowcast') or {}
    crawled_docs = _crawled_docs_from_context(context)
    crawl_block = _crawled_prompt_section(crawled_docs, is_past=False)
    quant_block = ''
    if quant.get('available'):
        max_adj = _overlay_max_adj(quant)
        quant_block = f'''
QUANTITATIVE NOWCASTER BASELINE & BOUNDED MACRO OVERLAY ROLE:
- A deterministic walk-forward quantitative baseline is provided in localIndicators.quantNowcast:
  pointEstimate={quant.get('formatted')} ({quant.get('pointEstimate')}), 80% interval=[{quant.get('rangeLow')}, {quant.get('rangeHigh')}], OOS MAE={quant.get('oosMae')}, modelType={quant.get('modelType')}.
- Act as a macro overlay and risk analyst: start from quantNowcast.pointEstimate and explain its driver contributions.
- Only apply a non-zero qualitativeAdjustment (clamped strictly to [-{max_adj}, +{max_adj}]) if a documented macro shock (strike, weather, shutdown, tariff, calendar) is evidenced; otherwise set qualitativeAdjustment=0 and shockCategory="none".
'''
    prompt = f'''You are an elite Wall Street institutional quantitative macro economist nowcasting the upcoming USD release: '{event_title}'.
The previous reading is '{previous}'. The market consensus is not provided, and you must not look it up, estimate it, or cite analyst forecast surveys for this release: give your own independent estimate from primary data and leading indicators.

PRIMARY GROUNDING LAYER:
The JSON input field localIndicators.leadingIndicators holds primary structured data (FRED series with referencePeriod alignment, yoy/12m_ago context, BLS reference-week comparisons, officialNowcasts such as Cleveland Fed Inflation Nowcast / Atlanta Fed GDPNow, and fedContext policy/rate signals). Treat localIndicators.leadingIndicators as your PRIMARY authoritative grounding layer and cite series by FRED ID. Readings flagged "available": false could not be downloaded. Never invent indicator values not present in the input or a cited source.
{crawl_block}{quant_block}
CRITICAL ACCURACY & QUANTITATIVE NOWCAST INSTRUCTION:
Calculate your point estimate reproducibly from primary components and leading indicators:
1. Inflation (CPI / PPI / PCE): decompose food, energy, shelter/services, core goods, PPI pass-through, and Cleveland Fed Nowcast.
2. Employment & Labor (Claims / NFP / Unemployment Rate / AHE): evaluate BLS reference-week ICSA/CCSA, YoY NSA ADP vs SA PAYEMS, and labor slack.
3. PMIs & Surveys (ISM Manufacturing / Services): evaluate Empire State, Philly Fed, Prices Paid, INDPRO, SRVPRD, and retail activity.
4. Consumption (Retail Sales / Personal Spending & Income): evaluate motor vehicles, retail gasoline, and core control drivers.
5. GDP & FOMC: anchor on GDPNow / fedContext (DFEDTARU/DFEDTARL, DTB3/DGS2 spreads, FEDTARMD, Taylor/Balanced rules).

GOLD DIRECTION (XAU/USD) — CONDITIONAL TRANSMISSION ONLY:
Never state an unconditional Gold direction ("Bullish" or "Bearish") on its own. You MUST express Gold transmission strictly conditionally in goldConditional:
- ifAbove: exact Gold reaction if the actual release prints above consensus (e.g. "Bearish (Down) via higher US real yields and stronger USD" or "Bullish (Up) for inverted labor weakness releases")
- ifBelow: exact Gold reaction if the actual release prints below consensus
- transmission: 1-2 sentences explaining the real-yield and USD transmission channel.

OUTPUT FORMAT:
Return valid JSON matching the requested schema (with abstain, abstentionReason, predictedValue, unit, rangeLow, rangeHigh, confidence, estimateRationale, drivers, risks, qualitativeAdjustment, adjustmentRationale, shockCategory, sourcesAnalyzed, citedSources, componentBuildUp, likelyVsPrevious, usdTransmission, goldConditional).
- estimateRationale (REQUIRED): Write 3-4 direct, plain-English sentences clearly explaining WHY you came up with this exact predictedValue rather than higher or lower. Walk through the anchor/baseline (quantNowcast or previous reading), the exact FRED indicator figures and crawled source facts [1], [2] that moved or held the estimate, and why qualitativeAdjustment was 0 or non-zero.
- drivers (REQUIRED): Include 3-5 concrete, quantified bullet strings tying specific FRED series / crawled evidence to the estimate.
- componentBuildUp (REQUIRED): Show the concrete step-by-step factor math leading to predictedValue.
If verified inputs and crawled/live evidence are insufficient, set abstain=true and predictedValue="Insufficient evidence" rather than guessing.
'''
    local_ctx = {k: v for k, v in (context or {}).items() if k != 'crawledSources'}
    user_payload = {'researchTimestamp': now.isoformat(), 'event': blind_event(event), 'localIndicators': local_ctx}
    if crawled_docs:
        user_payload['crawledSources'] = _crawled_payload_summary(crawled_docs)
    if quant.get('available'):
        user_payload['maxQualitativeAdjustment'] = _overlay_max_adj(quant)
    contents = [{'role': 'user', 'parts': [{'text': json.dumps(user_payload)}]}]
    return prompt, contents


def generate_report(prompt, contents, settings, timeout, search=True, generation=None):
    """Ask the Intelligent Engine for a report: Gemini with Google Search on every key first, then without search,
    then automatically failing over across CoArena, NVIDIA NIM, and SEA-LION keys when quota is exhausted.

    Returns (raw response, model, search_used, search_unavailable). search_unavailable says why search was not
    used ('quota', 'rejected', 'unreachable') so the report can tell the reader instead of failing silently.
    search=False skips Google Search (closed-book answers over the documents in contents); generation adds to
    generationConfig, for example a JSON response schema.
    """
    from llm_client import generate_content
    return generate_content(
        contents=contents,
        settings=settings,
        timeout=timeout,
        system_instruction=prompt,
        generation_config={'maxOutputTokens': 8000, **(generation or {})},
        search=search,
        gemini_models=RESEARCH_MODELS,
        opener=open_url,
    )


def _generate_with_schema_fallback(prompt, contents, settings, timeout, generation, search=True):
    try:
        return generate_report(prompt, contents, settings, timeout=timeout, search=search, generation=generation)
    except ValueError as err:
        if search and 'rejected' in str(err).lower():
            raw, model, used_search, _unavail = generate_report(
                prompt, contents, settings, timeout=timeout, search=False, generation=generation,
            )
            return raw, model, used_search, 'rejected'
        raise


def _parse_structured_json(text):
    raw = (text or '').strip()
    if not raw:
        return None
    cleaned = re.sub(r'^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$', r'\1', raw, flags=re.I | re.S).strip()
    if cleaned.startswith('{'):
        try:
            obj = json.loads(cleaned)
            return obj if isinstance(obj, dict) else None
        except (ValueError, TypeError):
            pass
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start:end + 1])
            return obj if isinstance(obj, dict) else None
        except (ValueError, TypeError):
            return None
    return None


def _apply_quant_overlay(parsed, quant_nowcast):
    if not isinstance(quant_nowcast, dict) or not quant_nowcast.get('available'):
        return {}
    baseline = float(quant_nowcast['pointEstimate'])
    max_adj = _overlay_max_adj(quant_nowcast)
    raw_val = parsed.get('qualitativeAdjustment')
    try:
        raw_adj = float(raw_val) if raw_val is not None and math.isfinite(float(raw_val)) else 0.0
    except (TypeError, ValueError):
        raw_adj = 0.0
    shock_cat = str(parsed.get('shockCategory') or 'none').strip().lower()
    rationale = str(parsed.get('adjustmentRationale') or '').strip()
    if shock_cat == 'none' or not rationale:
        applied_adj = 0.0
        clamped = not math.isclose(raw_adj, 0.0, rel_tol=1e-9, abs_tol=1e-9)
    else:
        applied_adj = max(-max_adj, min(max_adj, raw_adj))
        clamped = not math.isclose(applied_adj, raw_adj, rel_tol=1e-9, abs_tol=1e-9)

    final_val = baseline + applied_adj
    if quant_nowcast.get('family') == 'ism':
        final_val = max(0.0, min(100.0, final_val))
    elif quant_nowcast.get('targetSeries') == 'UNRATE':
        final_val = max(0.0, final_val)

    formatted = _format_quant_value(final_val, quant_nowcast.get('unit', ''), quant_nowcast.get('targetSeries'))
    quant_drivers = [
        {
            'id': str(d.get('id') or ''),
            'label': str(d.get('label') or d.get('id') or ''),
            'value': d.get('value'),
            'beta': d.get('beta'),
            'contribution': d.get('contribution'),
        }
        for d in (quant_nowcast.get('drivers') or [])
        if isinstance(d, dict)
    ]
    out = {
        'predictedValue': formatted,
        'unit': quant_nowcast.get('unit', ''),
        'quantBaseline': round(baseline, 4),
        'quantModelType': quant_nowcast.get('modelType'),
        'quantBaselineMean': quant_nowcast.get('baselineMean'),
        'quantOosMae': quant_nowcast.get('oosMae'),
        'quantDrivers': quant_drivers,
        'rawAdjustment': round(raw_adj, 4),
        'appliedAdjustment': round(applied_adj, 4),
        'adjustmentClamped': clamped,
        'shockCategory': shock_cat,
        'adjustmentMaxBound': max_adj,
        'adjustmentRationale': rationale,
        'rangeLow': (round(float(quant_nowcast['rangeLow']) + applied_adj, 4)
                     if quant_nowcast.get('rangeLow') is not None else parsed.get('rangeLow')),
        'rangeHigh': (round(float(quant_nowcast['rangeHigh']) + applied_adj, 4)
                      if quant_nowcast.get('rangeHigh') is not None else parsed.get('rangeHigh')),
    }
    return out


def _quant_drivers_sentence(quant_meta):
    if not isinstance(quant_meta, dict) or quant_meta.get('quantBaseline') is None:
        return ''
    unit = quant_meta.get('unit') or ''
    parts = [f"Quantitative baseline ({quant_meta.get('quantModelType') or 'nowcaster'}): {quant_meta['quantBaseline']}{unit}"]
    if quant_meta.get('quantBaselineMean') is not None:
        parts.append(f"anchor {quant_meta['quantBaselineMean']}{unit}")
    drv_bits = []
    for d in (quant_meta.get('quantDrivers') or [])[:5]:
        lbl = d.get('label') or d.get('id') or ''
        val = d.get('value')
        contrib = d.get('contribution')
        if lbl and val is not None:
            bit = f"{lbl} ({d.get('id')}) = {val}" if d.get('id') else f"{lbl} = {val}"
            if contrib is not None:
                bit += f" (impact {contrib:+.4g})"
            drv_bits.append(bit)
    head = ', '.join(parts) + '.'
    if drv_bits:
        head += ' Key model inputs: ' + '; '.join(drv_bits) + '.'
    return head


def _render_structured_blocks(parsed, pred_val, quant_meta=None, gold_cond=None):
    blocks = []

    rationale = str(parsed.get('estimateRationale') or '').strip()
    adj_rat = str((quant_meta or {}).get('adjustmentRationale') or parsed.get('adjustmentRationale') or '').strip()
    why_parts = []
    if rationale:
        why_parts.append(rationale)
    elif str(parsed.get('componentBuildUp') or '').strip():
        why_parts.append(str(parsed.get('componentBuildUp')).strip())
    if quant_meta and quant_meta.get('quantBaseline') is not None:
        adj_val = quant_meta.get('appliedAdjustment', 0.0)
        if adj_val and adj_rat:
            why_parts.append(f"Macro shock overlay ({adj_val:+.4g}, {quant_meta.get('shockCategory', 'other')}): {adj_rat}")
        elif not rationale:
            q_sent = _quant_drivers_sentence(quant_meta)
            if q_sent:
                why_parts.append(q_sent)
            why_parts.append('No documented macro shock warranted deviating from the quantitative baseline (applied adjustment: +0).')
    if why_parts:
        blocks.append({'kind': 'heading', 'text': 'Why this estimate', 'citations': []})
        for wp in why_parts:
            blocks.append({'kind': 'paragraph', 'text': wp, 'citations': []})

    blocks.append({'kind': 'heading', 'text': 'Quantitative component build-up', 'citations': []})
    comp_text = str(parsed.get('componentBuildUp') or '').strip()
    if quant_meta and quant_meta.get('quantBaseline') is not None:
        overlay_note = (
            f"Quant baseline: {quant_meta['quantBaseline']}{quant_meta.get('unit', '')}; "
            f"applied qualitative shock adjustment: {quant_meta['appliedAdjustment']:+.4g} "
            f"(shockCategory={quant_meta.get('shockCategory', 'none')}, bound=+/-{quant_meta.get('adjustmentMaxBound')})."
        )
        q_sent = _quant_drivers_sentence(quant_meta)
        extra = '\n'.join(p for p in (overlay_note, q_sent if q_sent and q_sent not in comp_text else '') if p)
        comp_text = f'{comp_text}\n{extra}'.strip()
    blocks.append({'kind': 'paragraph', 'text': comp_text or 'Derived from supplied primary leading indicators.', 'citations': []})

    drivers = [str(d).strip() for d in (parsed.get('drivers') or []) if str(d).strip()]
    if drivers:
        blocks.append({'kind': 'heading', 'text': 'Leading indicators driving the estimate', 'citations': []})
        for d in drivers:
            blocks.append({'kind': 'paragraph', 'text': d, 'citations': []})

    likely = str(parsed.get('likelyVsPrevious') or '').strip()
    if likely:
        blocks.append({'kind': 'heading', 'text': 'Likely outcome vs the previous reading', 'citations': []})
        blocks.append({'kind': 'paragraph', 'text': likely, 'citations': []})

    blocks.append({'kind': 'heading', 'text': 'Exact prediction value', 'citations': []})
    blocks.append({'kind': 'paragraph', 'text': str(pred_val or 'Insufficient evidence'), 'citations': []})

    gc = gold_cond if isinstance(gold_cond, dict) else (parsed.get('goldConditional') if isinstance(parsed.get('goldConditional'), dict) else {})
    if_above = str(gc.get('ifAbove') or 'Bearish via stronger USD and higher real yields').strip()
    if_below = str(gc.get('ifBelow') or 'Bullish via softer USD and lower real yields').strip()
    trans = str(gc.get('transmission') or '').strip()
    gold_para = f'If above consensus -> {if_above}; if below consensus -> {if_below}.'
    if trans:
        gold_para = f'{gold_para} {trans}'
    blocks.append({'kind': 'heading', 'text': 'Gold direction (XAU/USD)', 'citations': []})
    blocks.append({'kind': 'paragraph', 'text': gold_para, 'citations': []})

    usd_tr = str(parsed.get('usdTransmission') or '').strip()
    if usd_tr:
        blocks.append({'kind': 'heading', 'text': 'What it could mean for USD', 'citations': []})
        blocks.append({'kind': 'paragraph', 'text': usd_tr, 'citations': []})

    risks = [str(r).strip() for r in (parsed.get('risks') or []) if str(r).strip()]
    if risks:
        blocks.append({'kind': 'heading', 'text': 'What could change the view & contrary risks', 'citations': []})
        for r in risks:
            blocks.append({'kind': 'paragraph', 'text': r, 'citations': []})

    srcs = [str(s).strip() for s in (parsed.get('sourcesAnalyzed') or []) if str(s).strip()]
    blocks.append({'kind': 'heading', 'text': 'Sources and indicators analyzed', 'citations': []})
    for item in (srcs or ['Primary FRED leading indicators and official statistical releases.']):
        blocks.append({'kind': 'paragraph', 'text': item, 'citations': []})

    return blocks


def _structured_to_evidence(parsed, raw_text, metadata, event, search_used, search_unavailable, pred_val, quant_meta=None, gold_cond=None, crawled_docs=None):
    raw_blocks, raw_sources = grounded_blocks(raw_text, metadata)
    supported_ids = sorted({sid for b in raw_blocks for sid in b.get('citations', [])})
    blocks = _render_structured_blocks(parsed, pred_val, quant_meta=quant_meta, gold_cond=gold_cond)
    rendered_md = '\n'.join(f"## {b['text']}" if b['kind'] == 'heading' else b['text'] for b in blocks)

    if supported_ids:
        sources = [dict(source, evidence='search grounding') for source in raw_sources if source['id'] in supported_ids]
        for b in blocks:
            if b.get('kind') == 'paragraph' and b.get('text') != str(pred_val):
                b['citations'] = list(supported_ids)
                break
        urls = {s['url'] for s in sources}
        background = [s for s in extract_dynamic_sources(rendered_md, event) if safe_url(s.get('url')) and s['url'] not in urls]
        return {
            'blocks': blocks,
            'sources': sources,
            'backgroundSources': background,
            'evidenceVersion': 1,
            'groundingStatus': 'grounded',
            'evidenceWarning': None,
        }

    if crawled_docs:
        valid_ids = {d['id'] for d in crawled_docs}
        raw_cited = parsed.get('citedSources') if isinstance(parsed, dict) else []
        model_cited = sorted({int(x) for x in (raw_cited or []) if isinstance(x, (int, float)) and int(x) in valid_ids})
        section = ''
        for b in blocks:
            if b.get('kind') == 'heading':
                section = b.get('text', '')
                continue
            if b.get('text') == str(pred_val) or ESTIMATE_SECTIONS.search(section):
                b['citations'] = _inline_citation_ids(b.get('text', ''), valid_ids)
                continue
            b['citations'] = _match_crawled_citations(b.get('text', ''), crawled_docs, fallback_cited_ids=model_cited)
        matched_ids = sorted({sid for b in blocks for sid in b.get('citations', [])})
        if not matched_ids and model_cited:
            for b in blocks:
                if b.get('kind') == 'paragraph' and b.get('text') != str(pred_val):
                    b['citations'] = list(model_cited)
                    matched_ids = list(model_cited)
                    break
        sources, background = _crawled_sources_payload(crawled_docs, matched_ids, extract_dynamic_sources(rendered_md, event))
        warning = (
            None if matched_ids
            else 'Local primary-source crawl ran, but no statement in this report matched a crawled source. Treat it as unverified analysis.'
        )
        return {
            'blocks': blocks,
            'sources': sources,
            'backgroundSources': background,
            'evidenceVersion': 1,
            'groundingStatus': 'grounded' if matched_ids else 'unverified',
            'evidenceWarning': warning,
        }

    background = [s for s in extract_dynamic_sources(rendered_md, event) if safe_url(s.get('url'))]
    return {
        'blocks': blocks,
        'sources': [],
        'backgroundSources': background,
        'evidenceVersion': 1,
        'groundingStatus': 'unverified',
        'evidenceWarning': ungrounded_warning(search_used, search_unavailable),
    }


def _normalize_abstained(report, reason):
    blocks = [dict(b) for b in (report.get('blocks') or [])]
    found_heading = False
    for idx, b in enumerate(blocks):
        if b.get('kind') == 'heading' and re.fullmatch(r'exact prediction value', b.get('text', '').strip(), re.I):
            found_heading = True
            if idx + 1 < len(blocks) and blocks[idx + 1].get('kind') == 'paragraph':
                blocks[idx + 1] = {**blocks[idx + 1], 'text': 'Insufficient evidence'}
            else:
                blocks.insert(idx + 1, {'kind': 'paragraph', 'text': 'Insufficient evidence', 'citations': []})
            break
    if not found_heading:
        blocks = [
            {'kind': 'heading', 'text': 'Exact prediction value', 'citations': []},
            {'kind': 'paragraph', 'text': 'Insufficient evidence', 'citations': []},
            *blocks,
        ]
    out = {
        **report,
        'blocks': blocks,
        'abstained': True,
        'abstentionReason': reason,
        'predictedValue': 'Insufficient evidence',
        'confidence': 'low',
        'goldDirection': 'Neutral (Sideways)',
        'goldBasis': 'abstained',
    }
    out.pop('goldLean', None)
    return out


def _single_research_sample(event, context, settings, now, timeout, temperature):
    crawled_docs = _crawled_docs_from_context(context)
    use_search = (not crawled_docs) and (settings.get('search') is not False)
    prompt, base_contents = build_research_request(event, context, now)
    gen_cfg = {
        'responseMimeType': 'application/json',
        'responseSchema': RESEARCH_RESPONSE_SCHEMA,
        'temperature': temperature,
    }
    raw, used_model, search_used, search_unavailable = _generate_with_schema_fallback(
        prompt, base_contents, settings, timeout=timeout, generation=gen_cfg, search=use_search,
    )
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Intelligent Engine did not finish the report. No new research was saved.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    queries = metadata.get('webSearchQueries', [])
    suggestions_html = metadata.get('searchEntryPoint', {}).get('renderedContent', '')
    primary_grounded = _is_primary_grounded(context)
    quant = (context or {}).get('quantNowcast') or {}

    parsed = _parse_structured_json(text)
    if parsed is None and text.lstrip().startswith('{'):
        _stream_emit('prompt', 'Received truncated JSON — retrying once for complete structured report', level='warn', tag='RETRY')
        retry_cfg = {'responseMimeType': 'application/json', 'temperature': temperature}
        raw, used_model, search_used, search_unavailable = _generate_with_schema_fallback(
            prompt, base_contents, settings, timeout=timeout, generation=retry_cfg, search=use_search,
        )
        candidate = (raw.get('candidates') or [{}])[0]
        if candidate.get('finishReason') != 'STOP':
            raise ValueError('Intelligent Engine did not finish the report. No new research was saved.')
        text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
        metadata = candidate.get('groundingMetadata', {})
        queries = metadata.get('webSearchQueries', [])
        suggestions_html = metadata.get('searchEntryPoint', {}).get('renderedContent', '')
        parsed = _parse_structured_json(text)
        if parsed is None and text.lstrip().startswith('{'):
            raise ValueError('Intelligent Engine returned an incomplete JSON response. Please retry.')
    if parsed is not None:
        quant_meta = _apply_quant_overlay(parsed, quant) if quant.get('available') else {}
        pred_val = quant_meta.get('predictedValue') or str(parsed.get('predictedValue') or '').strip() or 'Insufficient evidence'
        evidence = _structured_to_evidence(
            parsed, text, metadata, event, search_used, search_unavailable, pred_val,
            quant_meta=quant_meta, crawled_docs=crawled_docs,
        )
        blocks = evidence['blocks']
        if not blocks:
            raise ValueError('Intelligent Engine did not return an analysis. No researched prediction was saved. Try again.')
        structured_fields = {
            'unit': quant_meta.get('unit') or parsed.get('unit', ''),
            'rangeLow': quant_meta.get('rangeLow') if quant_meta else parsed.get('rangeLow'),
            'rangeHigh': quant_meta.get('rangeHigh') if quant_meta else parsed.get('rangeHigh'),
            'confidence': parsed.get('confidence', 'medium'),
            'estimateRationale': str(parsed.get('estimateRationale') or '').strip(),
            'componentBuildUp': str(parsed.get('componentBuildUp') or '').strip(),
            'drivers': parsed.get('drivers') or [],
            'risks': parsed.get('risks') or [],
            'goldConditional': parsed.get('goldConditional'),
            'abstained': False,
        }
        if quant_meta:
            structured_fields.update(quant_meta)
        result = {
            **evidence,
            **structured_fields,
            'searchQueries': queries,
            'searchSuggestionsHtml': suggestions_html,
            'model': used_model,
            'predictedValue': pred_val,
            **gold_fields(event, pred_val, None),
            'searchUsed': search_used,
            'searchUnavailable': search_unavailable,
            'crawlUsed': bool(crawled_docs),
            'crawledCount': len(crawled_docs),
            'primaryGrounded': primary_grounded,
            'promptVersion': PROMPT_VERSION,
        }
        abstain_missing, reason = should_abstain(event, context, search_used)
        llm_abstained = (bool(parsed.get('abstain')) or pred_val.lower() == 'insufficient evidence') and not quant.get('available')
        if abstain_missing or llm_abstained:
            result = _normalize_abstained(result, reason or parsed.get('abstentionReason') or 'Model abstained due to insufficient evidence.')
        else:
            result = apply_confidence_cap(result, event, context, search_used)
        return result

    # Legacy / mocked plain-Markdown fallback
    evidence = research_evidence(text, metadata, event, search_used, search_unavailable, crawled_docs=crawled_docs)
    blocks = evidence['blocks']
    if not blocks:
        raise ValueError('Intelligent Engine did not return an analysis. No researched prediction was saved. Try again.')
    pred_val = extract_exact_prediction(text, blocks)
    model_dir = extract_gold_direction(text, blocks)
    result = {
        **evidence,
        'searchQueries': queries,
        'searchSuggestionsHtml': suggestions_html,
        'model': used_model,
        'predictedValue': pred_val,
        'abstained': False,
        **gold_fields(event, pred_val, model_dir),
        'searchUsed': search_used,
        'searchUnavailable': search_unavailable,
        'crawlUsed': bool(crawled_docs),
        'crawledCount': len(crawled_docs),
        'primaryGrounded': primary_grounded,
        'promptVersion': PROMPT_VERSION,
    }
    abstain_missing, reason = should_abstain(event, context, search_used)
    if abstain_missing or str(pred_val or '').strip().lower() == 'insufficient evidence':
        result = _normalize_abstained(result, reason or 'Insufficient evidence.')
    else:
        result = apply_confidence_cap(result, event, context, search_used)
    return result


def _select_ensemble_median(samples):
    if len(samples) == 1:
        return samples[0]
    from accuracy import numeric
    non_abstained = [s for s in samples if not s.get('abstained')]
    if not non_abstained:
        chosen = dict(samples[0])
        chosen.update(ensembleCount=len(samples), ensembleSpread=None, ensembleValues=[])
        return chosen

    numeric_items = []
    for s in non_abstained:
        num = numeric(s.get('predictedValue'))
        if num:
            numeric_items.append((num[0], num[1], num[2], s))

    if numeric_items:
        ordered = sorted(numeric_items, key=lambda item: item[0])
        mid = len(ordered) // 2
        _, _, chosen_scale, chosen_sample = ordered[mid]
        vals = [round(item[0] / chosen_scale, 6) for item in ordered]
        spread = round((ordered[-1][0] - ordered[0][0]) / chosen_scale, 6)
        chosen = dict(chosen_sample)
        chosen.update(ensembleCount=len(samples), ensembleSpread=spread, ensembleValues=vals)
        return chosen

    str_vals = [str(s.get('predictedValue') or '') for s in non_abstained]
    mode_val = max(set(str_vals), key=str_vals.count)
    chosen = dict(next(s for s in non_abstained if str(s.get('predictedValue') or '') == mode_val))
    chosen.update(ensembleCount=len(samples), ensembleSpread=None, ensembleValues=str_vals)
    return chosen


def call_research(event, context, settings, now, ensemble_n=1):
    n = max(1, int(ensemble_n or 1))
    # Pre-call abstention only when search is explicitly disabled before calling and no primary data exists.
    if settings.get('search') is False:
        abstain, reason = should_abstain(event, context, search_used=False)
        if abstain:
            return _normalize_abstained(
                {
                    'blocks': [],
                    'sources': [],
                    'backgroundSources': get_authoritative_sources_for_event(event),
                    'evidenceVersion': 1,
                    'groundingStatus': 'unverified',
                    'evidenceWarning': ungrounded_warning(False, None),
                    'searchQueries': [],
                    'searchSuggestionsHtml': '',
                    'model': settings.get('model') or RESEARCH_MODELS[0],
                    'searchUsed': False,
                    'searchUnavailable': None,
                    'primaryGrounded': _is_primary_grounded(context),
                    'promptVersion': PROMPT_VERSION,
                },
                reason,
            )

    per_timeout = 50 if n > 1 else 90
    temp = 0.15 if n > 1 else RESEARCH_TEMPERATURE
    if n == 1:
        return _single_research_sample(event, context, settings, now, timeout=per_timeout, temperature=temp)

    samples = []
    last_err = None
    for idx in range(n):
        _stream_emit('prompt', f'Running ensemble sample {idx + 1}/{n}', tag='RUN')
        try:
            samples.append(_single_research_sample(event, context, settings, now, timeout=per_timeout, temperature=temp))
        except Exception as err:
            last_err = err
            _stream_emit('prompt', f'Ensemble sample {idx + 1}/{n} failed', level='warn', tag='WARN', detail=str(err)[:160])
    if not samples:
        raise last_err
    chosen = _select_ensemble_median(samples)
    if chosen.get('ensembleValues'):
        _stream_emit('verify', f"Ensemble median selected: {chosen.get('predictedValue')}", level='ok', tag='MEDIAN', detail=f"samples={chosen.get('ensembleValues')}")
    return chosen


def gold_fields(event, predicted, model_direction):
    """The gold call shown and frozen for an estimate.
    Tier-1 macro movers use gold_call.call(title, predicted, consensus).
    Abstentions and non-Tier-1 releases emit Neutral (Sideways) instead of speculative LLM Gold calls.
    """
    if str(predicted or '').strip().lower() == 'insufficient evidence':
        return {'goldDirection': 'Neutral (Sideways)', 'goldBasis': 'abstained'}
    from gold_call import call, rule
    title = event.get('title')
    r = rule(title)
    if not r:
        return {'goldDirection': 'Neutral (Sideways)', 'goldBasis': 'non-tier1', 'modelGoldDirection': model_direction}
    ruled = call(title, predicted, event.get('consensus'))
    conditional = {'goldIfAbove': r['ifAbove'], 'goldIfBelow': r['ifBelow']}
    if ruled and ruled['direction']:
        out = {
            'goldDirection': ruled['direction'],
            'goldBasis': 'rule',
            'goldLean': ruled['lean'],
            'modelGoldDirection': model_direction,
            **conditional,
        }
        if 'withinDeadZone' in ruled:
            out['withinDeadZone'] = ruled['withinDeadZone']
        if 'deadZone' in ruled:
            out['deadZone'] = ruled['deadZone']
        return out
    if model_direction:
        return {'goldDirection': model_direction, 'goldBasis': 'model', **conditional}
    return {'goldDirection': 'Neutral (Sideways)', 'goldBasis': 'no-consensus', **conditional}


def _realized_gold_moves(event, saved, now):
    out = {}
    event_id = event.get('id')
    if event_id:
        try:
            from accuracy import LEDGER
            if LEDGER.exists():
                data = read_json(LEDGER) or {}
                row = (data.get('events') or {}).get(event_id)
                if isinstance(row, dict):
                    if row.get('goldMove15m'):
                        out['15m'] = row['goldMove15m']
                    if row.get('goldMove'):
                        out['60m'] = row['goldMove']
        except Exception:
            pass
    if isinstance(saved, dict) and isinstance(saved.get('realizedGoldMoves'), dict):
        for w in ('15m', '60m'):
            if w not in out and saved['realizedGoldMoves'].get(w):
                out[w] = saved['realizedGoldMoves'][w]

    if ('15m' not in out or '60m' not in out) and event.get('timeKnown') and event.get('date') and event_deadline(event) <= now:
        try:
            import gold_call
            candles = gold_call._gold_candles()
            if candles:
                computed = gold_call.moves(candles, event['date'])
                for w in ('15m', '60m'):
                    if w not in out and computed.get(w):
                        out[w] = computed[w]
        except Exception:
            pass
    return {k: v for k, v in out.items() if v} or None


def call_post_release_research(event, prior_saved, context, settings, now):
    event_title = event.get('title', 'USD Economic Event')
    consensus = event.get('consensus', 'N/A')
    previous = event.get('previous', 'N/A')
    scheduled_time = event.get('date', 'Recent')

    prior_pred = prior_saved.get('predictedValue') if prior_saved else None
    prior_gold = prior_saved.get('goldDirection') if prior_saved else None
    verified_actual = str(event.get('actual') or '').strip()
    actual_source = event.get('actualSource') or event.get('actualSourceUrl') or 'calendar provider'
    realized_gold = _realized_gold_moves(event, prior_saved, now)

    verified_block = ''
    if verified_actual:
        verified_block += (
            f"\nVerified Calendar Actual: '{verified_actual}' (from {actual_source}). "
            'Treat this as the authoritative official actual; do NOT invent or override it.'
        )
    if realized_gold:
        parts = []
        for w in ('15m', '60m'):
            mv = realized_gold.get(w)
            if isinstance(mv, dict) and mv.get('pct') is not None:
                parts.append(f"{w}: {mv['pct']:+.2f}% ({mv.get('from')} -> {mv.get('to')})")
        if parts:
            verified_block += (
                f"\nRealized XAU/USD Post-Release Moves: {'; '.join(parts)}. "
                "Use these exact realized figures under '## Realized Gold and USD market reaction' and do not invent price moves."
            )

    crawled_docs = _crawled_docs_from_context(context)
    crawl_block = _crawled_prompt_section(crawled_docs, is_past=True)
    use_search = (not crawled_docs) and (settings.get('search') is not False)

    prompt = f'''You are an elite Wall Street institutional macro economist and post-event forensic analyst conducting a rigorous post-mortem on the USD macroeconomic release: '{event_title}'.
This release was scheduled for: {scheduled_time}.
Prior Market Consensus was: '{consensus}'
Prior Previous Reading was: '{previous}'
{f"Our Pre-Release Intelligent Prediction was: '{prior_pred}' with a Gold (XAU/USD) bias of '{prior_gold}'." if prior_pred else "Benchmark: Market Consensus forecast of '" + str(consensus) + "'."}
{verified_block}{crawl_block}

CRITICAL MANDATE:
This news event has ALREADY COME OUT. Use the provided crawledSources (official agencies, Fed documents, and trusted financial news) and verified calendar actual above to confirm the OFFICIAL ACTUAL RELEASED VALUE and explain exactly WHY the prediction or consensus was wrong (or right).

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

    local_ctx = {k: v for k, v in (context or {}).items() if k != 'crawledSources'}
    payload_obj = {
        'researchTimestamp': now.isoformat(),
        'event': event,
        'priorPrediction': prior_pred,
        'localIndicators': local_ctx,
    }
    if crawled_docs:
        payload_obj['crawledSources'] = _crawled_payload_summary(crawled_docs)
    if verified_actual:
        payload_obj['verifiedActual'] = verified_actual
        payload_obj['actualSource'] = actual_source
    if realized_gold:
        payload_obj['realizedGoldMoves'] = realized_gold
    base_contents = [{'role': 'user', 'parts': [{'text': json.dumps(payload_obj)}]}]
    raw, used_model, search_used, search_unavailable = generate_report(
        prompt, base_contents, settings, timeout=50, search=use_search, generation={'temperature': RESEARCH_TEMPERATURE},
    )
    if not raw.get('candidates'):
        raise ValueError('Intelligent Engine could not complete post-release analysis.')

    candidate = raw['candidates'][0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Post-release research did not finish. Previous analysis was preserved.')
    content = candidate.get('content', {})
    text = ''.join(p.get('text', '') for p in content.get('parts', []) if p.get('text') and not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    evidence = research_evidence(text, metadata, event, search_used, search_unavailable, crawled_docs=crawled_docs)
    blocks = evidence['blocks']

    actual_val = extract_actual_value(text, blocks) or (verified_actual or None)
    outcome = extract_prediction_outcome(text, blocks)
    why_wrong = extract_why_wrong(text, blocks)

    out = {
        **evidence,
        'model': used_model,
        'actualValue': actual_val,
        'predictionOutcome': outcome,
        'whyWrong': why_wrong,
        'isPostRelease': True,
        'searchUsed': search_used,
        'searchUnavailable': search_unavailable,
        'crawlUsed': bool(crawled_docs),
        'crawledCount': len(crawled_docs),
        'predictedValue': prior_pred,
        'goldDirection': prior_gold,
    }
    if verified_actual:
        out['verifiedActual'] = verified_actual
        out['actualSource'] = actual_source
    if realized_gold:
        out['realizedGoldMoves'] = realized_gold
    return out


def _is_mocked(fn):
    return type(fn).__module__.startswith('unittest.mock')


def _safe_crawl_event(event, leading_ctx, is_past, now):
    try:
        import event_crawler
        if _is_mocked(event_crawler.crawl_for_event):
            return event_crawler.crawl_for_event(event, leading_indicators=leading_ctx, is_past=is_past, now=now)
        if CACHE != _CALENDAR_DIR and event_crawler.CACHE == _CALENDAR_DIR / 'crawl' and not _is_mocked(event_crawler.http_get):
            return None
        return event_crawler.crawl_for_event(event, leading_indicators=leading_ctx, is_past=is_past, now=now)
    except Exception as error:
        warn(f"local event crawl failed for {(event or {}).get('title') or 'event'}", error)
        return None


def _safe_crawl_bundle(bundle_events, leading_by_id, is_past, now):
    try:
        import event_crawler
        if _is_mocked(event_crawler.crawl_for_bundle):
            return event_crawler.crawl_for_bundle(bundle_events, leading_by_id=leading_by_id, is_past=is_past, now=now)
        if CACHE != _CALENDAR_DIR and event_crawler.CACHE == _CALENDAR_DIR / 'crawl' and not _is_mocked(event_crawler.http_get):
            return None
        return event_crawler.crawl_for_bundle(bundle_events, leading_by_id=leading_by_id, is_past=is_past, now=now)
    except Exception as error:
        warn('local bundle crawl failed', error)
        return None


def _safe_nowcast_event(event, leading_ctx, now):
    try:
        import leading_indicators
        import nowcaster
        if _is_mocked(nowcaster.nowcast_event):
            return nowcaster.nowcast_event(event, leading_ctx, now=now)
        if CACHE != _CALENDAR_DIR and leading_indicators.CACHE == _CALENDAR_DIR / 'leading' and not _is_mocked(leading_indicators.cached_rows):
            return None
        if (not leading_ctx or not leading_ctx.get('used')) and _is_mocked(leading_indicators.for_event):
            return None
        return nowcaster.nowcast_event(event, leading_ctx, now=now)
    except Exception:
        return None


def bundle_events_for_timestamp(events, target_event):
    """Find all USD High/Medium events sharing target_event's exact ISO timestamp when len >= 2."""
    if not target_event or not target_event.get('timeKnown') or not target_event.get('date'):
        return [target_event] if target_event else []
    if target_event.get('currency', 'USD') != 'USD' or target_event.get('impact') not in ('High', 'Medium'):
        return [target_event]
    try:
        target_dt = datetime.fromisoformat(target_event['date']).astimezone(timezone.utc)
    except ValueError:
        return [target_event]
    group = []
    for ev in (events or []):
        if not ev or not ev.get('timeKnown') or not ev.get('date'):
            continue
        if ev.get('currency', 'USD') != 'USD' or ev.get('impact') not in ('High', 'Medium'):
            continue
        try:
            ev_dt = datetime.fromisoformat(ev['date']).astimezone(timezone.utc)
        except ValueError:
            continue
        if ev_dt == target_dt:
            group.append(ev)
    if len(group) < 2:
        return [target_event]
    return sorted(group, key=lambda e: (e.get('title') or '', e.get('id') or ''))


def _series_levels_for_accounting(series_id, bundle_contexts, now):
    for ctx in bundle_contexts.values():
        hist = (ctx.get('historicalSeries') or {}).get(series_id)
        if hist:
            return {str(r[0])[:7]: float(r[1]) for r in hist if r and len(r) >= 2 and r[1] is not None}
    try:
        import leading_indicators
        if CACHE != _CALENDAR_DIR and leading_indicators.CACHE == _CALENDAR_DIR / 'leading' and not _is_mocked(leading_indicators.cached_rows):
            return {}
        rows, _, _ = leading_indicators.cached_rows(series_id, now)
        return {str(r[0])[:7]: float(r[1]) for r in rows if r and len(r) >= 2 and r[1] is not None}
    except Exception:
        return {}


def _enforce_bundle_accounting(bundle_reports, bundle_events, bundle_contexts, now):
    """Verify YoY vs trailing-11m-index + MoM accounting identities across CPI/PCE bundle pairs."""
    from accuracy import numeric
    by_title = {}
    for ev in bundle_events:
        t = (ev.get('title') or '').strip().lower()
        by_title[t] = ev['id']

    pairs = [
        ('cpi m/m', 'cpi y/y', 'CPIAUCSL'),
        ('core cpi m/m', 'core cpi y/y', 'CPILFESL'),
        ('pce price index m/m', 'pce price index y/y', 'PCEPI'),
        ('core pce price index m/m', 'core pce price index y/y', 'PCEPILFE'),
    ]
    notes = []
    for mom_t, yoy_t, sid in pairs:
        mom_id = next((eid for t, eid in by_title.items() if mom_t in t and ('core' in t) == ('core' in mom_t)), None)
        yoy_id = next((eid for t, eid in by_title.items() if yoy_t in t and ('core' in t) == ('core' in yoy_t)), None)
        if not mom_id or not yoy_id:
            continue
        mom_rep = bundle_reports.get(mom_id)
        yoy_rep = bundle_reports.get(yoy_id)
        if not mom_rep or not yoy_rep or mom_rep.get('abstained') or yoy_rep.get('abstained'):
            continue
        m_num = numeric(mom_rep.get('predictedValue'))
        y_num = numeric(yoy_rep.get('predictedValue'))
        if not m_num or not y_num or m_num[1] != '%' or y_num[1] != '%':
            continue
        ctx = bundle_contexts.get(mom_id) or {}
        ref_m = ((ctx.get('leadingIndicators') or {}).get('referencePeriod') or {}).get('endMonth')
        if not ref_m:
            continue
        levels = _series_levels_for_accounting(sid, bundle_contexts, now)
        prev_level = levels.get(shift_ym(ref_m, -1))
        ago12_level = levels.get(shift_ym(ref_m, -12))
        if not prev_level or not ago12_level:
            continue
        implied_yoy = round((prev_level * (1.0 + m_num[0] / 100.0) / ago12_level - 1.0) * 100.0, 1)
        if abs(y_num[0] - implied_yoy) > 0.1 + 1e-9:
            old_str = yoy_rep['predictedValue']
            yoy_rep['predictedValue'] = f'{implied_yoy:.1f}%'
            yoy_rep['accountingAdjustedFrom'] = old_str
            yoy_rep['accountingImpliedYoy'] = implied_yoy
            # Re-render exact prediction block so blocks match the adjusted YoY value
            for i, b in enumerate(yoy_rep.get('blocks') or []):
                if b.get('kind') == 'heading' and re.fullmatch(r'exact prediction value', b.get('text', '').strip(), re.I):
                    if i + 1 < len(yoy_rep['blocks']) and yoy_rep['blocks'][i + 1].get('kind') == 'paragraph':
                        yoy_rep['blocks'][i + 1]['text'] = yoy_rep['predictedValue']
                    break
            notes.append(f'{sid}: adjusted YoY from {old_str} to {yoy_rep["predictedValue"]} to match MoM {mom_rep["predictedValue"]}.')
        else:
            notes.append(f'{sid}: YoY {yoy_rep["predictedValue"]} consistent with MoM {mom_rep["predictedValue"]}.')

    for rep in bundle_reports.values():
        rep['accountingIdentityChecked'] = True
        if notes:
            rep['accountingNote'] = '; '.join(notes)


def call_bundle_research(bundle_events, bundle_contexts, settings, now):
    """Forecast simultaneous same-timestamp USD events in a single joint call with accounting identities and one composite Gold call."""
    from leading_indicators import for_event
    per_event_ctx = {}
    is_mapped = isinstance(bundle_contexts, dict) and bundle_events and bundle_events[0]['id'] in bundle_contexts
    for ev in bundle_events:
        eid = ev['id']
        base_ctx = dict(bundle_contexts[eid]) if is_mapped else dict(bundle_contexts or {})
        if 'leadingIndicators' not in base_ctx:
            base_ctx['leadingIndicators'] = for_event(ev, now)
        if 'quantNowcast' not in base_ctx:
            qn = _safe_nowcast_event(blind_event(ev), base_ctx.get('leadingIndicators'), now)
            if qn and qn.get('available'):
                base_ctx['quantNowcast'] = qn
        per_event_ctx[eid] = base_ctx

    shared_crawled_docs = []
    for ctx in per_event_ctx.values():
        docs = _crawled_docs_from_context(ctx)
        if docs:
            shared_crawled_docs = docs
            break

    bundle_inputs = []
    for ev in bundle_events:
        eid = ev['id']
        ctx = per_event_ctx[eid]
        local_ctx = {k: v for k, v in ctx.items() if k != 'crawledSources'}
        item = {
            'event': blind_event(ev),
            'localIndicators': local_ctx,
        }
        if (ctx.get('quantNowcast') or {}).get('available'):
            item['maxQualitativeAdjustment'] = _overlay_max_adj(ctx['quantNowcast'])
        bundle_inputs.append(item)

    crawl_block = _crawled_prompt_section(shared_crawled_docs, is_past=False)
    use_search = (not shared_crawled_docs) and (settings.get('search') is not False)
    prompt = f'''You are an elite Wall Street institutional quantitative macro economist jointly nowcasting simultaneous same-timestamp USD releases.
Market consensus is NOT provided and must NEVER be looked up or cited.
Treat each event's localIndicators.leadingIndicators and localIndicators.quantNowcast as your PRIMARY authoritative grounding layer.
{crawl_block}When quantNowcast is available, start from quantNowcast.pointEstimate and apply qualitativeAdjustment (within [-maxQualitativeAdjustment, +maxQualitativeAdjustment]) ONLY for documented macro shocks; otherwise set qualitativeAdjustment=0 and shockCategory="none".
For EVERY event in items, you MUST fill:
- estimateRationale: 2-4 direct, plain-English sentences explaining WHY you arrived at that exact estimate (citing specific FRED series, quantNowcast drivers, and crawled sources [1], [2]).
- componentBuildUp: step-by-step math or factor breakdown behind the estimate.
- drivers: 2-4 concrete quantified drivers, and risks: 2-3 contrary risks.
Enforce joint cross-series accounting identities across simultaneous releases (e.g., CPI/PCE y/y consistent with trailing 11m index + predicted m/m; NFP + UNRATE + AHE labor consistency).
Provide conditional-only XAU/USD Gold transmission in goldConditional (ifAbove / ifBelow / transmission); never emit an unconditional Gold call.
Return ONLY valid JSON matching BUNDLE_RESPONSE_SCHEMA with one entry per eventId in items.'''

    bundle_payload = {'researchTimestamp': now.isoformat(), 'bundleEvents': bundle_inputs}
    if shared_crawled_docs:
        bundle_payload['crawledSources'] = _crawled_payload_summary(shared_crawled_docs)
    contents = [{'role': 'user', 'parts': [{'text': json.dumps(bundle_payload)}]}]
    gen_cfg = {
        'responseMimeType': 'application/json',
        'responseSchema': BUNDLE_RESPONSE_SCHEMA,
        'temperature': RESEARCH_TEMPERATURE,
    }
    raw, used_model, search_used, search_unavailable = _generate_with_schema_fallback(
        prompt, contents, settings, timeout=90, generation=gen_cfg, search=use_search,
    )
    candidate = (raw.get('candidates') or [{}])[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError('Intelligent Engine did not finish the bundled report. No new research was saved.')
    text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
    metadata = candidate.get('groundingMetadata', {})
    queries = metadata.get('webSearchQueries', [])
    suggestions_html = metadata.get('searchEntryPoint', {}).get('renderedContent', '')
    parsed = _parse_structured_json(text)
    if not isinstance(parsed, dict) or not isinstance(parsed.get('items'), list) or not parsed.get('items'):
        _stream_emit('prompt', 'Bundled JSON incomplete — retrying once for full rationale & drivers', level='warn', tag='RETRY')
        retry_cfg = {'responseMimeType': 'application/json', 'temperature': RESEARCH_TEMPERATURE}
        raw, used_model, search_used, search_unavailable = _generate_with_schema_fallback(
            prompt, contents, settings, timeout=90, generation=retry_cfg, search=use_search,
        )
        candidate = (raw.get('candidates') or [{}])[0]
        if candidate.get('finishReason') != 'STOP':
            raise ValueError('Intelligent Engine did not finish the bundled report. No new research was saved.')
        text = ''.join(p.get('text', '') for p in candidate.get('content', {}).get('parts', []) if not p.get('thought'))
        metadata = candidate.get('groundingMetadata', {})
        queries = metadata.get('webSearchQueries', [])
        suggestions_html = metadata.get('searchEntryPoint', {}).get('renderedContent', '')
        parsed = _parse_structured_json(text)
    if not isinstance(parsed, dict) or not isinstance(parsed.get('items'), list) or not parsed.get('items'):
        raise ValueError('Intelligent Engine returned an incomplete bundled JSON response. Please retry.')

    raw_items = parsed['items']
    items_by_id = {}
    for idx, ev in enumerate(bundle_events):
        matched = next((it for it in raw_items if isinstance(it, dict) and it.get('eventId') == ev['id']), None)
        if matched is None:
            matched = next((it for it in raw_items if isinstance(it, dict) and (it.get('title') or '').lower() == (ev.get('title') or '').lower()), None)
        if matched is None and idx < len(raw_items) and isinstance(raw_items[idx], dict):
            matched = raw_items[idx]
        items_by_id[ev['id']] = matched or {}

    gold_cond = parsed.get('goldConditional') if isinstance(parsed.get('goldConditional'), dict) else {}
    reports = {}
    for ev in bundle_events:
        eid = ev['id']
        ctx = per_event_ctx[eid]
        item_parsed = items_by_id[eid]
        quant = ctx.get('quantNowcast') or {}
        quant_meta = _apply_quant_overlay(item_parsed, quant) if quant.get('available') else {}
        pred_val = quant_meta.get('predictedValue') or str(item_parsed.get('predictedValue') or '').strip() or 'Insufficient evidence'
        evidence = _structured_to_evidence(
            item_parsed, text, metadata, ev, search_used, search_unavailable, pred_val,
            quant_meta=quant_meta, gold_cond=gold_cond, crawled_docs=shared_crawled_docs,
        )
        rep = {
            **evidence,
            'unit': quant_meta.get('unit') or item_parsed.get('unit', ''),
            'rangeLow': quant_meta.get('rangeLow') if quant_meta else item_parsed.get('rangeLow'),
            'rangeHigh': quant_meta.get('rangeHigh') if quant_meta else item_parsed.get('rangeHigh'),
            'confidence': item_parsed.get('confidence', 'medium'),
            'estimateRationale': str(item_parsed.get('estimateRationale') or '').strip(),
            'componentBuildUp': str(item_parsed.get('componentBuildUp') or '').strip(),
            'drivers': item_parsed.get('drivers') or [],
            'risks': item_parsed.get('risks') or [],
            'goldConditional': gold_cond,
            'abstained': False,
            **quant_meta,
            'searchQueries': queries,
            'searchSuggestionsHtml': suggestions_html,
            'model': used_model,
            'predictedValue': pred_val,
            'searchUsed': search_used,
            'searchUnavailable': search_unavailable,
            'crawlUsed': bool(shared_crawled_docs),
            'crawledCount': len(shared_crawled_docs),
            'primaryGrounded': _is_primary_grounded(ctx),
            'leadingInputs': (ctx.get('leadingIndicators') or {}).get('used', []),
            'promptVersion': PROMPT_VERSION,
        }
        abstain_missing, reason = should_abstain(ev, ctx, search_used)
        llm_abstained = (bool(item_parsed.get('abstain')) or pred_val.lower() == 'insufficient evidence') and not quant.get('available')
        if abstain_missing or llm_abstained:
            rep = _normalize_abstained(rep, reason or item_parsed.get('abstentionReason') or 'Insufficient evidence.')
        else:
            rep = apply_confidence_cap(rep, ev, ctx, search_used)
        reports[eid] = rep

    _enforce_bundle_accounting(reports, bundle_events, per_event_ctx, now)

    # Composite priority-weighted Gold call across the timestamp bundle.
    from gold_call import composite_bundle_call, historical_surprise_std
    comp_inputs = []
    for ev in bundle_events:
        eid = ev['id']
        rep = reports[eid]
        if rep.get('abstained'):
            continue
        sigma = None
        try:
            sigma = historical_surprise_std(ev.get('title'))
        except Exception:
            sigma = None
        comp_inputs.append({
            'eventId': eid,
            'title': ev.get('title'),
            'prediction': rep.get('predictedValue'),
            'consensus': ev.get('consensus'),
            'surpriseStd': sigma,
        })
    comp = composite_bundle_call(comp_inputs) if comp_inputs else {'direction': None, 'primaryEventId': bundle_events[0]['id'], 'weights': {}}
    primary_id = comp.get('primaryEventId') or bundle_events[0]['id']
    bundle_id = f"{bundle_events[0].get('date', '')}_{primary_id}"
    bundle_ids = [ev['id'] for ev in bundle_events]

    for ev in bundle_events:
        eid = ev['id']
        rep = reports[eid]
        rep['bundleId'] = bundle_id
        rep['bundleEventIds'] = bundle_ids
        rep['bundlePrimaryEventId'] = primary_id
        if rep.get('abstained'):
            continue
        if eid == primary_id:
            if comp.get('direction'):
                rep['goldDirection'] = comp['direction']
                rep['goldBasis'] = 'bundle-composite'
                rep['goldLean'] = comp.get('lean')
            else:
                rep['goldDirection'] = 'Neutral (Sideways)'
                rep['goldBasis'] = 'no-consensus'
            if comp.get('ifAbove'):
                rep['goldIfAbove'] = comp['ifAbove']
            if comp.get('ifBelow'):
                rep['goldIfBelow'] = comp['ifBelow']
            if comp.get('compositeZ') is not None:
                rep['compositeZ'] = comp['compositeZ']
            if comp.get('weights'):
                rep['bundleGoldWeights'] = comp['weights']
        else:
            rep['goldDirection'] = 'Neutral (Sideways)'
            rep['goldBasis'] = 'bundle-sibling'
            if comp.get('direction'):
                rep['compositeGoldDirection'] = comp['direction']
        reports[eid] = check_report(rep, ev, per_event_ctx[eid])

    return reports


def _emit_report_highlights(result, is_past=False):
    """Stream concise AI findings (prediction/actual, drivers, risks, Gold call) to the live terminal."""
    if not isinstance(result, dict):
        return
    if is_past:
        if result.get('actualValue'):
            _stream_emit('prompt', f"Actual released: {result['actualValue']}", level='ok', tag='ACTUAL', detail=str(result.get('predictionOutcome') or ''))
        if result.get('whyWrong'):
            _stream_emit('prompt', f"Key takeaway: {str(result['whyWrong'])[:220]}", tag='INSIGHT')
        return
    pred = result.get('predictedValue')
    if pred:
        conf = result.get('confidence')
        rng = ''
        if result.get('rangeLow') is not None and result.get('rangeHigh') is not None:
            rng = f"range {result['rangeLow']}–{result['rangeHigh']}{result.get('unit', '')}"
        detail = ' · '.join(p for p in (f'confidence: {conf}' if conf else '', rng) if p)
        _stream_emit('prompt', f'AI estimate: {pred}', level='ok', tag='EST', detail=detail)
    rationale = str(result.get('estimateRationale') or '').strip()
    if rationale:
        _stream_emit('prompt', f'Why: {rationale}', level='ok', tag='WHY')
    for drv in (result.get('drivers') or [])[:3]:
        txt = str(drv or '').strip()
        if txt:
            _stream_emit('prompt', f'Driver: {txt[:200]}', tag='DRIVER')
    for risk in (result.get('risks') or [])[:2]:
        txt = str(risk or '').strip()
        if txt:
            _stream_emit('prompt', f'Risk: {txt[:200]}', tag='RISK')
    gc = result.get('goldConditional') if isinstance(result.get('goldConditional'), dict) else {}
    if gc.get('ifAbove') or gc.get('ifBelow'):
        _stream_emit(
            'prompt',
            f"Gold (XAU/USD): {result.get('goldDirection') or 'Neutral'}",
            level='ok',
            tag='GOLD',
            detail=f"Above → {gc.get('ifAbove', '—')} | Below → {gc.get('ifBelow', '—')}",
        )


def _call_research_compat(event, context, settings, now, ensemble_n):
    target = getattr(call_research, 'side_effect', None)
    fn = target if callable(target) else call_research
    sig = inspect.signature(fn)
    if 'ensemble_n' in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return call_research(event, context, settings, now, ensemble_n=ensemble_n)
    return call_research(event, context, settings, now)


def research(event_id, data_path, force=False):
    research_path(event_id).parent.mkdir(parents=True, exist_ok=True)
    schedule = calendar()
    if schedule.get('stale'):
        raise ValueError('Refresh the calendar successfully before researching an event.')
    event = next((e for e in schedule['events'] if e['id'] == event_id), None)
    if not event:
        raise ValueError('This event is no longer in the published calendar. Refresh the calendar.')
    if event.get('currency') != 'USD':
        raise ValueError('Research is available for USD releases.')
    now = utcnow()
    is_past = event_deadline(event) <= now
    bundle = [] if is_past else bundle_events_for_timestamp(schedule['events'], event)
    lock_ids = sorted({e['id'] for e in bundle}) if len(bundle) >= 2 else [event_id]

    _stream_emit(
        'init',
        f"{'Post-release forensic analysis' if is_past else 'Blind pre-release forecast'}: {event.get('title', 'USD Event')}",
        tag='POST' if is_past else 'BLIND',
        detail=(f"bundle of {len(bundle)} same-timestamp releases" if len(bundle) >= 2 else (event.get('date') or event.get('dateET') or '')),
    )

    with ExitStack() as stack:
        for lid in lock_ids:
            lock_f = stack.enter_context(research_path(lid).with_suffix('.lock').open('a'))
            try:
                lock_exclusive(lock_f, blocking=False)
            except BlockingIOError:
                raise ValueError('Research for this event is already running. Please wait.') from None

        saved = saved_report(event_id)
        if force:
            _stream_emit('init', 'Force re-run requested — bypassing saved report cache', tag='FRESH')
        elif not is_past:
            if saved and not saved.get('isPostRelease') and saved.get('searchUnavailable') != 'quota' and saved.get('eventSignature') == event_signature(event) and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 300:
                _stream_emit('save', 'Fresh cached forecast (<5m old) — returning saved report', level='ok', tag='CACHE')
                txt = '\n'.join(b.get('text', '') for b in saved.get('blocks', []))
                if not saved.get('predictedValue'):
                    saved['predictedValue'] = extract_exact_prediction(txt, saved.get('blocks', []))
                if not saved.get('goldDirection'):
                    saved['goldDirection'] = extract_gold_direction(txt, saved.get('blocks', []))
                frozen = frozen_lookup(event_id)
                return {**saved, **frozen} if frozen else saved
        else:
            if saved and saved.get('isPostRelease') and saved.get('searchUnavailable') != 'quota' and (now - datetime.fromisoformat(saved['generatedAt'])).total_seconds() < 3600:
                _stream_emit('save', 'Fresh cached post-mortem (<60m old) — returning saved report', level='ok', tag='CACHE')
                frozen = frozen_lookup(event_id)
                return {**saved, **frozen} if frozen else saved

        settings = config()
        from llm_client import has_any_key
        if not has_any_key(settings):
            raise ValueError('Set GEMINI_API_KEY in the project .env to research events.')
        _stream_emit('indicators', 'Loading observed macro snapshot context', tag='SNAP')
        context = observed_context(data_path, now)
        path = research_path(event_id)

        if is_past:
            crawled_post = _safe_crawl_event(event, None, is_past=True, now=now)
            if crawled_post and crawled_post.get('docs'):
                context['crawledSources'] = crawled_post
            _stream_emit('prompt', 'Synthesizing post-release forensic report', tag='PROMPT')
            raw_post = call_post_release_research(event, saved, context, settings, now)
            _emit_report_highlights(raw_post, is_past=True)
            _stream_emit('verify', 'Checking factual claims & citations against release evidence', tag='CHECK')
            result = check_report(raw_post, event, context)
            chk = result.get('check') or {}
            _stream_emit(
                'verify',
                f"Verified {chk.get('checked', 0)}/{chk.get('total', 0)} paragraphs · {len(result.get('sources') or [])} cited source(s)",
                level='ok',
                tag='OK',
                detail=f"Actual: {result.get('actualValue') or 'pending'} · Outcome: {result.get('predictionOutcome') or 'review'}",
            )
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
            _stream_emit('save', 'Saving post-release analysis to SQLite & local cache', level='ok', tag='SAVE')
            atomic_json(path, result)
            try:
                from database import save_event_research
                save_event_research(result)
            except Exception:
                pass
            frozen = frozen_lookup(event_id)
            return {**result, **frozen} if frozen else result

        from accuracy import freeze
        from leading_indicators import for_event
        if len(bundle) >= 2:
            bundle_contexts = {}
            leading_by_id = {}
            _stream_emit('indicators', f'Loading FRED leading indicators for {len(bundle)} bundled releases', tag='FRED')
            for ev_b in bundle:
                ctx_b = dict(context)
                ctx_b['leadingIndicators'] = for_event(ev_b, now)
                leading_by_id[ev_b['id']] = ctx_b['leadingIndicators']
                used_s = ctx_b['leadingIndicators'].get('used') or []
                _stream_emit('indicators', f"{ev_b.get('title')}: {len(used_s)} FRED series", level='ok' if used_s else 'info', tag='FRED', detail=', '.join(used_s[:6]))
                qn = _safe_nowcast_event(blind_event(ev_b), ctx_b['leadingIndicators'], now)
                if qn and qn.get('available'):
                    ctx_b['quantNowcast'] = qn
                    _stream_emit('nowcast', f"{ev_b.get('title')} quant baseline: {qn.get('pointEstimate')}{qn.get('unit', '')}", level='ok', tag='QUANT', detail=f"range {qn.get('rangeLow')}–{qn.get('rangeHigh')} · max adj ±{qn.get('maxQualitativeAdjustment')}")
                bundle_contexts[ev_b['id']] = ctx_b
            crawled_bundle = _safe_crawl_bundle(bundle, leading_by_id, is_past=False, now=now)
            if crawled_bundle and crawled_bundle.get('docs'):
                for ctx_b in bundle_contexts.values():
                    ctx_b['crawledSources'] = crawled_bundle
            _stream_emit('prompt', f'Composing joint blind prompt for {len(bundle)} simultaneous releases', tag='PROMPT')
            bundle_results = call_bundle_research(bundle, bundle_contexts, settings, now)
            _emit_report_highlights(bundle_results.get(event_id), is_past=False)
            _stream_emit('verify', f'Verified claims, guardrails & Gold calls across {len(bundle)} releases', level='ok', tag='OK')
            generated_at = stamp()
            _stream_emit('save', f'Freezing & saving {len(bundle)} bundled forecasts to accuracy ledger', level='ok', tag='SAVE')
            for ev_b in bundle:
                eid_b = ev_b['id']
                res_b = bundle_results[eid_b]
                res_b['leadingInputs'] = bundle_contexts[eid_b]['leadingIndicators'].get('used', [])
                res_b.update(
                    eventId=eid_b, event=ev_b, eventSignature=event_signature(ev_b),
                    generatedAt=generated_at, researchStartedAt=now.isoformat(),
                    calendarFetchedAt=schedule['fetchedAt'], dataFingerprint=context.get('fingerprint'),
                    kind='Intelligent Engine bundled estimate', isPostRelease=False,
                )
                freeze(ev_b, res_b, generated_at)
                atomic_json(research_path(eid_b), res_b)
                try:
                    from database import save_event_research
                    save_event_research(res_b)
                except Exception:
                    pass
            out = bundle_results[event_id]
            frozen = frozen_lookup(event_id)
            return {**out, **frozen} if frozen else out

        _stream_emit('indicators', f"Fetching FRED leading indicators for {event.get('title')}", tag='FRED')
        context['leadingIndicators'] = for_event(event, now)
        used_series = context['leadingIndicators'].get('used') or []
        _stream_emit(
            'indicators',
            f'Loaded {len(used_series)} FRED leading indicator(s)',
            level='ok' if used_series else 'info',
            tag='FRED',
            detail=', '.join(used_series[:8]) if used_series else 'no mapped FRED precursor series',
        )
        crawled_pre = _safe_crawl_event(event, context['leadingIndicators'], is_past=False, now=now)
        if crawled_pre and crawled_pre.get('docs'):
            context['crawledSources'] = crawled_pre
        _stream_emit('nowcast', 'Running quantitative nowcaster baseline model', tag='QUANT')
        quant_nowcast = _safe_nowcast_event(blind_event(event), context['leadingIndicators'], now)
        if quant_nowcast and quant_nowcast.get('available'):
            context['quantNowcast'] = quant_nowcast
            n_samples = 1
            _stream_emit(
                'nowcast',
                f"Quant baseline: {quant_nowcast.get('pointEstimate')}{quant_nowcast.get('unit', '')}",
                level='ok',
                tag='QUANT',
                detail=f"range {quant_nowcast.get('rangeLow')}–{quant_nowcast.get('rangeHigh')} · max shock adj ±{quant_nowcast.get('maxQualitativeAdjustment')}",
            )
        else:
            n_samples = RESEARCH_ENSEMBLE_N
            _stream_emit('nowcast', f'No formulaic nowcaster for this event — using {n_samples}-run AI ensemble', tag='ENSEMBLE')

        crawled_n = len((context.get('crawledSources') or {}).get('docs') or [])
        _stream_emit(
            'prompt',
            'Composing blind forecast prompt (consensus hidden)',
            tag='PROMPT',
            detail=f'{crawled_n} crawled source(s) · {len(used_series)} FRED series · runs={n_samples}',
        )
        raw_result = _call_research_compat(event, context, settings, now, ensemble_n=n_samples)
        _emit_report_highlights(raw_result, is_past=False)
        _stream_emit('verify', 'Running factual claim verifier & citation audit', tag='CHECK')
        result = check_report(raw_result, event, context)
        chk = result.get('check') or {}
        _stream_emit(
            'verify',
            f"Verified {chk.get('checked', 0)}/{chk.get('total', 0)} paragraphs · {len(result.get('sources') or [])} cited source(s)",
            level='ok',
            tag='OK',
            detail=f"Estimate: {result.get('predictedValue') or '—'} · Gold: {result.get('goldDirection') or 'Neutral'}",
        )
        result['leadingInputs'] = context['leadingIndicators'].get('used', [])
        kind_label = 'Intelligent Engine crawl-researched estimate' if result.get('crawlUsed') else 'Intelligent Engine web-researched estimate'
        result.update(eventId=event_id, event=event, eventSignature=event_signature(event),
                      generatedAt=stamp(), researchStartedAt=now.isoformat(), calendarFetchedAt=schedule['fetchedAt'],
                      dataFingerprint=context.get('fingerprint'), kind=kind_label,
                      isPostRelease=False)
        _stream_emit('save', 'Freezing forecast to accuracy ledger & saving local cache', level='ok', tag='SAVE')
        freeze(event, result, result['generatedAt'])
        atomic_json(path, result)
        try:
            from database import save_event_research
            save_event_research(result)
        except Exception:
            pass
        frozen = frozen_lookup(event_id)
        return {**result, **frozen} if frozen else result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['calendar', 'research', 'saved', 'accuracy', 'record-actual'])
    parser.add_argument('--event')
    parser.add_argument('--data', default=str(ROOT / 'web' / 'current.json'))
    parser.add_argument('--force', action='store_true')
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
            result = {'research': research(args.event, args.data, force=args.force)}
        print(json.dumps(result))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print(json.dumps({'error': 'The calendar service could not complete the request. Please try again.'}))


if __name__ == '__main__':
    main()
