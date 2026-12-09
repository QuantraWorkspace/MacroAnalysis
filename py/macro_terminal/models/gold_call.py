"""Gold call for a US release, conditional on the surprise, and the gold move it is graded against.

Gold reacts to the surprise against the consensus, not to the level of the print. A print above the
consensus usually lifts the dollar and real yields and pushes gold down; for the unemployment rate and
jobless claims a higher print is the weak-economy reading and usually lifts gold. Rule-based directional
calls are restricted to Tier-1 macro movers outside a calibrated surprise dead-zone (`Neutral (Sideways)`
inside the dead-zone), and simultaneous same-timestamp releases are combined into one priority-weighted
composite Gold call.

Graded on indicative XAU/USD 15-minute candles over both 15m and 60m windows after the release.
"""
from datetime import datetime, timedelta, timezone
import json
import math
import re

import accuracy
from config import CALENDAR_DIR, SURPRISE_MIN_HISTORY, SURPRISE_STORE

BULL, BEAR, FLAT = 'Bullish (Up)', 'Bearish (Down)', 'Neutral (Sideways)'
CANDLE = timedelta(minutes=15)
WINDOW_15M = timedelta(minutes=15)
WINDOW = timedelta(minutes=60)
MAX_GAP = timedelta(minutes=30)   # candles further than this from the release or the window end are a market gap
MAX_AGE = timedelta(days=25)      # 15-minute candles reach back about a month
RETRY = timedelta(minutes=10)

# A higher print is the weaker-economy reading: dollar down, gold up.
INVERTED = r'unemployment rate|unemployment claims|jobless claims|continuing claims|initial claims'
# No clean dollar read from the number.
NO_RULE = r'crude oil|natural gas|inventor|storage|auction|speaks|speech|minutes|press conference|statement|testif'

# Rule-based Gold calls are restricted to Tier-1 US macro movers.
TIER1_GOLD_MOVERS = (
    r'non-?farm|payrolls'
    r'|unemployment\s+rate'
    r'|average\s+hourly\s+earnings'
    r'|(?:unemployment|jobless|initial|continuing)\s+claims'
    r'|\b(?:core\s+)?cpi\b|consumer\s+price(?:\s+index)?'
    r'|\b(?:core\s+)?pce\b|personal\s+consumption\s+expenditures\s+price'
    r'|\b(?:core\s+)?ppi\b|producer\s+price'
    r'|(?:core\s+)?retail\s+sales'
    r'|ism\s+(?:manufacturing|services|non-?manufacturing)(?!.*\bprices\b)'
    r'|(?:advance|prelim(?:inary)?|final|real)?\s*\bgdp\b(?!\s*(?:price|deflator))'
    r'|\bfomc\b|federal\s+funds\s+rate'
)

# Minimum canonical-unit dead-zone floors (raw units matching accuracy.numeric()[0]).
TIER1_FLOORS = [
    (r'non-?farm|payrolls', 15_000.0),
    (r'(?:unemployment|jobless|initial|continuing)\s+claims', 10_000.0),
    (r'unemployment\s+rate', 0.1),
    (r'average\s+hourly\s+earnings|\b(?:core\s+)?cpi\b|consumer\s+price|\b(?:core\s+)?pce\b|personal\s+consumption\s+expenditures\s+price|\b(?:core\s+)?ppi\b|producer\s+price', 0.1),
    (r'(?:core\s+)?retail\s+sales|(?:advance|prelim(?:inary)?|final|real)?\s*\bgdp\b(?!\s*(?:price|deflator))', 0.2),
    (r'ism\s+(?:manufacturing|services|non-?manufacturing)', 0.5),
    (r'\bfomc\b|federal\s+funds\s+rate', 0.125),
]

