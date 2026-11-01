"""Data health: freshness vs expected cadence, missing-data gaps, outliers, source status and last good snapshot.

Reads the local feed cache (.local/cache), the change-only archive (.local/archive/series) and the SQLite macro
observations. Pure read: never fetches or edits data.
"""
from datetime import date, datetime, timezone
import json
import statistics
import sys

from config import (CACHE_DIR, HEALTH_AGING_FACTOR, HEALTH_FEED_TTL_H, HEALTH_GAP_FACTOR, HEALTH_GAP_LOOKBACK_DAYS,
                    HEALTH_GRACE_DAYS, HEALTH_OUTLIER_Z, HEALTH_PUBLICATION_LAG_DAYS, HEALTH_STALE_FACTOR, SERIES_ARCHIVE_DIR)

CADENCES = ((2, 'daily', 1), (10, 'weekly', 7), (45, 'monthly', 30), (200, 'quarterly', 91))


def _d(s):
    return date.fromisoformat(str(s)[:10])


def cadence(points):
    """Median spacing of the last 40 observations, bucketed to daily/weekly/monthly/quarterly."""
    ds = [_d(p[0]) for p in points[-41:]]
    gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
    if not gaps:
        return None, None
    med = statistics.median(gaps)
    for limit, name, days in CADENCES:
        if med <= limit:
            return name, days
    return 'annual', 365


def gaps(points, cad_days, today):
    cutoff = today.toordinal() - HEALTH_GAP_LOOKBACK_DAYS
    ds = [_d(p[0]) for p in points if _d(p[0]).toordinal() >= cutoff]
    limit = cad_days * HEALTH_GAP_FACTOR + (3 if cad_days == 1 else 0)   # weekends/holidays on daily series
    return [dict(after=a.isoformat(), before=b.isoformat(), days=(b - a).days) for a, b in zip(ds, ds[1:]) if (b - a).days > limit]


def outlier(points):
    vals = [p[1] for p in points[-251:] if isinstance(p[1], (int, float))]
    ch = [b - a for a, b in zip(vals, vals[1:])]
    if len(ch) < 30:
        return None
    hist, last = ch[:-1], ch[-1]
    sd = statistics.pstdev(hist)
    if not sd:
        return None
    z = (last - statistics.fmean(hist)) / sd
    return dict(z=round(z, 1), change=round(last, 4)) if abs(z) >= HEALTH_OUTLIER_Z else None


def last_snapshot(key):
    d = SERIES_ARCHIVE_DIR / key
    files = sorted(d.glob('*.json')) if d.exists() else []
    return dict(at=files[-1].stem, count=len(files)) if files else None


def series_health(key, points, saved_at, today):
    name, cad_days = cadence(points)
    last = _d(points[-1][0])
    age = (today - last).days
    grace = HEALTH_GRACE_DAYS.get(name, 0) + next((v for k, v in HEALTH_PUBLICATION_LAG_DAYS.items() if key.startswith(k)), 0)
    state = 'fresh'
    if cad_days:
        if age > cad_days * HEALTH_STALE_FACTOR + grace:
            state = 'stale'
        elif age > cad_days * HEALTH_AGING_FACTOR + grace:
            state = 'aging'
    g = gaps(points, cad_days or 1, today)
    o = outlier(points)
    return dict(key=key, kind='series', cadence=name, last=last.isoformat(), ageDays=age, state=state, observations=len(points),
                gaps=len(g), gapExamples=g[-3:], outlier=o, fetchedAt=saved_at, snapshot=last_snapshot(key))


def feed_health(key, payload, saved_at, now):
    err = payload.get('error') if isinstance(payload, dict) else None
    age_h = (now - datetime.fromisoformat(saved_at)).total_seconds() / 3600 if saved_at else None
    ttl = HEALTH_FEED_TTL_H.get(key)
    state = 'error' if err else 'stale' if ttl and age_h is not None and age_h > ttl * HEALTH_STALE_FACTOR else 'aging' if ttl and age_h and age_h > ttl else 'fresh'
    problems = []
    if isinstance(payload, dict):
        for f in payload.get('feeds') or []:          # news feed status per source
            if isinstance(f, dict) and (f.get('error') or f.get('unavailable')):
                problems.append(f"{f.get('name') or f.get('id')}: {f.get('error') or f.get('unavailable')}")
    return dict(key=key, kind='feed', fetchedAt=saved_at, ageHours=round(age_h, 1) if age_h is not None else None, ttlHours=ttl,
                state=state, error=err, problems=problems[:8], snapshot=last_snapshot(key))


def db_health(today):
    try:
        from database import get_connection
        with get_connection() as c:
            rows = c.execute('SELECT s.id, s.name, s.frequency, MAX(o.observation_date) last, COUNT(o.value) n FROM macro_series s '
                             'LEFT JOIN macro_observations o ON o.series_id = s.id GROUP BY s.id ORDER BY s.id').fetchall()
    except Exception as e:  # noqa: BLE001 - report, never crash the panel
        return dict(error=f'Database unavailable: {type(e).__name__}')
    out = []
    for r in rows:
        freq = (r['frequency'] or '').lower()
        cad = dict(daily=1, weekly=7, monthly=30, quarterly=91).get(freq)
        age = (today - _d(r['last'])).days if r['last'] else None
        grace = HEALTH_GRACE_DAYS.get(freq, 0)
        state = 'missing' if age is None else 'stale' if cad and age > cad * HEALTH_STALE_FACTOR + grace else 'aging' if cad and age > cad * HEALTH_AGING_FACTOR + grace else 'fresh'
        out.append(dict(key=r['id'], name=r['name'], cadence=freq, last=r['last'], ageDays=age, observations=r['n'], state=state))
    return dict(rows=out)


def build(cache_dir=None, today=None, now=None):
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    series, feeds = [], []
    for f in sorted((cache_dir or CACHE_DIR).glob('*.json')):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            feeds.append(dict(key=f.stem, kind='feed', state='error', error='Cache file unreadable.'))
            continue
        p, saved = d.get('payload'), d.get('savedAt')
        if isinstance(p, list) and p and isinstance(p[0], list) and len(p[0]) == 2:
            series.append(series_health(f.stem, p, saved, today))
        elif isinstance(p, dict):
            feeds.append(feed_health(f.stem, p, saved, now))
    from secrets_store import status as key_status
    counts = {}
    for r in series + feeds:
        counts[r['state']] = counts.get(r['state'], 0) + 1
    return dict(builtAt=now.isoformat(timespec='seconds'), counts=counts, series=series, feeds=feeds, database=db_health(today),
                keys=key_status()['keys'],
                rules=dict(aging=HEALTH_AGING_FACTOR, stale=HEALTH_STALE_FACTOR, graceDays=HEALTH_GRACE_DAYS, gapFactor=HEALTH_GAP_FACTOR, outlierZ=HEALTH_OUTLIER_Z),
                note='Cadence is inferred from each series. Aging/stale = age beyond cadence × factor plus a publication-lag grace. '
                     'Gaps count missing stretches in the last two years; outlier = latest change ≥ z threshold vs the last 250 changes.')


if __name__ == '__main__':
    print(json.dumps(build()))
