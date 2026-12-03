"""Rule-based monthly XAU/USD bias from US real yields, dollar, rates, and liquidity.

Scoring is change-led (tuned on 2006–2026 month-start vintage vs GC=F). Levels are a
light anchor only — historical level→return correlations for TIPS were unstable.
Directional calls require |net| ≥ 2.0. Live freezes keep medium/strong setups only.
"""
from datetime import date
import math

DRIVERS = ('tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2')
from config import ROOT
from dates import shift_ym
import json

# Weights, anchors, thresholds and boosts are shared with the renderer (gold/bias.ts).
MODEL = json.loads((ROOT / 'data' / 'gold_bias_model.json').read_text())
DIRECTION_THRESHOLD = MODEL['thresholds']['direction']
STRENGTH_MEDIUM = MODEL['thresholds']['strengthMedium']
STRENGTH_STRONG = MODEL['thresholds']['strengthStrong']
RETURN_THRESHOLD = 1.0
# Only medium/strong directional months enter the live accuracy ledger.
FREEZE_MIN_STRENGTH = MODEL['thresholds']['freezeMinStrength']


def clamp(value, low=-10.0, high=10.0):
    return max(low, min(high, value))


def finite(value):
    return type(value) in (int, float) and not isinstance(value, bool) and math.isfinite(value)


def calendar_month(today=None):
    today = today or date.today()
    return f'{today.year:04d}-{today.month:02d}'


def shift_month(month, delta):
    """Shift YYYY-MM by delta months."""
    return shift_ym(month, delta)


def vintage_cutoff(month):
    """Last completed driver month before the bias month (month-start vintage)."""
    return shift_month(month, -1)


def latest_pair(series, cutoff=None):
    """Latest two values known by `cutoff` (YYYY-MM). Points may carry a third element, the publication date:
    then availability is decided by publication (released in or before the cutoff month), not by reference month."""
    points = series.get('points') or []
    if cutoff:
        points = [p for p in points if (p[2] if len(p) > 2 and p[2] else p[0])[:7] <= cutoff]
    if not points:
        return None, None
    curr = points[-1][1]
    prev = points[-2][1] if len(points) > 1 else None
    return (curr if finite(curr) else None), (prev if finite(prev) else None)


def strength_for(net):
    if not finite(net) or abs(net) < DIRECTION_THRESHOLD:
        return None
    magnitude = abs(net)
    if magnitude >= STRENGTH_STRONG:
        return 'strong'
    if magnitude >= STRENGTH_MEDIUM:
        return 'medium'
    return 'weak'


def strength_rank(strength):
    return {'weak': 1, 'medium': 2, 'strong': 3}.get(strength) or 0


def should_freeze(bias_result):
    """Live ledger only records setups that historically cleared the edge filter."""
    if not isinstance(bias_result, dict):
        return False
    if bias_result.get('bias') not in ('bullish', 'bearish'):
        return False
    if not finite(bias_result.get('net')):
        return False
    return strength_rank(bias_result.get('strength')) >= strength_rank(FREEZE_MIN_STRENGTH)


def classify(net):
    if net is None:
        return dict(bias='unavailable', label='UNAVAILABLE', strength=None,
                    desc='Need real yields, USD, rates, inflation, or liquidity readings.')
    strength = strength_for(net)
    if net >= DIRECTION_THRESHOLD:
        prefix = {'weak': 'WEAK ', 'medium': '', 'strong': 'STRONG '}.get(strength, '')
        return dict(
            bias='bullish', label=f'{prefix}BULLISH', strength=strength,
            desc='Falling real yields / softer rates and a softer dollar favor gold vs USD this month.')
    if net <= -DIRECTION_THRESHOLD:
        prefix = {'weak': 'WEAK ', 'medium': '', 'strong': 'STRONG '}.get(strength, '')
        return dict(
            bias='bearish', label=f'{prefix}BEARISH', strength=strength,
            desc='Rising real yields / firmer rates or a firmer dollar weigh on gold vs USD this month.')
    return dict(
        bias='choppy', label='CHOPPY', strength=None,
        desc='Driver changes are mixed or small; no medium-conviction monthly tilt.')


