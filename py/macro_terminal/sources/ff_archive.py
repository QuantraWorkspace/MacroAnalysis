"""Archive the ForexFactory weekly calendar (all currencies) with released actuals.

Each refresh: fetch the weekly JSON export (schedule, consensus, previous) and the public calendar
page's actuals for every currency, merge them into FF_ARCHIVE_DIR/<week>.json (an event's actual is
kept once seen) and write a raw timestamped snapshot when the content changed. The merged events
also feed the per-currency surprise store.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import sys

from config import FF_ARCHIVE_DIR, FF_CURRENCIES, FF_FEED_URL, FF_SOURCE_URL
from http_util import http_get
from live_data import atomic_json


def event_id(title, when):
    return sha256(f'{title}|{when}'.encode()).hexdigest()[:24]


def normalize_week(rows):
    """Weekly export rows -> {id: event}, every currency in FF_CURRENCIES."""
    out = {}
    for r in rows if isinstance(rows, list) else []:
        try:
            when = datetime.fromisoformat(r['date']).astimezone(timezone.utc).isoformat()
            title = str(r['title']).strip()[:200]
        except (KeyError, TypeError, ValueError):
            continue
        ccy = r.get('country')
        if ccy not in FF_CURRENCIES or not title:
            continue
        out[event_id(title, when)] = dict(title=title, currency=ccy, date=when, impact=r.get('impact') or 'Unrated',
                                          consensus=str(r.get('forecast') or '')[:100], previous=str(r.get('previous') or '')[:100],
                                          actual=str(r.get('actual') or '')[:100])
    return out


def merge(archive, schedule, actuals):
    """Schedule refreshes consensus/previous; an actual, once recorded, is never dropped."""
    events = dict(archive.get('events', {}))
    for eid, e in schedule.items():
        prior = events.get(eid, {})
        events[eid] = {**prior, **e, 'actual': e.get('actual') or prior.get('actual', '')}
    by_key = {(e['currency'], e['title'], e['date']): eid for eid, e in events.items()}
    for a in actuals:
        eid = by_key.get((a['currency'], a['title'], a['date'])) or event_id(a['title'], a['date'])
        base = events.get(eid, dict(title=a['title'], currency=a['currency'], date=a['date'], impact='Unrated', consensus='', previous=''))
        fill = {k: a[k] for k in ('consensus', 'previous', 'impact') if a.get(k) and not base.get(k) or (k == 'impact' and a.get(k) and base.get(k) == 'Unrated')}
        events[eid] = {**base, **fill, 'actual': a['actual'], 'actualSourceUrl': a.get('sourceUrl')}
    return events


def coverage_of(rows):
    from calendar_events import normalize
    return normalize(rows)['coverageStart']


def refresh(now=None, get=http_get, actuals_fn=None, archive_dir=None, skip_if_fresh_s=0):
    from datetime import timedelta
    now = now or datetime.now(timezone.utc)
    d = archive_dir or FF_ARCHIVE_DIR
    if skip_if_fresh_s:
        today_et = now.date()
        approx_week = (today_et - timedelta(days=(today_et.weekday() + 1) % 7)).isoformat()
        try:
            existing = json.loads((d / f'{approx_week}.json').read_text())
            age = (now - datetime.fromisoformat(existing['updatedAt'])).total_seconds()
            if 0 <= age < skip_if_fresh_s:
                return existing
        except (OSError, ValueError, KeyError):
            pass
    raw = json.loads(get(FF_FEED_URL, browser=True))
    week = coverage_of(raw)
    path = d / f'{week}.json'
    try:
        archive = json.loads(path.read_text())
    except (OSError, ValueError):
        archive = {}
    if actuals_fn is None:
        from calendar_actuals import released_actuals
        actuals_fn = lambda w, n: released_actuals(w, n, currencies=FF_CURRENCIES)
    try:
        actuals, actuals_error = actuals_fn(week, now), None
    except ValueError as error:
        actuals, actuals_error = [], str(error)
    events = merge(archive, normalize_week(raw), actuals)
    out = dict(week=week, updatedAt=now.isoformat(timespec='seconds'), source=FF_SOURCE_URL, feed=FF_FEED_URL,
               actualsError=actuals_error, events=events)
    digest = sha256(json.dumps(events, sort_keys=True).encode()).hexdigest()
    if archive.get('digest') != digest:
        atomic_json(d / 'raw' / f'{week}_{now.strftime("%Y%m%dT%H%M%SZ")}.json', dict(fetchedAt=out['updatedAt'], feed=raw, actuals=actuals))
    atomic_json(path, {**out, 'digest': digest})
    return out


def backfill(weeks, now=None, actuals_fn=None, archive_dir=None):
    """Archive past weeks from the calendar page alone (it carries actual, forecast and previous)."""
    from datetime import timedelta
    now = now or datetime.now(timezone.utc)
    d = archive_dir or FF_ARCHIVE_DIR
    if actuals_fn is None:
        from calendar_actuals import released_actuals
        actuals_fn = lambda w, n: released_actuals(w, n, currencies=FF_CURRENCIES)
    today = now.date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    done = []
    for k in range(1, weeks + 1):
        week = (sunday - timedelta(weeks=k)).isoformat()
        path = d / f'{week}.json'
        try:
            archive = json.loads(path.read_text())
        except (OSError, ValueError):
            archive = {}
        try:
            actuals = actuals_fn(week, now)
        except ValueError as error:
            done.append(dict(week=week, error=str(error)))
            continue
        events = merge(archive, {}, actuals)
        atomic_json(path, dict(week=week, updatedAt=now.isoformat(timespec='seconds'), source=FF_SOURCE_URL, backfilled=True,
                               events=events, digest=sha256(json.dumps(events, sort_keys=True).encode()).hexdigest()))
        done.append(dict(week=week, events=len(events)))
    return done


def all_events(archive_dir=None):
    d = archive_dir or FF_ARCHIVE_DIR
    events = {}
    for p in sorted(d.glob('*.json')):
        try:
            events.update({eid: {**e, 'id': eid} for eid, e in json.loads(p.read_text()).get('events', {}).items()})
        except (OSError, ValueError):
            continue
    return list(events.values())


if __name__ == '__main__':
    try:
        if '--backfill' in sys.argv:
            from config import FF_BACKFILL_WEEKS
            print(json.dumps(backfill(FF_BACKFILL_WEEKS)))
            sys.exit(0)
        r = refresh()
        released = sum(1 for e in r['events'].values() if e.get('actual'))
        print(json.dumps(dict(week=r['week'], events=len(r['events']), released=released, actualsError=r['actualsError'])))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'ForexFactory archive unavailable.'}))
