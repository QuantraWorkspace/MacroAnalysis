"""Rule-based monthly XAU/USD bias from US real yields, dollar, rates, and liquidity."""
from datetime import date
import math

DRIVERS = ('tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2')


def clamp(value, low=-10.0, high=10.0):
    return max(low, min(high, value))


def finite(value):
    return type(value) in (int, float) and not isinstance(value, bool) and math.isfinite(value)


def calendar_month(today=None):
    today = today or date.today()
    return f'{today.year:04d}-{today.month:02d}'


def latest_pair(series, cutoff=None):
    points = series.get('points') or []
    if cutoff:
        points = [p for p in points if p[0][:7] <= cutoff]
    if not points:
        return None, None
    curr = points[-1][1]
    prev = points[-2][1] if len(points) > 1 else None
    return (curr if finite(curr) else None), (prev if finite(prev) else None)


def classify(net):
    if net is None:
        return dict(bias='unavailable', label='UNAVAILABLE',
                    desc='Need real yields, USD, rates, inflation, or liquidity readings.')
    if net >= 1.5:
        return dict(bias='bullish', label='BULLISH',
                    desc='Falling real yields / softer dollar and supportive liquidity favor gold vs USD this month.')
    if net <= -1.5:
        return dict(bias='bearish', label='BEARISH',
                    desc='Rising real yields / firmer dollar or tighter conditions weigh on gold vs USD this month.')
    return dict(bias='choppy', label='CHOPPY',
                desc='Gold drivers are mixed; expect range-bound / two-way conditions rather than a clean trend.')


def score_drivers(readings, changes=None):
    """Blend level and month-over-month change scores. Positive = bullish gold."""
    changes = changes or {}
    has_tips = finite(readings.get('tips'))
    has_usd = finite(readings.get('usd'))
    specs = [
        dict(id='tips', name='10Y TIPS real yield', weight=0.32,
             level=lambda v: clamp((1.0 - v) * 3.0),
             change=lambda d: clamp(-d * 8.0)),  # falling real yield supports gold
        dict(id='usd', name='Broad USD index', weight=0.28,
             level=lambda v: clamp((120.0 - v) / 4.0),
             change=lambda d: clamp(-d * 1.8)),  # weaker USD supports gold
        dict(id='fedfunds', name='Fed Funds', weight=0.12,
             level=lambda v: clamp((2.25 - v) * 2.2),
             change=lambda d: clamp(-d * 6.0)),
        dict(id='m2', name='M2 growth', weight=0.12,
             level=lambda v: clamp((v - 4.5) * 1.6),
             change=lambda d: clamp(d * 2.0)),
        dict(id='treasury', name='10-year Treasury', weight=0.08 if has_tips else 0.16,
             level=lambda v: clamp((2.5 - v) * 2.4),
             change=lambda d: clamp(-d * 5.0)),
        dict(id='cpi', name='CPI', weight=0.04 if (has_tips or has_usd) else 0.12,
             level=lambda v: clamp((v - 2.0) * 1.5),
             change=lambda d: clamp(d * 3.0)),
        dict(id='core_cpi', name='Core CPI', weight=0.04 if (has_tips or has_usd) else 0.12,
             level=lambda v: clamp((v - 2.0) * 1.5),
             change=lambda d: clamp(d * 3.0)),
    ]
    items = []
    for spec in specs:
        value = readings.get(spec['id'])
        if not finite(value):
            continue
        level = spec['level'](value)
        delta = changes.get(spec['id'])
        if finite(delta):
            score = 0.45 * level + 0.55 * spec['change'](delta)
            change = delta
        else:
            score = level
            change = None
        items.append(dict(id=spec['id'], name=spec['name'], value=value, change=change,
                          score=round(score, 3), weight=spec['weight']))
    if not items:
        return dict(items=[], net=None)
    weight_sum = sum(item['weight'] for item in items)
    net = sum(item['score'] * (item['weight'] / weight_sum) for item in items)
    return dict(items=items, net=round(net, 1))


def compute_from_series(series_list, cutoff=None, rate_shift_bps=0, today=None):
    by_id = {s['id']: s for s in series_list or []}
    readings, changes = {}, {}
    for driver in DRIVERS:
        curr, prev = latest_pair(by_id.get(driver, {}), cutoff)
        readings[driver] = curr
        changes[driver] = (curr - prev) if finite(curr) and finite(prev) else None
    if finite(readings.get('fedfunds')):
        readings['fedfunds'] = readings['fedfunds'] + (rate_shift_bps or 0) / 100.0
    scored = score_drivers(readings, changes)
    bias = classify(scored['net'])
    month = calendar_month(today)
    return dict(**bias, **scored, month=month, source='observed')


def classify_return(return_pct, threshold=1.0):
    if not finite(return_pct):
        return None
    if return_pct >= threshold:
        return 'bullish'
    if return_pct <= -threshold:
        return 'bearish'
    return 'choppy'


def monthly_gold_returns(candles):
    """Map YYYY-MM -> percent return using first/last closed daily closes in that month."""
    by_month = {}
    for candle in candles or []:
        stamp = candle.get('time') or ''
        close = candle.get('close')
        if len(stamp) < 7 or not finite(close):
            continue
        month = stamp[:7]
        bucket = by_month.setdefault(month, [])
        bucket.append(close)
    returns = {}
    for month, closes in by_month.items():
        if len(closes) < 2 or closes[0] == 0:
            continue
        returns[month] = round((closes[-1] / closes[0] - 1.0) * 100.0, 3)
    return returns
