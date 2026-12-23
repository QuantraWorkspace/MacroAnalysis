"""Fill missing calendar actuals from FRED when ForexFactory HTML is blocked.

Cloud Run often cannot scrape forexfactory.com (challenge / rate limits). FRED is
reachable with FRED_API_KEY and publishes the same prints for many USD releases.
"""
from datetime import datetime, timezone
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from env_util import env_value
from http_util import open_url
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
UA = 'MacroObservatory/1.0'
FRED_OBS = 'https://api.stlouisfed.org/fred/series/observations'

# Exact ForexFactory titles → FRED series.
# kind:
#   level        → latest level (Empire, UNRATE, …)
#   mom_pct      → MoM % from index levels (CPI/PPI/Retail…)
#   mom_diff     → MoM difference already in thousands (PAYEMS)
#   mom_diff_k   → MoM difference from headcount → /1000 + K (ADP)
#   level_k      → level / 1000 with K suffix (claims)
#   yoy_pct      → YoY % from index levels
RULES = (
    dict(title='Empire State Manufacturing Index', series='GACDISA066MSFRBNY', kind='level', decimals=1),
    dict(title='Philadelphia Fed Manufacturing Index', series='GACDFSA066MSFRBPHI', kind='level', decimals=1),
    dict(title='PPI m/m', series='PPIFIS', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Core PPI m/m', series='PPIFES', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='CPI m/m', series='CPIAUCSL', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Core CPI m/m', series='CPILFESL', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='CPI y/y', series='CPIAUCSL', kind='yoy_pct', decimals=1, suffix='%'),
    dict(title='Core CPI y/y', series='CPILFESL', kind='yoy_pct', decimals=1, suffix='%'),
    dict(title='PCE Price Index m/m', series='PCEPI', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Core PCE Price Index m/m', series='PCEPILFE', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='PCE Price Index y/y', series='PCEPI', kind='yoy_pct', decimals=1, suffix='%'),
    dict(title='Core PCE Price Index y/y', series='PCEPILFE', kind='yoy_pct', decimals=1, suffix='%'),
    dict(title='Unemployment Rate', series='UNRATE', kind='level', decimals=1, suffix='%'),
    dict(title='Non-Farm Employment Change', series='PAYEMS', kind='mom_diff', decimals=0, suffix='K'),
    dict(title='ADP Non-Farm Employment Change', series='ADPMNUSNERSA', kind='mom_diff_k', decimals=0),
    dict(title='Average Hourly Earnings m/m', series='CES0500000003', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Retail Sales m/m', series='RSAFS', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Core Retail Sales m/m', series='RSFSXMV', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Industrial Production m/m', series='INDPRO', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Capacity Utilization', series='TCU', kind='level', decimals=1, suffix='%'),
    dict(title='Durable Goods Orders m/m', series='DGORDER', kind='mom_pct', decimals=1, suffix='%'),
    dict(title='Unemployment Claims', series='ICSA', kind='level_k', decimals=0),
    dict(title='Initial Jobless Claims', series='ICSA', kind='level_k', decimals=0),
    dict(title='Continuing Claims', series='CCSA', kind='level_k', decimals=0),
    dict(title='Housing Starts', series='HOUST', kind='level_k', decimals=3),
    dict(title='Building Permits', series='PERMIT', kind='level_k', decimals=3),
    dict(title='New Home Sales', series='HSN1F', kind='level_k', decimals=3),
    dict(title='JOLTS Job Openings', series='JTSJOL', kind='level_k', decimals=3),
    dict(title='Advance GDP q/q', series='A191RL1Q225SBEA', kind='level', decimals=1, suffix='%'),
    dict(title='Preliminary GDP q/q', series='A191RL1Q225SBEA', kind='level', decimals=1, suffix='%'),
    dict(title='Final GDP q/q', series='A191RL1Q225SBEA', kind='level', decimals=1, suffix='%'),
    dict(title='Federal Funds Rate', series='FEDFUNDS', kind='level', decimals=2, suffix='%'),
    dict(title='Michigan Consumer Sentiment', series='UMCSENT', kind='level', decimals=1),
)


def _format_value(value, rule):
    kind = rule['kind']
    decimals = int(rule.get('decimals', 1))
    suffix = rule.get('suffix') or ''
    if kind == 'level_k':
        scaled = float(value) / 1000.0
        if decimals <= 0:
            return f'{int(round(scaled))}K'
        return f'{scaled:.{decimals}f}K'
    if kind == 'mom_diff':
        n = int(round(float(value)))
        return f'{n}{suffix}'
    return f'{float(value):.{decimals}f}{suffix}'


def _as_of_observations(series_id, as_of):
    """ALFRED vintage on the release date. Returns (rows newest-first, True) or ([], False)."""
    key = (env_value('FRED_API_KEY') or '').strip()
    if not key or not as_of:
        return [], False
    try:
        from alfred import fetch_as_of
        from feed_cache import cached_or_fetch
        day = as_of.isoformat() if hasattr(as_of, 'isoformat') else str(as_of)
        rows = cached_or_fetch(
            f'alfred-asof-{series_id}-{day}',
            lambda: fetch_as_of(series_id, day),
            12,
        )
    except Exception:
        return [], False
    if not isinstance(rows, list) or not rows:
        return [], False
    parsed = []
    for item in rows:
        try:
            parsed.append((datetime.strptime(item['date'], '%Y-%m-%d').date(), float(item['value'])))
        except (KeyError, TypeError, ValueError):
            continue
    parsed.sort(reverse=True)
    return parsed, bool(parsed)


def _observations(series_id, limit=14, as_of=None):
    if as_of:
        rows, ok = _as_of_observations(series_id, as_of)
        if ok:
            return rows[: max(limit, 14)], 'ALFRED first release'
    key = (env_value('FRED_API_KEY') or '').strip()
    if not key:
        return [], None
    query = urlencode({
        'series_id': series_id,
        'api_key': key,
        'file_type': 'json',
        'sort_order': 'desc',
        'limit': str(limit),
    })
    req = Request(f'{FRED_OBS}?{query}', headers={'User-Agent': UA, 'Accept': 'application/json'})
    try:
        with open_url(req, timeout=20) as response:
            payload = json.loads(response.read(200_000).decode('utf-8'))
    except (OSError, ValueError, HTTPError, URLError, TimeoutError):
        return [], None
    rows = []
    for item in payload.get('observations') or []:
        try:
            day = datetime.strptime(item['date'], '%Y-%m-%d').date()
            value = float(item['value'])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append((day, value))
    return rows, 'FRED revised'


def _value_for_event(rule, event_et_date):
    fetched = _observations(rule['series'], as_of=event_et_date)
    rows, source = fetched if isinstance(fetched, tuple) else (fetched, 'FRED revised')
    if not rows:
        return None
    rows = [(day, value) for day, value in rows if day <= event_et_date]
    if not rows:
        return None
    latest_day, latest = rows[0]
    if (event_et_date - latest_day).days > 70:
        return None
    kind = rule['kind']
    if kind in ('level', 'level_k'):
        return _format_value(latest, rule), latest_day, source
    if kind == 'mom_diff':
        if len(rows) < 2:
            return None
        return _format_value(latest - rows[1][1], rule), latest_day, source
    if kind == 'mom_diff_k':
        if len(rows) < 2:
            return None
        # ADP headcount levels → MoM change in thousands with K suffix.
        return _format_value(latest - rows[1][1], {**rule, 'kind': 'level_k'}), latest_day, source
    if kind == 'mom_pct':
        if len(rows) < 2:
            return None
        prev = rows[1][1]
        if prev == 0:
            return None
        mom = round((latest / prev - 1.0) * 100.0, int(rule.get('decimals', 1)))
        return _format_value(mom, rule), latest_day, source
    if kind == 'yoy_pct':
        year_ago = None
        for day, value in rows[1:]:
            if abs((latest_day - day).days - 365) <= 40 or (
                latest_day.month == day.month and latest_day.year == day.year + 1
            ):
                year_ago = value
                break
        if year_ago in (None, 0):
            return None
        yoy = round((latest / year_ago - 1.0) * 100.0, int(rule.get('decimals', 1)))
        return _format_value(yoy, rule), latest_day, source
    return None


def fill_missing_actuals(events, now=None):
    """Attach FRED actuals onto past events that still lack a provider actual.

    Returns the list of new actual rows (cache-compatible shape) for merging into actuals.json.
    """
    now = now if now is not None else datetime.now(timezone.utc)
    by_title = {rule['title']: rule for rule in RULES}
    filled = []
    for event in events:
        if event.get('actual') or not event.get('timeKnown'):
            continue
        try:
            when = datetime.fromisoformat(event['date'])
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None or when > now:
            continue
        rule = by_title.get(event.get('title') or '')
        if not rule:
            continue
        event_et = when.astimezone(ET).date()
        resolved = _value_for_event(rule, event_et)
        if not resolved:
            continue
        actual, obs_day, source_kind = resolved if len(resolved) == 3 else (*resolved, 'FRED revised')
        source_url = f"https://fred.stlouisfed.org/series/{rule['series']}"
        provider_id = f"fred:{rule['series']}:{obs_day.isoformat()}"
        event.update(
            actual=actual,
            actualSource=source_kind or 'FRED revised',
            actualSourceUrl=source_url,
            actualFetchedAt=now.isoformat(),
            providerEventId=provider_id,
        )
        filled.append(dict(
            title=event['title'],
            currency=event.get('currency') or 'USD',
            date=event['date'],
            actual=actual,
            sourceUrl=source_url,
            providerEventId=provider_id,
            fetchedAt=now.isoformat(),
        ))
    return filled