def score_drivers(readings, changes=None):
    """Change-led blend. Positive = bullish gold.

    Weights emphasize month-over-month moves in TIPS, Fed Funds, Treasuries, and USD.
    A light TIPS level term remains so extreme real-yield regimes still register.
    When TIPS Δ agrees with the rates/USD package the net is boosted; disagreement
    damps the signal (historical confirmation filter).
    """
    changes = changes or {}
    has_tips = finite(readings.get('tips'))
    has_usd = finite(readings.get('usd'))

    def delta(driver):
        value = changes.get(driver)
        return value if finite(value) else None

    def weight(d):
        if 'weightWithTipsOrUsd' in d and (has_tips or has_usd):
            return d['weightWithTipsOrUsd']
        if 'weightWithoutTips' in d and not has_tips:
            return d['weightWithoutTips']
        return d['weight']

    specs = [dict(id=d['id'], name=d['name'], weight=weight(d),
                  level=lambda v, d=d: clamp(d['levelDir'] * (v - d['anchor']) * d['levelScale']),
                  change=lambda x, d=d: clamp(d['changeDir'] * x * d['changeScale']))
             for d in MODEL['drivers']]
    blend, confirm = MODEL['blend'], MODEL['confirmation']
    items = []
    for spec in specs:
        if spec['weight'] <= 0:
            continue
        value = readings.get(spec['id'])
        if not finite(value):
            continue
        level = spec['level'](value)
        d = delta(spec['id'])
        if finite(d):
            # Change dominates; level is a soft anchor only.
            score = blend['level'] * level + blend['change'] * spec['change'](d)
            change = d
        else:
            score = level
            change = None
        items.append(dict(id=spec['id'], name=spec['name'], value=value, change=change,
                          score=round(score, 3), weight=spec['weight']))
    if not items:
        return dict(items=[], net=None)

    weight_sum = sum(item['weight'] for item in items)
    net = sum(item['score'] * (item['weight'] / weight_sum) for item in items)

    # Confirmation: TIPS Δ vs rates/USD package.
    tips_item = next((i for i in items if i['id'] == 'tips' and finite(i.get('change'))), None)
    aux_ids = set(confirm['auxIds'])
    aux = [i for i in items if i['id'] in aux_ids and finite(i.get('score'))]
    if tips_item and aux:
        band = confirm['signBand']
        tips_sign = 1 if tips_item['score'] > band else -1 if tips_item['score'] < -band else 0
        aux_net = sum(i['score'] * i['weight'] for i in aux)
        aux_sign = 1 if aux_net > band else -1 if aux_net < -band else 0
        if tips_sign and aux_sign and tips_sign == aux_sign:
            net *= confirm['agreeBoost']
        elif tips_sign and aux_sign and tips_sign != aux_sign:
            net *= confirm['disagreeDamp']

    return dict(items=items, net=round(net, 1))


def compute_from_series(series_list, cutoff=None, rate_shift_bps=0, today=None, month=None):
    """Score drivers using month-start vintage (prior completed month) by default."""
    target = month or calendar_month(today)
    vintage = cutoff if cutoff is not None else vintage_cutoff(target)
    by_id = {s['id']: s for s in series_list or []}
    readings, changes = {}, {}
    for driver in DRIVERS:
        curr, prev = latest_pair(by_id.get(driver, {}), vintage)
        readings[driver] = curr
        changes[driver] = (curr - prev) if finite(curr) and finite(prev) else None
    if finite(readings.get('fedfunds')):
        readings['fedfunds'] = readings['fedfunds'] + (rate_shift_bps or 0) / 100.0
    scored = score_drivers(readings, changes)
    bias = classify(scored['net'])
    return dict(**bias, **scored, month=target, vintage=vintage, source='observed')


def classify_return(return_pct, threshold=RETURN_THRESHOLD):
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


