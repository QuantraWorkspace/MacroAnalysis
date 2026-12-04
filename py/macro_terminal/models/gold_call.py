"""Gold call for a US release, conditional on the surprise, and the gold move it is graded against.

Gold reacts to the surprise against the consensus, not to the level of the print. A print above the
consensus usually lifts the dollar and real yields and pushes gold down; for the unemployment rate and
jobless claims a higher print is the weak-economy reading and usually lifts gold. So the call is a rule:
gold if above the consensus, gold if below it, by release type. The lean, and so the headline call,
comes from the AI estimate against the consensus. Supply data (oil, gas) and speeches get no rule.

Graded on indicative XAU/USD 15-minute candles: the close at the release time against the close
60 minutes later, recorded once in the accuracy ledger (accuracy.gold_hit scores it).
"""
from datetime import datetime, timedelta, timezone
import json
import math
import re

import accuracy

BULL, BEAR, FLAT = 'Bullish (Up)', 'Bearish (Down)', 'Neutral (Sideways)'
CANDLE = timedelta(minutes=15)
WINDOW = timedelta(minutes=60)
MAX_GAP = timedelta(minutes=30)   # candles further than this from the release or the window end are a market gap
MAX_AGE = timedelta(days=25)      # 15-minute candles reach back about a month
RETRY = timedelta(minutes=10)

# A higher print is the weaker-economy reading: dollar down, gold up.
INVERTED = r'unemployment rate|unemployment claims|jobless claims|continuing claims'
# No clean dollar read from the number.
NO_RULE = r'crude oil|natural gas|inventor|storage|auction|speaks|speech|minutes|press conference|statement|testif'


def rule(title):
    """{'ifAbove': ..., 'ifBelow': ...}, or None when the release has no clean dollar read."""
    t = (title or '').lower()
    if not t or re.search(NO_RULE, t):
        return None
    inverted = bool(re.search(INVERTED, t))
    return {'ifAbove': BULL if inverted else BEAR, 'ifBelow': BEAR if inverted else BULL}


def call(title, prediction, consensus):
    """The rule plus the lean of the estimate against the consensus; direction is None without a comparable pair."""
    r = rule(title)
    if not r:
        return None
    p, c = accuracy.numeric(prediction), accuracy.numeric(consensus)
    if not p or not c or p[1] != c[1]:
        return {**r, 'lean': None, 'direction': None}
    if math.isclose(p[0], c[0], rel_tol=1e-9, abs_tol=1e-12):
        return {**r, 'lean': 'in line', 'direction': FLAT}
    above = p[0] > c[0]
    return {**r, 'lean': 'above' if above else 'below', 'direction': r['ifAbove'] if above else r['ifBelow']}


def _close_at(candles, moment):
    """Close of the last candle that finished at or before moment, if it finished within MAX_GAP of it."""
    best = None
    for candle in candles:
        end = datetime.fromisoformat(candle['time']) + CANDLE
        if end <= moment:
            best = (end, float(candle['close']))
    return best if best and moment - best[0] <= MAX_GAP else None


def move(candles, scheduled_at):
    """Gold % move from the release time to WINDOW later, or None when the candles do not cover it."""
    start = datetime.fromisoformat(scheduled_at)
    before, after = _close_at(candles, start), _close_at(candles, start + WINDOW)
    if not before or not after or after[0] <= before[0] or not before[1]:
        return None
    return {'from': before[1], 'to': after[1], 'pct': round((after[1] / before[1] - 1) * 100, 4),
            'fromTime': before[0].isoformat(), 'toTime': after[0].isoformat(), 'window': '60m',
            'source': 'XAU/USD 15-minute candles (indicative)'}


def _gold_candles():
    from gold_feed import fetch_market
    return fetch_market('15m')['closedCandles']


def grade_gold(now=None, fetch=None):
    """Record the gold move after each frozen release that carries a gold call. Downloads candles only when a
    release is due (its 60-minute window has closed) and at most once per RETRY; returns how many were graded."""
    if not accuracy.LEDGER.exists():
        return 0
    now = now or datetime.now(timezone.utc)
    with accuracy.ledger() as data:
        due = {key: row['scheduledAt'] for key, row in data['events'].items()
               if row.get('goldDirection') and 'goldMove' not in row
               and now - MAX_AGE <= datetime.fromisoformat(row['scheduledAt']) <= now - WINDOW - CANDLE}
    if not due:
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
        for key, scheduled in due.items():
            result = move(candles, scheduled)
            if result and key in data['events'] and 'goldMove' not in data['events'][key]:
                data['events'][key]['goldMove'] = result
                graded += 1
    return graded