# Unified priority-weight table across all Tier-1 releases (specific y/y before m/m / generic).
TIER1_GOLD_WEIGHTS = [
    (r'non-?farm|payrolls', 0.60),
    (r'\bfomc\b|federal\s+funds\s+rate', 0.50),
    (r'(?:\bcore\s+cpi\b|\bcore\s+pce\b).*y/y', 0.10),
    (r'(?:\bcpi\b|\bpce\b).*y/y', 0.10),
    (r'\bcore\s+cpi\b|core\s+consumer\s+price', 0.45),
    (r'\bcore\s+pce\b|core\s+personal\s+consumption\s+expenditures\s+price', 0.45),
    (r'\bcpi\b|consumer\s+price', 0.30),
    (r'\bpce\b|personal\s+consumption\s+expenditures\s+price', 0.30),
    (r'unemployment\s+rate', 0.25),
    (r'(?:advance|prelim(?:inary)?|final|real)?\s*\bgdp\b(?!\s*(?:price|deflator))', 0.25),
    (r'core\s+retail\s+sales', 0.25),
    (r'retail\s+sales', 0.20),
    (r'ism\s+(?:manufacturing|services|non-?manufacturing)', 0.20),
    (r'\b(?:core\s+)?ppi\b|producer\s+price', 0.15),
    (r'average\s+hourly\s+earnings', 0.15),
    (r'(?:unemployment|jobless|initial|continuing)\s+claims', 0.10),
]


def is_tier1_mover(title):
    """True when `title` is a Tier-1 US macro mover eligible for a rule-based Gold call."""
    t = (title or '').lower()
    if not t or re.search(NO_RULE, t):
        return False
    return bool(re.search(TIER1_GOLD_MOVERS, t))


def _floor_for(title):
    t = (title or '').lower()
    for pattern, floor_raw in TIER1_FLOORS:
        if re.search(pattern, t):
            return floor_raw
    return 0.0


def tier1_weight(title):
    """Priority weight in composite timestamp bundles (0.0 for non-Tier-1 releases)."""
    if not is_tier1_mover(title):
        return 0.0
    t = (title or '').lower()
    for pattern, weight in TIER1_GOLD_WEIGHTS:
        if re.search(pattern, t):
            return weight
    return 0.15


def rule(title):
    """{'ifAbove': ..., 'ifBelow': ...}, or None when the release is not a Tier-1 macro mover."""
    if not is_tier1_mover(title):
        return None
    t = (title or '').lower()
    inverted = bool(re.search(INVERTED, t))
    return {'ifAbove': BULL if inverted else BEAR, 'ifBelow': BEAR if inverted else BULL}


def _norm_title(title):
    return re.sub(r'\s+', ' ', str(title or '').strip().lower())


def historical_surprise_std(title, store=None):
    """Sample standard deviation of past (actual - consensus) surprises in canonical units, or None if < SURPRISE_MIN_HISTORY."""
    want = _norm_title(title)
    if not want:
        return None

    rows = []
    if store is not None:
        entries = list(store.values()) if isinstance(store, dict) else list(store)
        rows.extend(entries)
    else:
        for path in (SURPRISE_STORE, CALENDAR_DIR / 'history.json'):
            try:
                raw = json.loads(path.read_text(encoding='utf-8'))
                entries = list(raw.values()) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                rows.extend(entries)
            except (OSError, ValueError):
                continue

    seen = set()
    surprises = []
    for row in rows:
        if not isinstance(row, dict) or _norm_title(row.get('title')) != want:
            continue
        day = str(row.get('date') or row.get('dateET') or '')[:10]
        dedupe_key = (day, want) if day else None
        if dedupe_key and dedupe_key in seen:
            continue
        a = accuracy.numeric(row.get('actual'))
        c = accuracy.numeric(row.get('consensus'))
        if not a or not c or a[1] != c[1]:
            continue
        if dedupe_key:
            seen.add(dedupe_key)
        surprises.append(a[0] - c[0])

    if len(surprises) < SURPRISE_MIN_HISTORY:
        return None
    mean = sum(surprises) / len(surprises)
    var = sum((x - mean) ** 2 for x in surprises) / (len(surprises) - 1)
    return math.sqrt(var)


