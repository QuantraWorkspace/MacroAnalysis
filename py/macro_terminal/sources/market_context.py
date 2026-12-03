"""Market-implied context and release-cadence freshness, from free no-key FRED CSV downloads.

Descriptive only: these readings are not scored into the USD total or the gold bias.
"""
from config import FRED_SERIES_URL
from datetime import date, timedelta
import math

# id: (FRED series, label, unit, frequency, meaning of a rise)
MARKET_SERIES = {
    'curve_2s10s': ('T10Y2Y', '2s10s Treasury curve', 'pp', 'daily', 'Steeper curve (10y minus 2y)'),
    'breakeven_10y': ('T10YIE', '10-year breakeven inflation', '%', 'daily', 'Higher market-implied inflation'),
    'real_yield_10y': ('DFII10', '10-year real yield (TIPS)', '%', 'daily', 'Higher real yields usually weigh on gold'),
    'hy_spread': ('BAMLH0A0HYM2', 'High-yield credit spread', 'pp', 'daily', 'Wider spreads = tighter credit / risk-off'),
    'nfci': ('NFCI', 'Chicago Fed financial conditions', 'index', 'weekly', 'Positive = tighter than average'),
    'claims': ('ICSA', 'Initial jobless claims', 'k', 'weekly', 'More claims = softer labour market'),
    'sofr': ('SOFR', 'SOFR overnight rate', '%', 'daily', 'Higher overnight funding rate'),
    'usd_daily': ('DTWEXBGS', 'Broad USD index (daily)', 'index', 'daily', 'Firmer dollar usually weighs on gold'),
}
LOOKBACK_YEARS = 5


def _value_on_or_before(rows, target):
    best = None
    for d, v in rows:
        if d <= target:
            best = (d, v)
        else:
            break
    return best


def summarize_series(rows, unit='', today=None):
    """Latest reading, 1m/3m change, and z-score/percentile over a 5-year lookback."""
    if not rows:
        raise ValueError('no observations')
    rows = sorted(rows)
    if unit == 'k':
        rows = [(d, v / 1000) for d, v in rows]
    last_date, last = rows[-1]
    end = date.fromisoformat(last_date)

    def change(days):
        prior = _value_on_or_before(rows, (end - timedelta(days=days)).isoformat())
        return None if prior is None else round(last - prior[1], 4)

    start = (end - timedelta(days=365 * LOOKBACK_YEARS)).isoformat()
    window = [v for d, v in rows if d >= start]
    mean = sum(window) / len(window)
    sd = math.sqrt(sum((v - mean) ** 2 for v in window) / len(window)) if len(window) > 1 else 0
    return dict(
        date=last_date, value=round(last, 4),
        change1m=change(30), change3m=change(91),
        zscore=round((last - mean) / sd, 2) if sd else None,
        percentile=round(100 * sum(1 for v in window if v <= last) / len(window), 1),
        lookback=f'{LOOKBACK_YEARS}y', observations=len(window),
        ageDays=((today or date.today()) - end).days,
    )


def build_market_context(downloads, errors, today=None):
    out = []
    for key, (sid, label, unit, freq, meaning) in MARKET_SERIES.items():
        item = dict(id=key, seriesId=sid, name=label, unit=unit, frequency=freq, rising=meaning,
                    url=FRED_SERIES_URL.format(sid))
        if sid in downloads:
            try:
                item.update(summarize_series(downloads[sid]['rows'], unit, today),
                            retrievedAt=downloads[sid]['retrievedAt'], status='downloaded')
                stale = 10 if freq == 'daily' else 17
                if item['ageDays'] > stale:
                    item['status'] = 'stale'
            except ValueError as e:
                item.update(status='refresh_failed', error=str(e))
        else:
            item.update(status='refresh_failed', error=errors.get(sid, f'{sid}: download unavailable'))
        out.append(item)
    return out


# Typical days after the END of the reference period until the first release.
RELEASE_LAG_DAYS = {
    'cpi': 15, 'core_cpi': 15, 'ppi': 16, 'core_ppi': 16, 'payrolls': 9, 'jobs': 9,
    'sentiment': 1, 'permits': 19, 'gdp': 31, 'm2': 25, 'fedfunds': 2, 'treasury': 2,
    'fedassets': 4, 'tips': 2, 'usd': 8, 'ism': 2, 'services': 4,
}
GRACE_DAYS = 5


def release_status(series, today=None):
    """Expected first-release date of the next reference period, and whether it is overdue.

    Approximate: release calendars shift with holidays and government shutdowns.
    """
    today = today or date.today()
    points = series.get('points') or []
    if not points:
        return None
    step = series.get('step') or 1
    last = date.fromisoformat(points[-1][0])
    idx = last.year * 12 + last.month - 1 + step
    next_ref = date(idx // 12, idx % 12 + 1, 1)
    idx += step
    next_ref_end = date(idx // 12, idx % 12 + 1, 1) - timedelta(days=1)
    lag = RELEASE_LAG_DAYS.get(series.get('id'), 30)
    expected = next_ref_end + timedelta(days=lag)
    if today > expected + timedelta(days=GRACE_DAYS):
        state = 'overdue'
    elif today >= expected:
        state = 'due'
    else:
        state = 'current'
    return dict(nextReference=next_ref.isoformat(), expectedRelease=expected.isoformat(), state=state,
                manual=series.get('status') == 'manual_snapshot')


def wilson(hits, n, z=1.96):
    if not n:
        return None
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)
