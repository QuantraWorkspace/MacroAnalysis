"""COMEX gold futures for the XAU/USD desk: CME delayed quotes and daily settlements."""
from datetime import date, timedelta
import json
import sys

from config import CACHE_DIR, CME_GOLD_TTL_H
from http_util import http_get

PRODUCT_ID = 437
QUOTES_URL = f'https://www.cmegroup.com/CmeWS/mvc/quotes/v2/{PRODUCT_ID}'
SETTLEMENTS_URL = 'https://www.cmegroup.com/CmeWS/mvc/Settlements/Futures/Settlements/437/FUT?tradeDate={}'
SNAPSHOT = CACHE_DIR / 'cme-gold-snapshot.json'
MONTHS = {name: i for i, name in enumerate('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(), 1)}
NOTE = 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.'


def parse_number(value):
    if value is None:
        return None
    text = str(value).strip().replace(',', '')
    if text in ('', '-', 'UNCH'):
        return None
    if text[-1:] in 'ABab':
        text = text[:-1]
    try:
        return float(text)
    except ValueError:
        return None


def month_key_from_quote(label):
    parts = str(label or '').strip().upper().split()
    if len(parts) != 2 or parts[0][:3] not in MONTHS:
        return None
    return f'{int(parts[1]):04d}-{MONTHS[parts[0][:3]]:02d}'


def month_key_from_settle(label):
    parts = str(label or '').strip().upper().split()
    if len(parts) != 2 or parts[0][:3] not in MONTHS:
        return None
    year = int(parts[1])
    if year < 100:
        year += 2000
    return f'{year:04d}-{MONTHS[parts[0][:3]]:02d}'


def parse_quotes(payload):
    rows = []
    for row in (payload or {}).get('quotes') or []:
        key = month_key_from_quote(row.get('expirationMonth'))
        code = str(row.get('quoteCode') or '').strip()
        if not key or not code:
            continue
        last_trade = str(row.get('lastTradeDate') or '')[:10] or None
        rows.append(dict(
            code=code, month=str(row.get('expirationMonth') or '').strip(), monthKey=key,
            last=parse_number(row.get('last')), priorSettle=parse_number(row.get('priorSettle')),
            volume=parse_number(row.get('volume')), lastTradeDate=last_trade,
            frontMonth=bool(row.get('isFrontMonth')), updated=row.get('updated'),
        ))
    return rows


def parse_settlements(payload):
    rows = []
    for row in (payload or {}).get('settlements') or []:
        month = str(row.get('month') or '').strip()
        if month.lower() == 'total':
            continue
        key = month_key_from_settle(month)
        if not key:
            continue
        rows.append(dict(
            month=month, monthKey=key, settle=parse_number(row.get('settle')),
            volume=parse_number(row.get('volume')), openInterest=parse_number(row.get('openInterest')),
            change=parse_number(row.get('change')),
        ))
    return rows


def _by_month(rows):
    return {r['monthKey']: r for r in rows}


def nearest_month(quotes, today=None):
    today = today or date.today().isoformat()
    flagged = next((q for q in quotes if q.get('frontMonth')), None)
    if flagged:
        return flagged
    upcoming = [q for q in quotes if q.get('lastTradeDate') and q['lastTradeDate'] >= today]
    if upcoming:
        return upcoming[0]
    if quotes:
        return quotes[0]
    return None


def liquid_month(joined, settlements_available):
    if settlements_available:
        ranked = [r for r in joined if r.get('openInterest') is not None]
        if ranked:
            return max(ranked, key=lambda r: r['openInterest'])
    ranked = [r for r in joined if r.get('volume') is not None]
    return max(ranked, key=lambda r: r['volume']) if ranked else (joined[0] if joined else None)


def active_curve(joined):
    return [r for r in joined if r.get('last') is not None or r.get('volume') is not None or r.get('openInterest') is not None]


def join_months(quotes, settlements):
    qmap, smap = _by_month(quotes), _by_month(settlements)
    keys = list(dict.fromkeys([*(q['monthKey'] for q in quotes), *(s['monthKey'] for s in settlements)]))
    out = []
    for key in keys:
        q, s = qmap.get(key) or {}, smap.get(key) or {}
        out.append(dict(
            code=q.get('code'), month=q.get('month') or s.get('month'), monthKey=key,
            last=q.get('last'), priorSettle=q.get('priorSettle'),
            settle=s.get('settle'),
            volume=s.get('volume') if s.get('volume') is not None else q.get('volume'),
            openInterest=s.get('openInterest'),
            lastTradeDate=q.get('lastTradeDate'),
            frontMonth=bool(q.get('frontMonth')),
        ))
    return out


def build(quotes_payload, settlements_payload, stale=False, reason=None, today=None):
    quotes = parse_quotes(quotes_payload) if quotes_payload else []
    settlements = parse_settlements(settlements_payload) if settlements_payload else []
    quotes_ok = bool(quotes)
    settles_ok = bool(settlements)
    if not quotes_ok and not settles_ok:
        return dict(available=False, stale=stale, quotesAvailable=False, settlementsAvailable=False,
                    liquid=None, nearest=None, roll=False, curve=[], reason=reason or 'COMEX gold futures unavailable.',
                    note=NOTE)
    joined = join_months(quotes, settlements)
    nearest = nearest_month(quotes, today=today) if quotes_ok else None
    liquid = liquid_month(joined, settles_ok)
    nearest_key = (nearest or {}).get('monthKey')
    liquid_key = (liquid or {}).get('monthKey')
    roll = None if not quotes_ok else bool(nearest_key and liquid_key and nearest_key != liquid_key)
    return dict(
        available=True, stale=stale, quotesAvailable=quotes_ok, settlementsAvailable=settles_ok,
        quoteDelay=(quotes_payload or {}).get('quoteDelay') or '10 minutes',
        quoteTradeDate=(quotes_payload or {}).get('tradeDate'),
        settlementTradeDate=(settlements_payload or {}).get('tradeDate'),
        liquid=liquid, nearest=nearest, roll=roll,
        curve=active_curve(joined), reason=reason, note=NOTE,
    )


def _read_snapshot():
    try:
        return json.loads(SNAPSHOT.read_text())
    except (OSError, ValueError):
        return None


def _write_snapshot(payload):
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload))
    tmp.replace(SNAPSHOT)


