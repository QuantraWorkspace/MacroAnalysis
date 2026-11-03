"""Read released USD values from the public Forex Factory calendar page.

The weekly JSON export is a schedule and omits actuals. The same site's
calendar page includes its displayed events in a JSON array inside a script.
Only that JSON is decoded here; scripts and other page content are never run.
"""
from config import FF_SOURCE_URL, UA_FF_FEED
from datetime import date, datetime, timedelta, timezone
import json
import math
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request
from http_util import open_url
from zoneinfo import ZoneInfo


ET = ZoneInfo('America/New_York')
MAX_RESPONSE_BYTES = 2_000_000
FETCH_TIMEOUT = 15
_MONTHS = ('jan', 'feb', 'mar', 'apr', 'may', 'jun',
           'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
_SCRIPT = re.compile(r'<script\b[^>]*>(.*?)</script\s*>', re.I | re.S)
_DAYS = re.compile(
    r'window\.calendarComponentStates\[\s*\d+\s*\]\s*=\s*\{\s*'
    r'(?:days|[\"\']days[\"\'])\s*:\s*')
_NUMBER = re.compile(
    r'(?:[<>≤≥]\s*)?[$€£¥]?[+-]?\d+(?:,\d{3})*(?:\.\d+)?'
    r'(?:\s*(?:%|[KMBT]))?(?:\|[+-]?\d+(?:\.\d+)?)?', re.I)
_UNKNOWN_TIME = re.compile(r'(?:tentative|all day|day\s+\d+|tba|tbd)', re.I)


def _week_start(coverage_start):
    try:
        return date.fromisoformat(coverage_start)
    except (TypeError, ValueError):
        raise ValueError('Invalid calendar coverage date.') from None


def source_url(coverage_start):
    """Use a fixed week so a refresh cannot silently fetch another schedule."""
    start = _week_start(coverage_start)
    anchor = f'{_MONTHS[start.month - 1]}{start.day}.{start.year}'
    return f'{FF_SOURCE_URL}?week={anchor}'


def _value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        value = str(value)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if len(value) <= 100 and _NUMBER.fullmatch(value) else None


def _days(html):
    if not isinstance(html, str):
        raise ValueError('The actual-value provider returned an unexpected page.')
    for script in _SCRIPT.finditer(html):
        marker = _DAYS.search(script.group(1))
        if not marker:
            continue
        try:
            days, _ = json.JSONDecoder().raw_decode(script.group(1)[marker.end():])
        except (ValueError, RecursionError):
            raise ValueError('The actual-value provider calendar format has changed.') from None
        if (not isinstance(days, list) or not days
                or any(not isinstance(day, dict) or not isinstance(day.get('events'), list)
                       for day in days)):
            raise ValueError('The actual-value provider calendar format has changed.')
        return days
    raise ValueError('The actual-value provider did not supply calendar events.')


def parse_actuals(html, coverage_start, now=None, currencies=('USD',)):
    """Return confirmed numeric USD actuals for the requested ET calendar week.

    The provider's date and clock labels depend on the page's local timezone.
    Its UNIX dateline is used instead, and future, leaked, or tentative values
    are excluded. A valid page with releases still pending returns an empty list.
    """
    start = _week_start(coverage_start)
    end = start + timedelta(days=7)
    now = now if now is not None else datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Actual-value refresh requires a timezone-aware time.')
    page_url = source_url(coverage_start)
    events, conflicts = {}, set()
    requested_week_seen = False
    for day in _days(html):
        for row in day['events']:
            if not isinstance(row, dict):
                continue
            timestamp = row.get('dateline')
            if isinstance(timestamp, bool) or not isinstance(timestamp, (int, str)):
                continue
            if isinstance(timestamp, str) and not timestamp.isdecimal():
                continue
            try:
                when = datetime.fromtimestamp(int(timestamp), timezone.utc)
            except (ValueError, OverflowError, OSError):
                continue
            if not start <= when.astimezone(ET).date() < end:
                continue
            requested_week_seen = True
            currency = row.get('currency')
            if ((currencies is not None and currency not in currencies) or not isinstance(currency, str) or when > now
                    or row.get('leaked') not in (False, None)
                    or row.get('timeMasked') is True
                    or _UNKNOWN_TIME.fullmatch(str(row.get('timeLabel') or '').strip())):
                continue
            title = row.get('name')
            actual = _value(row.get('actual'))
            provider_id = row.get('id')
            if (not isinstance(title, str) or not title.strip() or len(title.strip()) > 200
                    or actual is None or isinstance(provider_id, bool)
                    or not isinstance(provider_id, (int, str))
                    or len(str(provider_id)) > 20
                    or not str(provider_id).isdecimal() or int(provider_id) <= 0):
                continue
            provider_id = str(int(provider_id))
            event = dict(title=title.strip(), currency=currency[:3], date=when.isoformat(),
                         actual=actual, sourceUrl=f'{page_url}#detail={provider_id}',
                         providerEventId=str(provider_id))
            for field, key in (('consensus', 'forecast'), ('previous', 'previous')):
                v = _value(row.get(key))
                if v is not None:
                    event[field] = v
            if str(row.get('impactName') or '').lower() in ('high', 'medium', 'low'):
                event['impact'] = str(row['impactName']).capitalize()
            revision = _value(row.get('revision'))
            if revision is not None:
                event['revision'] = revision
            key = (event['currency'], event['title'], event['date'])
            if key in events and events[key]['actual'] != actual:
                conflicts.add(key)
            events[key] = event
    if not requested_week_seen:
        raise ValueError('The actual-value provider did not return the requested calendar week.')
    return sorted((event for key, event in events.items() if key not in conflicts),
                  key=lambda event: (event['date'], event['title']))


def released_actuals(coverage_start, now=None, currencies=('USD',)):
    """Fetch once, without credentials or retries; raise ValueError on failure."""
    url = source_url(coverage_start)
    request = Request(url, headers={'User-Agent': UA_FF_FEED, 'Accept': 'text/html'})
    try:
        with open_url(request, timeout=FETCH_TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except (HTTPError, URLError, OSError, TimeoutError):
        raise ValueError('The actual-value provider is unavailable. Please try again later.') from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError('The actual-value provider response is too large.')
    return parse_actuals(raw.decode('utf-8', errors='replace'), coverage_start, now, currencies)
