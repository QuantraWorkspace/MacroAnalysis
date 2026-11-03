"""Economic surprise index per currency from ForexFactory actual vs forecast.

The free ForexFactory feed only covers the current week, so every released event seen by the
calendar refresh is kept in .local/calendar/surprises.json and the index grows over time.
Normalised surprise for one release: (actual - forecast) / scale, clipped to +/-SURPRISE_CLIP, where
scale = std of past surprises of the same event (>= SURPRISE_MIN_HISTORY of them) or else
|forecast - previous|, else |forecast| * 10%, else 1. The index is the mean over the window x 100/clip
(so +/-100 = every release a maximal beat/miss). Unemployment-type events are sign-flipped so that
positive always means "stronger than expected" for the currency.
"""
from datetime import datetime, timedelta, timezone
import json
import math
import re
import sys

from config import (SURPRISE_CLIP, SURPRISE_HALF_LIFE_DAYS, SURPRISE_IMPACT_WEIGHTS, SURPRISE_MIN_HISTORY, SURPRISE_STORE,
                    SURPRISE_WINDOWS_DAYS)
from event_parsing import parse_number

INVERTED = re.compile(r'unemployment|jobless|claims|claimant', re.I)


def record(events, store=None, path=None):
    """Merge released events (any currency) into the store; returns (store, changed)."""
    path = path or SURPRISE_STORE
    if store is None:
        try:
            store = json.loads(path.read_text())
        except (OSError, ValueError):
            store = {}
    changed = False
    for e in events or []:
        if not str(e.get('actual') or '').strip() or not str(e.get('consensus') or '').strip():
            continue
        row = {k: e.get(k) for k in ('title', 'currency', 'impact', 'date', 'consensus', 'previous', 'actual')}
        if store.get(e['id']) != row:
            store[e['id']] = row
            changed = True
    return store, changed


def save_events(events, path=None):
    from live_data import atomic_json
    path = path or SURPRISE_STORE
    store, changed = record(events, path=path)
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, store)
    return store


def normalised(rows):
    """Add 'z' to each row (chronological), using only earlier releases of the same event for scale."""
    past = {}
    out = []
    for r in sorted(rows, key=lambda r: r['date']):
        a, c, p = parse_number(r['actual']), parse_number(r['consensus']), parse_number(r.get('previous'))
        if a is None or c is None:
            continue
        raw = a - c
        hist = past.setdefault((r['currency'], r['title']), [])
        if len(hist) >= SURPRISE_MIN_HISTORY:
            m = sum(hist) / len(hist)
            scale = math.sqrt(sum((h - m) ** 2 for h in hist) / (len(hist) - 1)) or None
        else:
            scale = None
        scale = scale or (abs(c - p) if p is not None and c != p else None) or (abs(c) * 0.1 if c else None) or 1.0
        z = max(-SURPRISE_CLIP, min(SURPRISE_CLIP, raw / scale))
        if INVERTED.search(r['title']):
            z = -z
        hist.append(raw)
        out.append({**r, 'z': round(z, 3), 'surprise': round(raw, 6)})
    return out


def decayed(rows, now):
    """Impact-weighted mean surprise with exponential time decay (half-life SURPRISE_HALF_LIFE_DAYS)."""
    num = den = 0.0
    n = 0
    for r in rows:
        age = (now - datetime.fromisoformat(r['date'])).total_seconds() / 86400
        if age < 0:
            continue
        w = SURPRISE_IMPACT_WEIGHTS.get(r.get('impact'), 0.0) * 0.5 ** (age / SURPRISE_HALF_LIFE_DAYS)
        if w <= 0:
            continue
        num += w * r['z']
        den += w
        n += 1
    return dict(index=round(num / den * 100 / SURPRISE_CLIP, 1) if den else None, n=n, halfLifeDays=SURPRISE_HALF_LIFE_DAYS)


def build(store, now=None):
    now = now or datetime.now(timezone.utc)
    rows = normalised(list(store.values()))
    currencies = sorted({r['currency'] for r in rows})
    result = {}
    for ccy in currencies:
        mine = [r for r in rows if r['currency'] == ccy]
        entry = {}
        for days in SURPRISE_WINDOWS_DAYS:
            cutoff = (now - timedelta(days=days)).isoformat()
            win = [r for r in mine if r['date'] >= cutoff]
            entry[f'{days}d'] = dict(index=round(sum(r['z'] for r in win) / len(win) * 100 / SURPRISE_CLIP, 1) if win else None, n=len(win))
        entry['decay'] = decayed(mine, now)
        entry['latest'] = sorted(mine, key=lambda r: r['date'], reverse=True)[:6]
        result[ccy] = entry
    first = min((r['date'] for r in rows), default=None)
    return dict(builtAt=now.isoformat(timespec='seconds'), windows=list(SURPRISE_WINDOWS_DAYS), currencies=result,
                releases=len(rows), historySince=first,
                note='History = ForexFactory weekly archive (backfilled from the public calendar page) plus each refresh. Decay index: impact-weighted (High 1, Medium 0.6, Low 0.3), half-life %d days.' % SURPRISE_HALF_LIFE_DAYS)


def main():
    from calendar_events import read_json
    from config import CALENDAR_DIR as CACHE
    cal = read_json(CACHE / 'calendar.json') or {}
    store = save_events(cal.get('events'))
    try:
        from ff_archive import all_events
        store, _ = record([e for e in all_events() if e.get('consensus')], store=dict(store))
    except Exception as error:  # archive optional; USD store still works
        from log_util import warn
        warn('ff archive', error)
    return build(store)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Surprise index unavailable.'}))
        sys.exit(0)
