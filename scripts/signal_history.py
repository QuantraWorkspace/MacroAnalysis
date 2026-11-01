"""Monthly gold-bias signal history for accuracy tracking and the walk-forward backtest.

Driver data: ALFRED first-release vintages when FRED_API_KEY is available (point-in-time), otherwise the
latest-revised values in data/quantra.db, which carry hindsight (revisions). The payload always says which.
Gold: monthly GC=F closes from Yahoo (cached).
"""
import json

from feed_cache import cached_or_fetch
from gold_bias import DRIVERS, compute_from_series, monthly_returns_from_points

GOLD_MONTHLY_TTL_H = 24
ALFRED_TTL_H = 24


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
    """Monthly values dated by the month they were FIRST PUBLISHED (not the reference month), so a month-start
    vintage only sees data that existed then: e.g. September CPI (released mid-October) first counts for November."""
    by, rel = {}, {}
    for r in rows:
        by[r['date'][:7]] = r['value']              # last first-release value in the reference month
        rel[r['date'][:7]] = max(rel.get(r['date'][:7], ''), r.get('released') or r['date'])
    vals = {}
    for m in sorted(by):
        if transform == 'yoy':
            prev = by.get(f'{int(m[:4]) - 1}-{m[5:]}')
            if not prev:
                continue
            vals[m] = round((by[m] / prev - 1) * 100, 3)
        else:
            vals[m] = by[m]
    out = {}
    for m, v in vals.items():
        out[rel[m][:7]] = v                          # latest reference month published in that calendar month
    return [[f'{k}-01', out[k]] for k in sorted(out)]


ALFRED_CHUNK_YEARS = 4    # ALFRED caps vintage dates per request (~2000); daily series need chunked real-time windows


def _alfred_obs(params, get):
    from urllib.parse import urlencode
    from config import ALFRED_OBS_URL
    from env_util import env_value
    from fx_scorecards import _get
    q = dict(params, api_key=env_value('FRED_API_KEY'), file_type='json', output_type=4)
    try:
        raw = json.loads((get or _get)(ALFRED_OBS_URL + '?' + urlencode(q)))
    except Exception as e:  # noqa: BLE001 - the URL carries the key, so report the type only
        raise ValueError(f"ALFRED download failed for {params['series_id']} ({type(e).__name__}).") from None
    return [dict(date=o['date'], value=float(o['value']), released=o.get('realtime_start')) for o in raw.get('observations', []) if o.get('value') not in (None, '.')]


def fetch_first_release(series_id, start='2003-01-01', get=None, today=None):
    """ALFRED initial-release values only (output_type=4), full history. Returns [{date, value}]; never exposes the key.
    Falls back to chunked windows (observations and real-time both inside the chunk) when one request has too many vintages."""
    from datetime import date
    try:
        return _alfred_obs(dict(series_id=series_id, observation_start=start, realtime_start='1776-07-04', realtime_end='9999-12-31'), get)
    except ValueError:
        pass
    today = today or date.today()
    out, y = [], int(start[:4])
    while y <= today.year:
        hi = min(y + ALFRED_CHUNK_YEARS, today.year + 1)
        obs_end = f'{hi - 1}-12-31'
        rt_end = min(date(hi, 3, 31), today).isoformat()      # first releases of late-December obs land in the next year
        out += _alfred_obs(dict(series_id=series_id, observation_start=f'{y}-01-01', observation_end=obs_end,
                                realtime_start=f'{y}-01-01', realtime_end=rt_end), get)
        y = hi
    return out


def alfred_series():
    """First-release driver series from ALFRED. Returns (series_list, per-driver provenance) or (None, reason)."""
    from alfred import status
    from feed_cache import cached_or_fetch
    from live_data import FRED
    if not status()['available']:
        return None, 'FRED_API_KEY not set'
    out, prov = [], {}
    for d in DRIVERS:
        sid, transform = FRED[d]
        rows = cached_or_fetch(f'alfred-first-v2-{sid}', lambda sid=sid: fetch_first_release(sid), ALFRED_TTL_H)
        if isinstance(rows, dict) or not rows:
            prov[d] = f"unavailable ({rows.get('error') if isinstance(rows, dict) else 'empty'})"
            continue
        out.append(dict(id=d, points=_monthly(rows, transform)))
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
                dataNote='Point-in-time: ALFRED first releases, each counted from the month it was published (no revisions, no release-date look-ahead).' if point_in_time else
                'HINDSIGHT: drivers use today\'s revised data (no FRED_API_KEY for ALFRED vintages), so results overstate live skill.')
