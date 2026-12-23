"""Attach ALFRED first-release vintages to live macro series.

Charts keep the latest revised FRED history. Scores and historical cutoffs use
vintagePoints: [[reference date, transformed value, publication date], ...].
Without FRED_API_KEY nothing is fetched and series stay marked unavailable.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import json
import math

from config import CACHE_DIR
from dates import shift_ym

ALFRED_TTL_H = 24
MONTHLY_LAST = {'tips', 'fedassets'}
MANUAL = {'ism', 'services'}


def shift_month(d, n):
    date.fromisoformat(d)
    return shift_ym(d, n) + '-01'


def _cache_key(series_id):
    return f'alfred-first-v3-{series_id}'


def _rows_from_cache(series_id):
    path = CACHE_DIR / f'{_cache_key(series_id)}.json'
    try:
        cached = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    payload = cached.get('payload') if isinstance(cached, dict) else None
    return payload if isinstance(payload, list) and payload else None


def _as_rows(raw):
    out = []
    for item in raw or []:
        try:
            d = item['date']
            value = float(item['value'])
            released = item.get('released') or item.get('realtime_start') or d
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        out.append((d, value, released))
    out.sort()
    return out


def vintage_points(series_id, rows, transform, today=None):
    """Transform first-release observations the same way live_data.transformed does."""
    today = today or date.today()
    parsed = _as_rows(rows)
    if series_id in MONTHLY_LAST:
        months = {}
        cutoff = today.isoformat()[:7]
        for d, value, released in parsed:
            if d[:7] < cutoff:
                months[d[:7] + '-01'] = (d, value, released)
        parsed = [(month, value, released) for month, (_orig, value, released) in months.items()]
    lookup = {d: (value, released) for d, value, released in parsed}
    points = []
    for d, raw, released in parsed:
        prior_date = None
        if transform in ('yoy', 'change'):
            prior_date = shift_month(d, -12 if transform == 'yoy' else -1)
            prior = lookup.get(prior_date)
            if prior is None or (transform == 'yoy' and prior[0] == 0):
                continue
            value = (raw / prior[0] - 1) * 100 if transform == 'yoy' else raw - prior[0]
        else:
            scale = {'level': 1, 'millions': .001, 'trillions': .000001}.get(transform)
            if scale is None:
                continue
            value = raw * scale
        points.append([d, round(value, 9), released])
    return points


def _apply(series, points, status_label):
    series['vintagePoints'] = points
    series['vintageStatus'] = status_label
    if not points:
        series.pop('firstReleaseLatest', None)
        series.pop('firstReleasedAt', None)
        series.pop('revision', None)
        return
    last = points[-1]
    series['firstReleaseLatest'] = last[1]
    series['firstReleaseDate'] = last[0]
    series['firstReleasedAt'] = last[2]
    revised = (series.get('points') or [None])[-1]
    if revised and revised[0] == last[0] and isinstance(revised[1], (int, float)):
        series['revision'] = round(revised[1] - last[1], 9)
        series['revisedLatest'] = revised[1]
    else:
        series.pop('revision', None)


def attach(payload, fetch=False, today=None, loader=None):
    """Mutate payload series in place. loader(series_id) may fetch; otherwise cache files only."""
    if not payload or not isinstance(payload.get('series'), list):
        return payload
    today = today or date.today()
    wanted = []
    for series in payload['series']:
        sid = series.get('id')
        if sid in MANUAL or series.get('status') == 'manual_snapshot':
            series['vintageStatus'] = 'manual'
            series.pop('vintagePoints', None)
            continue
        fred_id = series.get('seriesId')
        transform = series.get('transform')
        if not fred_id or not transform or series.get('provider') not in (None, 'FRED'):
            if series.get('provider') == 'FRED' or fred_id:
                series.setdefault('vintageStatus', 'unavailable')
            continue
        wanted.append((series, fred_id, transform))

    fetched = {}
    if fetch and wanted and loader:
        ids = list(dict.fromkeys(fred_id for _s, fred_id, _t in wanted))
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = {pool.submit(loader, fred_id): fred_id for fred_id in ids}
            for future in as_completed(tasks):
                fred_id = tasks[future]
                try:
                    fetched[fred_id] = future.result()
                except Exception:
                    fetched[fred_id] = None

    attached = 0
    for series, fred_id, transform in wanted:
        rows = fetched.get(fred_id) if fetch else None
        if not rows:
            rows = _rows_from_cache(fred_id)
        if not rows:
            if not series.get('vintagePoints'):
                series['vintageStatus'] = 'unavailable'
            continue
        points = vintage_points(series['id'], rows, transform, today=today)
        if not points:
            series['vintageStatus'] = 'unavailable'
            continue
        _apply(series, points, 'first-release')
        attached += 1

    payload['vintages'] = dict(
        attached=attached,
        available=attached > 0,
        asOf=today.isoformat(),
        note=('Historical cutoff uses ALFRED first-release values published by that month-end.'
              if attached else
              'First-release vintages are not loaded. Refresh with FRED_API_KEY to attach ALFRED history.'),
    )
    return payload