def dead_zone_threshold(title, surprise_std=None, k=0.5):
    """Calibrated surprise dead-zone in canonical raw units: max(floor_raw, k * surprise_std)."""
    floor_raw = _floor_for(title)
    sigma = float(surprise_std) if surprise_std is not None and math.isfinite(float(surprise_std)) else 0.0
    return max(floor_raw, max(0.0, float(k)) * max(0.0, sigma))


def call(title, prediction, consensus, surprise_std=None, k=0.5):
    """The rule plus the lean of the estimate against the consensus, respecting the surprise dead-zone."""
    r = rule(title)
    if not r:
        return None
    p, c = accuracy.numeric(prediction), accuracy.numeric(consensus)
    if not p or not c or p[1] != c[1]:
        return {**r, 'lean': None, 'direction': None}
    diff = p[0] - c[0]
    dz = dead_zone_threshold(title, surprise_std=surprise_std, k=k)
    dz_display = round(dz / p[2], 6)
    if abs(diff) + 1e-9 < dz or (dz == 0.0 and math.isclose(p[0], c[0], rel_tol=1e-9, abs_tol=1e-12)):
        return {**r, 'lean': 'in line', 'direction': FLAT, 'deadZone': dz_display, 'withinDeadZone': True}
    above = diff > 0
    return {
        **r,
        'lean': 'above' if above else 'below',
        'direction': r['ifAbove'] if above else r['ifBelow'],
        'deadZone': dz_display,
        'withinDeadZone': False,
    }


def composite_bundle_call(items, composite_dead_zone=0.5):
    """One priority-weighted composite Gold call across simultaneous same-timestamp Tier-1 releases."""
    tier1_items = []
    for idx, item in enumerate(items or []):
        title = item.get('title', '')
        w = tier1_weight(title)
        if w > 0:
            eid = item.get('eventId') or item.get('id') or str(idx)
            tier1_items.append((w, idx, eid, item))

    if not tier1_items:
        fallback_id = (items[0].get('eventId') or items[0].get('id')) if items else None
        return {
            'direction': None,
            'lean': None,
            'compositeZ': None,
            'primaryEventId': fallback_id,
            'weights': {},
            'withinDeadZone': False,
        }

    # Highest-weight Tier-1 event is primary (stable tie-break on input order).
    _, _, primary_id, primary_item = max(tier1_items, key=lambda entry: (entry[0], -entry[1]))
    weights = {eid: w for w, _, eid, _ in tier1_items}

    weighted_sum = 0.0
    weight_total = 0.0
    for w, _, _eid, item in tier1_items:
        title = item.get('title', '')
        pred = item.get('prediction') if item.get('prediction') is not None else item.get('predictedValue')
        cons = item.get('consensus')
        p, c = accuracy.numeric(pred), accuracy.numeric(cons)
        if not p or not c or p[1] != c[1]:
            continue
        r = rule(title)
        if not r:
            continue
        sign_gold = 1.0 if r['ifAbove'] == BULL else -1.0
        sigma = item.get('surprise_std') if item.get('surprise_std') is not None else item.get('surpriseStd')
        scale = max(_floor_for(title), float(sigma) if sigma is not None and math.isfinite(float(sigma)) else 0.0)
        if scale <= 0.0:
            scale = abs(c[0]) * 0.1 if c[0] else 1.0
        z_gold_i = sign_gold * (p[0] - c[0]) / scale
        weighted_sum += w * z_gold_i
        weight_total += w

    primary_rule = rule(primary_item.get('title', '')) or {}
    if weight_total == 0.0:
        return {
            'direction': None,
            'lean': None,
            'compositeZ': None,
            'primaryEventId': primary_id,
            'weights': weights,
            'withinDeadZone': False,
            **primary_rule,
        }

    z_comp = weighted_sum / weight_total
    if z_comp + 1e-9 >= composite_dead_zone:
        direction, lean, within_dz = BULL, 'bullish', False
    elif z_comp - 1e-9 <= -composite_dead_zone:
        direction, lean, within_dz = BEAR, 'bearish', False
    else:
        direction, lean, within_dz = FLAT, 'in line', True

    return {
        'direction': direction,
        'lean': lean,
        'compositeZ': round(z_comp, 4),
        'primaryEventId': primary_id,
        'weights': weights,
        'withinDeadZone': within_dz,
        'compositeDeadZone': composite_dead_zone,
        **primary_rule,
    }


