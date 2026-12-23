"""Post-release reaction tape: gold, the dollar, and the US 10-year yield after a calendar print.

Gold uses indicative XAUS candles (1-minute for the last day, 5-minute for five days).
The dollar is ICE DXY and the yield is ^TNX, both from Yahoo's keyless chart.
Moves are descriptive. A missing window stays empty rather than guessed.
"""
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import quote
from urllib.request import Request

from config import CALENDAR_DIR, TIMEOUT_GOLD, UA_XAUS, UA_YAHOO, XAUS_CHART_URL
from http_util import open_url
from live_data import atomic_json

WINDOWS = (
    ('1m', timedelta(minutes=1)),
    ('5m', timedelta(minutes=5)),
    ('15m', timedelta(minutes=15)),
    ('60m', timedelta(minutes=60)),
)
TAPE_TTL_S = 60
NOTE = ('Indicative post-release moves from XAUS gold candles, ICE DXY, and the US 10-year yield. '
        '1-minute windows need the last day of candles; older prints use 5-minute bars.')


def _close_at(candles, moment, candle, max_gap):
    best = None
    for row in candles or []:
        try:
            end = datetime.fromisoformat(row['time']) + candle
            close = float(row['close'])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= moment:
            best = (end, close)
    if not best or moment - best[0] > max_gap:
        return None
    return best


def window_move(candles, scheduled_at, window, candle, now=None):
    """Percent move from the last close at release to the close at release + window."""
    now = now or datetime.now(timezone.utc)
    start = datetime.fromisoformat(scheduled_at)
    if start.tzinfo is None or now < start + window:
        return None
    before = _close_at(candles, start, candle, candle * 3)
    after = _close_at(candles, start + window, candle, candle * 3)
    if not before or not after or after[0] <= before[0] or not before[1]:
        return None
    mins = int(window.total_seconds() // 60)
    return {
        'from': before[1],
        'to': after[1],
        'pct': round((after[1] / before[1] - 1) * 100, 4),
        'window': f'{mins}m',
    }


def _series_moves(gold_1m, bars_5m, scheduled_at, now):
    out = {}
    for label, window in WINDOWS:
        if window <= timedelta(minutes=1) and gold_1m:
            move = window_move(gold_1m, scheduled_at, window, timedelta(minutes=1), now)
        else:
            move = window_move(bars_5m, scheduled_at, window, timedelta(minutes=5), now)
            if move is None and window <= timedelta(minutes=1):
                move = window_move(gold_1m, scheduled_at, window, timedelta(minutes=1), now)
        out[label] = move
    return out


def build(events, gold_1m, gold_5m, usd_5m, yield_5m, now=None, usd_1m=None, yield_1m=None):
    now = now or datetime.now(timezone.utc)
    rows = {}
    for event in events or []:
        if not event.get('timeKnown') or not event.get('date') or not event.get('id'):
            continue
        try:
            when = datetime.fromisoformat(event['date'])
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None or when > now:
            continue
        rows[event['id']] = {
            'title': event.get('title'),
            'currency': event.get('currency'),
            'gold': _series_moves(gold_1m, gold_5m, event['date'], now),
            'usd': _series_moves(usd_1m or [], usd_5m, event['date'], now),
            'yield': _series_moves(yield_1m or [], yield_5m, event['date'], now),
        }
    return dict(events=rows, generatedAt=now.isoformat(timespec='seconds'), note=NOTE)


def _xaus(interval, span):
    url = f'{XAUS_CHART_URL}symbol=xau&interval={interval}&range={span}'
    with open_url(Request(url, headers={'Accept': 'application/json', 'User-Agent': UA_XAUS}), timeout=TIMEOUT_GOLD) as response:
        raw = json.load(response)
    candles = []
    for row in raw.get('points') or []:
        if row.get('t') is None or row.get('c') is None:
            continue
        candles.append(dict(time=datetime.fromtimestamp(row['t'], timezone.utc).isoformat(), close=float(row['c'])))
    candles.sort(key=lambda row: row['time'])
    if len(candles) < 3:
        raise ValueError('Gold candles unavailable.')
    return candles


def _yahoo(symbol, interval, span):
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?range={span}&interval={interval}'
    with open_url(Request(url, headers={'User-Agent': UA_YAHOO, 'Accept': 'application/json'}), timeout=15) as response:
        raw = json.load(response)
    result = ((raw.get('chart') or {}).get('result') or [None])[0] or {}
    stamps = result.get('timestamp') or []
    closes = (((result.get('indicators') or {}).get('quote') or [{}])[0] or {}).get('close') or []
    candles = []
    for stamp, close in zip(stamps, closes):
        if stamp is None or close is None:
            continue
        candles.append(dict(time=datetime.fromtimestamp(stamp, timezone.utc).isoformat(), close=float(close)))
    if len(candles) < 3:
        raise ValueError(f'{symbol} candles unavailable.')
    return candles


def _load_series():
    series = {'gold_1m': [], 'gold_5m': [], 'usd_1m': [], 'usd_5m': [], 'yield_1m': [], 'yield_5m': []}
    errors = []
    for key, loader in (
        ('gold_1m', lambda: _xaus('1m', '1d')),
        ('gold_5m', lambda: _xaus('5m', '5d')),
        ('usd_1m', lambda: _yahoo('DX-Y.NYB', '1m', '1d')),
        ('usd_5m', lambda: _yahoo('DX-Y.NYB', '5m', '5d')),
        ('yield_1m', lambda: _yahoo('^TNX', '1m', '1d')),
        ('yield_5m', lambda: _yahoo('^TNX', '5m', '5d')),
    ):
        try:
            series[key] = loader()
        except Exception as error:
            errors.append(f'{key}: {error}')
    return series, errors


def tape(now=None):
    now = now or datetime.now(timezone.utc)
    cache_path = CALENDAR_DIR / 'release-tape.json'
    cached = None
    try:
        cached = json.loads(cache_path.read_text())
        age = (now - datetime.fromisoformat(cached['generatedAt'])).total_seconds()
        if 0 <= age < TAPE_TTL_S and isinstance(cached.get('events'), dict):
            return cached
    except (OSError, ValueError, KeyError, TypeError):
        cached = None
    calendar_path = CALENDAR_DIR / 'calendar.json'
    try:
        schedule = json.loads(calendar_path.read_text())
    except (OSError, ValueError):
        schedule = {}
    series, errors = _load_series()
    payload = build(schedule.get('events') or [], series['gold_1m'], series['gold_5m'],
                    series['usd_5m'], series['yield_5m'], now,
                    usd_1m=series['usd_1m'], yield_1m=series['yield_1m'])
    if errors:
        payload['warning'] = 'Some reaction prices were unavailable.'
    try:
        CALENDAR_DIR.mkdir(parents=True, exist_ok=True)
        atomic_json(cache_path, payload)
    except OSError:
        pass
    return payload
