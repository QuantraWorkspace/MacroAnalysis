"""Keyless XAUS gold chart feed. Source: Yahoo Finance proxy, indicative prices."""
import json
import sys
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from technical_analysis import validate_input

INTERVALS = {'5m': ('5m', 300, '5d'), '15m': ('15m', 900, '1mo'), '1h': ('1h', 3600, '1mo'), '4h': ('1h', 14400, '3mo'), '1d': ('1d', 86400, '2y')}


from config import TIMEOUT_GOLD, XAUS_CHART_URL, UA_XAUS

def fetch_gold(timeframe):
    if timeframe not in INTERVALS:
        raise ValueError('Unsupported gold timeframe.')
    interval, seconds, span = INTERVALS[timeframe]
    params = urlencode(dict(symbol='xau', interval=interval, range=span))
    try:
        with urlopen(Request(XAUS_CHART_URL + params, headers={'Accept': 'application/json', 'User-Agent': UA_XAUS}), timeout=TIMEOUT_GOLD) as response:
            raw = json.load(response)
    except Exception:
        raise ValueError('Free gold feed unavailable or timed out. Reconnect to retry.') from None
    if not isinstance(raw, dict) or not isinstance(raw.get('points'), list):
        raise ValueError('Free gold provider returned no candle history.')
    state = raw.get('data_state') or {}
    if state.get('status') == 'unavailable':
        raise ValueError('Free gold provider has no available data.')
    now = datetime.now(timezone.utc)
    try:
        candles = []
        for row in raw['points']:
            # Incomplete upstream rows are omitted, never filled with guessed prices.
            if any(row.get(k) is None for k in ('t', 'o', 'h', 'l', 'c')):
                continue
            date = datetime.fromtimestamp(row['t'], timezone.utc)
            if date > now + timedelta(seconds=60):
                raise ValueError('Future candle timestamp.')
            candles.append(dict(time=date.isoformat(), **{name: row[key] for name, key in zip(('open','high','low','close'), ('o','h','l','c'))}))
        candles.sort(key=lambda c: c['time'])
        if timeframe == '4h':
            buckets = {}
            for candle in candles:
                timestamp = int(datetime.fromisoformat(candle['time']).timestamp())
                start = timestamp // seconds * seconds
                buckets.setdefault(start, []).append(candle)
            candles = []
            for start, group in sorted(buckets.items()):
                # Require four actual hourly observations for a closed 4h candle.
                if len(group) != 4 or [int(datetime.fromisoformat(c['time']).timestamp()) for c in group] != [start+i*3600 for i in range(4)]:
                    continue
                candles.append(dict(time=datetime.fromtimestamp(start, timezone.utc).isoformat(), open=group[0]['open'], close=group[-1]['close'], high=max(float(c['high']) for c in group), low=min(float(c['low']) for c in group)))
        candles = validate_input({'timeframe': timeframe, 'candles': candles[-500:]})['candles']
    except (ValueError, KeyError, TypeError, OverflowError):
        raise ValueError('Free gold provider returned invalid or insufficient candle data.') from None
    closed = [c for c in candles if datetime.fromisoformat(c['time']) + timedelta(seconds=seconds) <= now]
    if len(closed) < 30:
        raise ValueError('Not enough closed candles for analysis. Try a different timeframe.')
    latest = datetime.fromisoformat(candles[-1]['time'])
    # Missing freshness metadata is treated conservatively.
    stale = state.get('status') != 'fresh' or (now-latest).total_seconds() > seconds*2+120
    try:
        source_time = datetime.fromisoformat(state['as_of'].replace('Z', '+00:00'))
        if source_time.tzinfo is None or source_time > now + timedelta(seconds=60) or (now-source_time).total_seconds() > seconds*2+120:
            stale = True
    except (KeyError, TypeError, ValueError):
        stale = True
    market = dict(symbol='XAU/USD', timeframe=timeframe, candles=candles, closedCandles=closed,
                provider='XAUS · Yahoo Finance chart proxy (keyless)', sourceUrl='https://xaus.com/api/',
                fetchedAt=now.isoformat(), asOf=latest.isoformat(), stale=stale,
                note='Indicative gold chart prices; may differ from broker XAU/USD quotes. 4h candles aggregate complete hourly bars in UTC.')
    from app_accuracy import observe_market
    observe_market(market)
    return market


if __name__ == '__main__':
    try:
        payload = json.loads(sys.stdin.read(2000))
        timeframe = payload.get('timeframe')
        if timeframe not in INTERVALS:
            raise ValueError('Unsupported gold timeframe.')
        from feed_cache import with_cache
        market, offline = with_cache(f'gold-{timeframe}', lambda: fetch_gold(timeframe))
        if offline:
            # Last good candles, clearly marked: the UI shows an offline banner and never analyses them as live.
            market = {**market, **offline, 'stale': True}
        print(json.dumps({'market': market}, allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Invalid market data request.'}))
