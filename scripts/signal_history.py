"""Monthly gold-bias signal history for accuracy tracking and the walk-forward backtest.

Driver data: ALFRED first-release vintages when FRED_API_KEY is available (point-in-time), otherwise the
latest-revised values in data/quantra.db, which carry hindsight (revisions). The payload always says which.
Gold: monthly GC=F closes from Yahoo (cached).
"""
from feed_cache import cached_or_fetch
from gold_bias import DRIVERS, compute_from_series, monthly_returns_from_points

GOLD_MONTHLY_TTL_H = 24


def db_series():
    from database import get_connection
    with get_connection() as c:
        rows = c.execute('SELECT series_id, observation_date, value FROM macro_observations WHERE series_id IN (%s) ORDER BY observation_date'
                         % ','.join('?' * len(DRIVERS)), DRIVERS).fetchall()
    by = {}
    for r in rows:
        by.setdefault(r['series_id'], []).append([r['observation_date'], r['value']])
    return [dict(id=k, points=v) for k, v in by.items()]


def _monthly(rows, transform):
    by = {}
    for r in rows:
        by[r['date'][:7]] = r['value']              # last first-release value in the month
    months = sorted(by)
    if transform == 'yoy':
        out = []
        for m in months:
            y, mo = int(m[:4]), m[5:]
            prev = by.get(f'{y - 1}-{mo}')
            if prev:
                out.append([f'{m}-01', round((by[m] / prev - 1) * 100, 3)])
        return out
    return [[f'{m}-01', by[m]] for m in months]


def alfred_series():
    """First-release driver series from ALFRED. Returns (series_list, per-driver provenance) or (None, reason)."""
    from alfred import fetch_vintages, status
    from live_data import FRED
    if not status()['available']:
        return None, 'FRED_API_KEY not set'
    out, prov = [], {}
    for d in DRIVERS:
        sid, transform = FRED[d]
        res = fetch_vintages(sid, start='2004-01-01')
        if res.get('error') or not res.get('rows'):
            prov[d] = 'unavailable'
            continue
        out.append(dict(id=d, points=_monthly(res['rows'], transform)))
        prov[d] = f'ALFRED first release ({sid})'
    return out, prov


def gold_returns():
    from app_accuracy import fetch_gold_monthly_points
    pts = cached_or_fetch('gold-monthly', fetch_gold_monthly_points, GOLD_MONTHLY_TTL_H)
    if isinstance(pts, dict) and pts.get('error'):
        return None, pts['error']
    # Yahoo repeats the in-progress bar as a second point with the same date; keep one point per date.
    pts = list({p[0]: p for p in pts}.values())
    return monthly_returns_from_points(pts), None


def history(start_month=None, end_month=None, use_alfred=True):
    rets, err = gold_returns()
    if rets is None:
        return dict(available=False, reason=f'Gold monthly history unavailable: {err}')
    series, prov = (alfred_series() if use_alfred else (None, 'disabled'))
    point_in_time = series is not None
    if not point_in_time:
        series, prov = db_series(), {d: 'latest revised values (hindsight)' for d in DRIVERS}
    rows = []
    for m in sorted(rets):
        if (start_month and m < start_month) or (end_month and m > end_month):
            continue
        p = compute_from_series(series, month=m)
        if p['net'] is None:
            continue
        rows.append(dict(month=m, net=p['net'], bias=p['bias'], strength=p['strength'], ret=rets[m]))
    return dict(available=bool(rows), pointInTime=point_in_time, provenance=prov, rows=rows,
                dataNote='Point-in-time ALFRED first releases.' if point_in_time else
                'HINDSIGHT: drivers use today\'s revised data (no FRED_API_KEY for ALFRED vintages), so results overstate live skill.')
