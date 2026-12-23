"""USD scorecard and regime, matching web/features/macro/calculations.ts.

Live freezes use the latest published (revised) observations. Historical replay
can pass vintage=True to read first-release points known by the cutoff month-end.
"""
from datetime import date
import math


WEIGHTS = {'Growth': 0.25, 'Inflation': 0.35, 'Employment': 0.20, 'Monetary': 0.20}


def clamp(value, low=-10.0, high=10.0):
    return max(low, min(high, value))


def js_round(value, digits=1):
    """Match JavaScript Math.round on a scaled value (half toward +inf)."""
    scale = 10 ** digits
    return math.floor(value * scale + 0.5) / scale


def month_end(ym):
    year, month = int(ym[:4]), int(ym[5:7])
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1).isoformat()


def _points(series, cutoff, vintage):
    latest = None
    points = series.get('points') or []
    if points:
        latest = str(points[-1][0])[:7]
    use_vintage = bool(vintage and cutoff and latest and cutoff < latest and series.get('vintagePoints'))
    if use_vintage:
        as_of = month_end(cutoff)
        return [p for p in series['vintagePoints'] if str(p[2] if len(p) > 2 and p[2] else p[0])[:10] <= as_of]
    return [p for p in points if str(p[0])[:7] <= cutoff] if cutoff else list(points)


def latest_pair(series_by_id, sid, cutoff, vintage=False):
    series = series_by_id.get(sid)
    if not series:
        return None, None
    pts = _points(series, cutoff, vintage)
    if not pts:
        return None, None
    curr = pts[-1][1]
    prev = pts[-2][1] if len(pts) > 1 else None
    return (curr if isinstance(curr, (int, float)) and math.isfinite(curr) else None,
            prev if isinstance(prev, (int, float)) and math.isfinite(prev) else None)


def _add(items, sid, group, name, value, score, unit, state):
    if value is None:
        return
    items.append(dict(id=sid, group=group, name=name, val=value, score=score, unit=unit, state=state))