def _close_at(candles, moment):
    """Close of the last candle that finished at or before moment, if it finished within MAX_GAP of it."""
    best = None
    for candle in candles:
        end = datetime.fromisoformat(candle['time']) + CANDLE
        if end <= moment:
            best = (end, float(candle['close']))
    return best if best and moment - best[0] <= MAX_GAP else None


def move(candles, scheduled_at, window=WINDOW):
    """Gold % move from the release time to `window` later, or None when the candles do not cover it."""
    start = datetime.fromisoformat(scheduled_at)
    before, after = _close_at(candles, start), _close_at(candles, start + window)
    if not before or not after or after[0] <= before[0] or not before[1]:
        return None
    mins = int(window.total_seconds() // 60)
    return {
        'from': before[1],
        'to': after[1],
        'pct': round((after[1] / before[1] - 1) * 100, 4),
        'fromTime': before[0].isoformat(),
        'toTime': after[0].isoformat(),
        'window': f'{mins}m',
        'source': 'XAU/USD 15-minute candles (indicative)',
    }


def moves(candles, scheduled_at):
    """Compute both 15m and 60m XAU/USD post-release moves."""
    return {
        '15m': move(candles, scheduled_at, WINDOW_15M),
        '60m': move(candles, scheduled_at, WINDOW),
    }


def _gold_candles():
    from gold_feed import fetch_market
    return fetch_market('15m')['closedCandles']


def _is_bundle_sibling(key, row):
    if row.get('goldBasis') == 'bundle-sibling':
        return True
    primary = row.get('bundlePrimaryEventId')
    return bool(primary and primary != key)


def grade_gold(now=None, fetch=None):
    """Record 15m and 60m gold moves after each frozen release that carries a gold call.
    Skips sibling bundle rows (graded once on primary event) and throttles candle fetches per RETRY."""
    if not accuracy.LEDGER.exists():
        return 0
    now = now or datetime.now(timezone.utc)
    with accuracy.ledger() as data:
        due_15m = {}
        due_60m = {}
        for key, row in data['events'].items():
            if not row.get('goldDirection') or _is_bundle_sibling(key, row):
                continue
            sched_str = row.get('scheduledAt')
            if not sched_str:
                continue
            sched = datetime.fromisoformat(sched_str)
            if sched < now - MAX_AGE:
                continue
            if 'goldMove15m' not in row and sched <= now - WINDOW_15M - CANDLE:
                due_15m[key] = sched_str
            if 'goldMove' not in row and sched <= now - WINDOW - CANDLE:
                due_60m[key] = sched_str

    if not due_15m and not due_60m:
        return 0
    stamp = accuracy.LEDGER.with_name('gold-grade.json')
    try:
        if now - datetime.fromisoformat(json.loads(stamp.read_text())['attemptedAt']) < RETRY:
            return 0
    except (OSError, ValueError, KeyError):
        pass
    stamp.write_text(json.dumps({'attemptedAt': now.isoformat()}))
    try:
        candles = (fetch or _gold_candles)()
    except Exception:
        return 0

    graded = 0
    with accuracy.ledger() as data:
        all_keys = set(due_15m) | set(due_60m)
        for key in all_keys:
            row = data['events'].get(key)
            if not row:
                continue
            updated = False
            if key in due_15m and 'goldMove15m' not in row:
                res_15m = move(candles, due_15m[key], WINDOW_15M)
                if res_15m:
                    row['goldMove15m'] = res_15m
                    updated = True
            if key in due_60m and 'goldMove' not in row:
                res_60m = move(candles, due_60m[key], WINDOW)
                if res_60m:
                    row['goldMove'] = res_60m
                    updated = True
            if updated:
                graded += 1
    return graded
