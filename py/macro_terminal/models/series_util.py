"""Shared daily-series helpers (FRED via the last-good cache, XAUS gold)."""
from datetime import date, datetime, timedelta, timezone
import json

from config import XAUS_CHART_URL


def fred_rows(series, days=None):
    from feed_cache import with_cache
    from live_data import fetch_fred
    # Official API first: the public CSV graph URL often fails from Cloud Run.
    rows, off = with_cache(f'cross-{series}', lambda: fetch_fred(series, min_rows=1, keep_future=True)['rows'] or (_ for _ in ()).throw(ValueError('empty')))
    if days:
        cutoff = (date.today() - timedelta(days=days)).isoformat()
        rows = [r for r in rows if r[0] >= cutoff]
    return rows, off


def gold_daily():
    from feed_cache import with_cache
    from fx_scorecards import _get
    raw, off = with_cache('cross-gold', lambda: json.loads(_get(XAUS_CHART_URL + 'symbol=xau&interval=1d&range=2y')))
    return [(datetime.fromtimestamp(p['t'], timezone.utc).date().isoformat(), float(p['c'])) for p in raw.get('points', []) if p.get('c') is not None], off


def asof(rows, day):
    """Last value on or before day (rows sorted by date)."""
    v = None
    for d, x in rows:
        if d > day:
            break
        v = x
    return v


def percentile(values, x):
    return round(sum(1 for v in values if v <= x) / len(values) * 100) if values else None