def compute(series_list, cutoff=None, vintage=False):
    series_by_id = {s['id']: s for s in series_list or []}
    if not cutoff:
        lasts = [str(s['points'][-1][0])[:7] for s in series_list or [] if s.get('points')]
        cutoff = max(lasts) if lasts else None
    if not cutoff:
        return None
    items = []
    v, _ = latest_pair(series_by_id, 'ism', cutoff, vintage)
    _add(items, 'ism', 'Growth', 'Manufacturing PMI', v, None if v is None else clamp((v - 50.0) / 1.5), 'index',
         None if v is None else ('Expansion' if v >= 50 else 'Contraction'))
    v, _ = latest_pair(series_by_id, 'services', cutoff, vintage)
    _add(items, 'services', 'Growth', 'Services PMI', v, None if v is None else clamp((v - 50.0) / 1.5), 'index',
         None if v is None else ('Expansion' if v >= 50 else 'Contraction'))
    v, _ = latest_pair(series_by_id, 'gdp', cutoff, vintage)
    _add(items, 'gdp', 'Growth', 'Real GDP Growth', v, None if v is None else clamp((v - 2.0) * 2.0), '% annualized',
         None if v is None else ('Above Potential' if v >= 2.0 else 'Below Potential'))
    v, _ = latest_pair(series_by_id, 'sentiment', cutoff, vintage)
    _add(items, 'sentiment', 'Growth', 'Consumer Sentiment', v, None if v is None else clamp((v - 65.0) / 4.0), 'index',
         None if v is None else ('Optimistic' if v >= 65 else 'Subdued'))
    v, _ = latest_pair(series_by_id, 'permits', cutoff, vintage)
    _add(items, 'permits', 'Growth', 'Building Permits', v, None if v is None else clamp((v - 1450.0) / 40.0), 'k units',
         None if v is None else ('Healthy Housing' if v >= 1450 else 'Cooling Construction'))
    v, _ = latest_pair(series_by_id, 'cpi', cutoff, vintage)
    _add(items, 'cpi', 'Inflation', 'Headline CPI', v, None if v is None else clamp((v - 2.0) * 3.0), '% YoY',
         None if v is None else ('Elevated Inflation' if v >= 3.0 else 'Near Target' if v >= 2.0 else 'Sub-target'))
    v, _ = latest_pair(series_by_id, 'core_cpi', cutoff, vintage)
    _add(items, 'core_cpi', 'Inflation', 'Core CPI (ex-Food/Energy)', v, None if v is None else clamp((v - 2.0) * 3.0), '% YoY',
         None if v is None else ('Sticky Core' if v >= 3.0 else 'Contained Core'))
    v, _ = latest_pair(series_by_id, 'ppi', cutoff, vintage)
    _add(items, 'ppi', 'Inflation', 'Producer Prices (PPI)', v, None if v is None else clamp((v - 2.0) * 1.8), '% YoY',
         None if v is None else ('Severe Pipeline Costs' if v >= 5.0 else 'Moderate Pipeline'))
    v, _ = latest_pair(series_by_id, 'core_ppi', cutoff, vintage)
    _add(items, 'core_ppi', 'Inflation', 'Core PPI', v, None if v is None else clamp((v - 2.0) * 2.5), '% YoY',
         None if v is None else ('Pipeline Sticky' if v >= 3.5 else 'Normal'))
    v, _ = latest_pair(series_by_id, 'jobs', cutoff, vintage)
    _add(items, 'jobs', 'Employment', 'Monthly Payroll Change', v, None if v is None else clamp((v - 110.0) / 15.0), 'k jobs',
         None if v is None else ('Robust Hiring' if v >= 150 else 'Steady Labor' if v >= 100 else 'Cooling Labor'))
    v, _ = latest_pair(series_by_id, 'm2', cutoff, vintage)
    _add(items, 'm2', 'Monetary', 'M2 Money Supply', v, None if v is None else clamp((v - 4.5) * 1.6), '% YoY',
         None if v is None else ('Expansionary Liquidity' if v >= 6.0 else 'Neutral Liquidity'))
    v, _ = latest_pair(series_by_id, 'fedfunds', cutoff, vintage)
    _add(items, 'fedfunds', 'Monetary', 'Effective Fed Funds', v, None if v is None else clamp((v - 2.25) * 2.2), '%',
         None if v is None else ('Restrictive Policy' if v >= 3.0 else 'Neutral Policy'))
    v, _ = latest_pair(series_by_id, 'treasury', cutoff, vintage)
    _add(items, 'treasury', 'Monetary', '10Y Treasury Yield', v, None if v is None else clamp((v - 2.5) * 2.4), '%',
         None if v is None else ('High Yield Term Premium' if v >= 4.0 else 'Moderate Yield'))
    v, _ = latest_pair(series_by_id, 'fedassets', cutoff, vintage)
    _add(items, 'fedassets', 'Monetary', 'Federal Reserve Balance Sheet', v, None if v is None else clamp((7.5 - v) * 2.5), '$ trillion',
         None if v is None else ('Active QT Runoff' if v < 7.5 else 'Expanded Assets'))
    if len(items) < 8:
        return None

    def avg(group):
        scores = [x['score'] for x in items if x['group'] == group]
        return sum(scores) / len(scores) if scores else 0.0

    growth, infl, emp, mon = avg('Growth'), avg('Inflation'), avg('Employment'), avg('Monetary')
    net = (growth * 0.25 + infl * 0.35 + emp * 0.20 + mon * 0.20) * 10.0
    if net >= 45:
        stance = 'AGGRESSIVELY HAWKISH'
    elif net >= 15:
        stance = 'MODERATELY HAWKISH'
    elif net <= -45:
        stance = 'AGGRESSIVELY DOVISH'
    elif net <= -15:
        stance = 'MODERATELY DOVISH'
    else:
        stance = 'NEUTRAL / BALANCED'
    if growth >= 0 and infl >= 0:
        regime_id, regime = 'reflation', 'Q1: Reflation / Expansion'
    elif growth < 0 and infl >= 0:
        regime_id, regime = 'stagflation', 'Q2: Stagflation / Late-Cycle'
    elif growth < 0 and infl < 0:
        regime_id, regime = 'deflation', 'Q3: Deflation / Contraction'
    else:
        regime_id, regime = 'goldilocks', 'Q4: Goldilocks / Disinflation'
    direction = 'hawkish' if net >= 15 else 'dovish' if net <= -15 else 'neutral'
    vintage_used = vintage and any((series_by_id.get(i['id']) or {}).get('vintagePoints') for i in items)
    return dict(
        cutoff=cutoff, netScore=js_round(net), stance=stance, direction=direction,
        growthAvg=js_round(growth), inflAvg=js_round(infl), empAvg=js_round(emp), monAvg=js_round(mon),
        regimeId=regime_id, regimeName=regime, indicators=items, vintage=bool(vintage_used),
        inputs=len(items),
    )
