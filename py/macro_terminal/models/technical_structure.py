"""Deterministic, closed-candle structure. Pivots require two later bars."""
from datetime import datetime, timedelta

SECONDS = {'5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400}
HIGHER = {'5m': ('1h', '4h'), '15m': ('1h', '4h'), '1h': ('4h', '1d'), '4h': ('1d',), '1d': ()}


def calculate(candles, timeframe):
    ranges = [max(c['high'] - c['low'], abs(c['high'] - candles[i-1]['close']), abs(c['low'] - candles[i-1]['close'])) if i else c['high'] - c['low'] for i, c in enumerate(candles)]
    atr = sum(ranges[-14:]) / len(ranges[-14:])
    swings = []
    candidates = []
    latest = candles[-1]['close']
    gaps = sum(datetime.fromisoformat(b['time']) - datetime.fromisoformat(a['time']) != timedelta(seconds=SECONDS[timeframe]) for a, b in zip(candles, candles[1:]))
    def add(kind, direction, low, high, index, evidence, confirmed):
        subsequent = candles[confirmed+1:]
        if direction == 'bullish' and any(c['close'] < low for c in subsequent): return
        if direction == 'bearish' and any(c['close'] > high for c in subsequent): return
        invalidation = low if direction == 'bullish' else high
        candidates.append(dict(id=f'{timeframe}:{kind}:{index}', type=kind, direction=direction,
            low=low, high=high, invalidation=invalidation,
            invalidationRule=f'Closed {timeframe} candle {"below" if direction == "bullish" else "above"} {invalidation}',
            createdAt=candles[index]['time'], confirmedAt=candles[confirmed]['time'],
            sourceCandles=[candles[j]['time'] for j in evidence],
            touches=sum(c['low'] <= high and c['high'] >= low for c in subsequent)))
    for i in range(2, len(candles)-2):
        window = candles[i-2:i+3]
        # Never confirm pivots across missing observations or session gaps.
        if any(datetime.fromisoformat(b['time']) - datetime.fromisoformat(a['time']) != timedelta(seconds=SECONDS[timeframe]) for a,b in zip(window,window[1:])): continue
        c = candles[i]
        if all(c['low'] < other['low'] for j,other in enumerate(window) if j != 2):
            swings.append(dict(type='low', price=c['low'], time=c['time'], confirmedAt=candles[i+2]['time']))
            add('support', 'bullish', c['low'], min(c['open'],c['close']), i, range(i-2,i+3), i+2)
        if all(c['high'] > other['high'] for j,other in enumerate(window) if j != 2):
            swings.append(dict(type='high', price=c['high'], time=c['time'], confirmedAt=candles[i+2]['time']))
            add('resistance', 'bearish', max(c['open'],c['close']), c['high'], i, range(i-2,i+3), i+2)
    for i in range(2,len(candles)):
        a,b,c = candles[i-2:i+1]
        if any(datetime.fromisoformat(y['time']) - datetime.fromisoformat(x['time']) != timedelta(seconds=SECONDS[timeframe]) for x,y in ((a,b),(b,c))): continue
        if c['low'] > a['high'] and b['close'] > b['open']:
            add('fair_value_gap','bullish',a['high'],c['low'],i,range(i-2,i+1),i)
        elif c['high'] < a['low'] and b['close'] < b['open']:
            add('fair_value_gap','bearish',c['high'],a['low'],i,range(i-2,i+1),i)
    highs = [s for s in swings if s['type']=='high']
    lows = [s for s in swings if s['type']=='low']
    bias = 'neutral'
    if len(highs)>=2 and len(lows)>=2:
        if highs[-1]['price']>highs[-2]['price'] and lows[-1]['price']>lows[-2]['price']: bias='bullish'
        elif highs[-1]['price']<highs[-2]['price'] and lows[-1]['price']<lows[-2]['price']: bias='bearish'
    candidates.sort(key=lambda z: (abs((z['low']+z['high'])/2-latest), -z['touches']))
    return dict(timeframe=timeframe, asOf=candles[-1]['time'], atr14=atr, bias=bias,
                swings=swings[-20:], candidates=candidates[:24], gapCount=gaps,
                rules='Strict 2-left/2-right pivots; three-bar price gaps; zones invalidated by a later close beyond their boundary. ATR is mean of latest 14 true ranges.')