def fetch_settlements(today=None, get=None):
    getter = get or (lambda url: http_get(url, timeout=20, headers={'Accept': 'application/json'}))
    today = today or date.today()
    last_error = 'CME gold settlements unavailable.'
    for offset in range(0, 10):
        day = today - timedelta(days=offset)
        url = SETTLEMENTS_URL.format(day.strftime('%m/%d/%Y'))
        try:
            payload = json.loads(getter(url))
        except Exception as error:  # noqa: BLE001
            last_error = f'CME gold settlements unavailable ({type(error).__name__}).'
            continue
        if parse_settlements(payload):
            return payload
    raise ValueError(last_error)


def fetch_quotes(get=None):
    getter = get or (lambda url: http_get(url, timeout=20, headers={'Accept': 'application/json'}))
    payload = json.loads(getter(QUOTES_URL))
    if not parse_quotes(payload):
        raise ValueError('CME gold quotes unavailable.')
    return payload


def fetch_all(today=None, get=None):
    quotes = settlements = None
    errors = []
    try:
        quotes = fetch_quotes(get=get)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) if isinstance(error, ValueError) else 'CME gold quotes unavailable.')
    try:
        settlements = fetch_settlements(today=today, get=get)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) if isinstance(error, ValueError) else 'CME gold settlements unavailable.')
    built = build(quotes, settlements, reason='; '.join(errors) or None, today=today.isoformat() if today else None)
    if built['available']:
        _write_snapshot(built)
        return built
    cached = _read_snapshot()
    if cached and cached.get('available'):
        cached['stale'] = True
        cached['reason'] = built.get('reason') or 'CME gold futures unavailable.'
        return cached
    raise ValueError('COMEX gold futures unavailable.')


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('cme-gold', fetch_all, CME_GOLD_TTL_H, '--refresh' in sys.argv), allow_nan=False))