def monthly_returns_from_points(points):
    """Map YYYY-MM -> % return from dated price points.

    Daily history uses first→last close inside the month. When only one print
    exists per month, uses month-over-month level change.
    """
    by_month = {}
    for row in points or []:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        stamp, close = row[0], row[1]
        if not isinstance(stamp, str) or len(stamp) < 7 or not finite(close):
            continue
        by_month.setdefault(stamp[:7], []).append(close)
    returns = {}
    months = sorted(by_month)
    monthly_levels = {}
    for month in months:
        closes = by_month[month]
        monthly_levels[month] = closes[-1]
        if len(closes) >= 2 and closes[0] != 0:
            returns[month] = round((closes[-1] / closes[0] - 1.0) * 100.0, 3)
    for i, month in enumerate(months):
        if month in returns or i == 0:
            continue
        y, mo = int(month[:4]), int(month[5:7])
        prev_key = f'{y - 1}-12' if mo == 1 else f'{y}-{mo - 1:02d}'
        if months[i - 1] != prev_key:
            continue                                    # a skipped bar is not a one-month return
        prev = monthly_levels[prev_key]
        curr = monthly_levels[month]
        if finite(prev) and prev != 0 and finite(curr):
            returns[month] = round((curr / prev - 1.0) * 100.0, 3)
    return returns


MIN_RELIABLE_SAMPLE = 20


def rate_stats(hits, n):
    """Hit rate with a 95% Wilson interval; flags samples too small to read as skill."""
    from market_context import wilson
    interval = wilson(hits, n)
    return dict(hitRate=(hits / n) if n else None,
                hitLow=interval[0] if interval else None, hitHigh=interval[1] if interval else None,
                smallSample=n < MIN_RELIABLE_SAMPLE)


def backtest(series_list, gold_points, start_month=None, end_month=None, freeze_only=False):
    """Replay month-start vintage bias vs realized gold returns.

    Prediction for month M uses drivers available through M-1. Outcome is gold's
    return inside month M. Directional hit = predicted bias matches classify_return.
    When freeze_only=True, only medium/strong setups are scored (live ledger rule).
    """
    empty = dict(months=0, hitRate=None, directionalHitRate=None, byStrength={},
                 fromMonth=None, toMonth=None, events=[], freezeOnly=freeze_only)
    if not gold_points:
        return empty
    sample = gold_points[0]
    if isinstance(sample, dict):
        returns = monthly_gold_returns(gold_points)
    else:
        returns = monthly_returns_from_points(gold_points)
    if not returns:
        return empty
    months = sorted(returns)
    if start_month:
        months = [m for m in months if m >= start_month]
    if end_month:
        months = [m for m in months if m <= end_month]
    by_id = {s['id']: s for s in series_list or []}
    events = []
    for month in months:
        pred = compute_from_series(series_list, month=month)
        if pred['bias'] == 'unavailable' or pred['net'] is None:
            continue
        if not finite(latest_pair(by_id.get('tips', {}), pred['vintage'])[0]) \
                and not finite(latest_pair(by_id.get('usd', {}), pred['vintage'])[0]):
            continue
        if freeze_only and not should_freeze(pred):
            continue
        ret = returns.get(month)
        actual = classify_return(ret)
        if actual is None:
            continue
        hit = pred['bias'] == actual
        events.append(dict(
            month=month, bias=pred['bias'], label=pred['label'], net=pred['net'],
            strength=pred['strength'], vintage=pred['vintage'],
            actualReturn=ret, actualBias=actual, hit=hit))
    hits = sum(1 for e in events if e['hit'])
    directional = [e for e in events if e['bias'] in ('bullish', 'bearish')]
    dir_hits = sum(1 for e in directional if e['hit'])
    by_strength = {}
    for key in ('weak', 'medium', 'strong'):
        subset = [e for e in directional if e.get('strength') == key]
        by_strength[key] = dict(scored=len(subset), **rate_stats(sum(1 for e in subset if e['hit']), len(subset)))
    choppy = [e for e in events if e['bias'] == 'choppy']
    return dict(
        months=len(events),
        hitRate=(hits / len(events)) if events else None,
        directionalHitRate=(dir_hits / len(directional)) if directional else None,
        directionalStats=rate_stats(dir_hits, len(directional)),
        directionalMonths=len(directional),
        choppyMonths=len(choppy),
        byStrength=by_strength,
        fromMonth=events[0]['month'] if events else None,
        toMonth=events[-1]['month'] if events else None,
        events=list(reversed(events[-36:])),
        freezeOnly=freeze_only)
