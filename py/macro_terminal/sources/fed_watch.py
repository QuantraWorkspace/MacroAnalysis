"""FOMC meeting odds from CME 30-day fed funds futures settlements.

Follows the published CME FedWatch method: implied monthly EFFR = 100 - settlement,
meeting months are unblended by days before and after the decision, and later meetings
convolve two adjacent 25 bp outcomes. These are settlement-implied estimates, not live
CME FedWatch quotes and not a forecast.
"""
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
import json
import math

from config import CACHE_DIR
from http_util import http_get

CME_SETTLEMENTS = 'https://www.cmegroup.com/CmeWS/mvc/Settlements/Futures/Settlements/305/FUT?tradeDate={}'
SNAPSHOT = CACHE_DIR / 'fed-watch-settlements.json'
MONTHS = {name: i for i, name in enumerate('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(), 1)}
STEP = 0.25
NOTE = ('Settlement-implied odds from CME 30-day fed funds futures, using the published FedWatch method. '
        'Daily settlements, not live quotes. Estimates, not a forecast or investment advice.')


def parse_month(label):
    parts = str(label or '').strip().upper().split()
    if len(parts) != 2 or parts[0][:3] not in MONTHS:
        raise ValueError(f'Unexpected contract month: {label}')
    year = int(parts[1])
    if year < 100:
        year += 2000
    return year, MONTHS[parts[0][:3]]


def parse_settlements(payload):
    rows = payload.get('settlements') if isinstance(payload, dict) else payload
    out = {}
    for row in rows or []:
        try:
            price = float(str(row.get('settle', '')).replace(',', ''))
            month = parse_month(row.get('month'))
        except (TypeError, ValueError):
            continue
        if 50 < price < 110:
            out[month] = round(100.0 - price, 6)
    return out


def _ym(day):
    return day.year, day.month


def _shift(ym, months):
    year, month = ym
    month += months
    while month > 12:
        month -= 12
        year += 1
    while month < 1:
        month += 12
        year -= 1
    return year, month


def _days(ym):
    return monthrange(ym[0], ym[1])[1]


def _split(delta):
    steps = delta / STEP
    sign = 1 if steps >= 0 else -1
    mag = abs(steps)
    whole = math.floor(mag + 1e-12)
    frac = mag - whole
    if frac < 1e-9:
        return [(sign * whole, 1.0)]
    return [(sign * whole, 1.0 - frac), (sign * (whole + 1), frac)]


def _convolve(dist, outcomes):
    out = {}
    for base, p0 in dist.items():
        for step, p1 in outcomes:
            key = base + step
            out[key] = out.get(key, 0.0) + p0 * p1
    return out


def _range_label(lower, upper, steps):
    lo = round(lower + STEP * steps, 2)
    hi = round(upper + STEP * steps, 2)
    return f'{lo:.2f}%-{hi:.2f}%'


def _path(averages, meeting_days, asof):
    """Return {month: (start, end)} EFFR path using CME anchor months."""
    months = sorted(averages)
    if not months:
        return {}
    asof_ym = _ym(asof)
    meeting_months = set(meeting_days)
    search = _shift(asof_ym, 1)
    anchor = None
    while search <= months[-1]:
        if search in averages and search not in meeting_months:
            anchor = search
            break
        search = _shift(search, 1)
    if anchor is None:
        return {}

    start, end = {}, {}
    end[_shift(anchor, -1)] = averages[anchor]
    start[anchor] = averages[anchor]
    end[anchor] = averages[anchor]
    start[_shift(anchor, 1)] = averages[anchor]

    ym = _shift(anchor, -1)
    first = months[0]
    while ym >= first:
        if ym in meeting_days and ym in averages and ym in end:
            day = meeting_days[ym]
            n, d = day, _days(ym)
            m = d - n
            if n > 0 and m > 0:
                start[ym] = (d * averages[ym] - m * end[ym]) / n
                end[_shift(ym, -1)] = start[ym]
        elif ym in averages and ym not in start:
            start[ym] = averages[ym]
            end[ym] = averages[ym]
            end[_shift(ym, -1)] = averages[ym]
        ym = _shift(ym, -1)

    ym = _shift(anchor, 1)
    last = months[-1]
    while ym <= last:
        if ym not in start and _shift(ym, -1) in end:
            start[ym] = end[_shift(ym, -1)]
        if ym in meeting_days and ym in averages and ym in start:
            day = meeting_days[ym]
            n, d = day, _days(ym)
            m = d - n
            if m > 0:
                end[ym] = (d * averages[ym] - n * start[ym]) / m
                start[_shift(ym, 1)] = end[ym]
        elif ym in averages:
            start.setdefault(ym, averages[ym])
            end[ym] = averages[ym]
            start[_shift(ym, 1)] = averages[ym]
        ym = _shift(ym, 1)

    return {ym: (start[ym], end[ym]) for ym in meeting_days if ym in start and ym in end}


def price_meetings(averages, meetings, target_lower, target_upper, asof):
    if not averages:
        return dict(available=False, reason='CME fed funds settlements unavailable.')
    if target_lower is None or target_upper is None:
        return dict(available=False, reason='Target range unavailable.')
    asof_day = date.fromisoformat(str(asof)[:10])
    upcoming = []
    for item in meetings or []:
        try:
            day = date.fromisoformat(str(item['date'])[:10])
        except (KeyError, TypeError, ValueError):
            continue
        if day >= asof_day:
            upcoming.append((day, bool(item.get('sep'))))
    if not upcoming:
        return dict(available=False, reason='No upcoming FOMC meeting in the calendar.')

    meeting_days = {_ym(day): day.day for day, _sep in upcoming}
    path = _path(averages, meeting_days, asof_day)
    dist = {0: 1.0}
    rows = []
    for day, sep in upcoming:
        ym = _ym(day)
        if ym not in path:
            continue
        start, end = path[ym]
        outcomes = _split(end - start)
        dist = _convolve(dist, outcomes)
        ranges = []
        ease = hold = hike = 0.0
        for steps, prob in sorted(dist.items()):
            pct = round(100.0 * prob, 1)
            ranges.append(dict(range=_range_label(target_lower, target_upper, steps), steps=steps, probability=pct))
            if steps < 0:
                ease += prob
            elif steps > 0:
                hike += prob
            else:
                hold += prob
        move_outcomes = [dict(moveBp=int(round(step * 25)), probability=round(100.0 * p, 1)) for step, p in outcomes]
        rows.append(dict(
            date=day.isoformat(), sep=sep, start=round(start, 4), end=round(end, 4),
            changeBp=round((end - start) * 100, 1),
            ease=round(100.0 * ease, 1), hold=round(100.0 * hold, 1), hike=round(100.0 * hike, 1),
            outcomes=move_outcomes, ranges=ranges,
        ))
    if not rows:
        return dict(available=False, reason='Could not unblend a meeting month from the listed contracts.')
    return dict(available=True, next=rows[0], meetings=rows, target=dict(lower=target_lower, upper=target_upper), note=NOTE)


def _read_snapshot():
    try:
        cached = json.loads(SNAPSHOT.read_text())
    except (OSError, ValueError):
        return None
    averages = {tuple(map(int, key.split('-'))): value for key, value in (cached.get('averages') or {}).items()}
    return dict(cached, averages=averages) if averages else None


def _write_snapshot(trade_date, averages):
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(tradeDate=trade_date, averages={f'{y}-{m}': v for (y, m), v in averages.items()},
                   savedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    tmp = SNAPSHOT.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload))
    tmp.replace(SNAPSHOT)


def fetch_settlements(today=None, get=None):
    getter = get or (lambda url: http_get(url, timeout=20, headers={'Accept': 'application/json'}))
    today = today or date.today()
    last_error = 'CME fed funds settlements unavailable.'
    for offset in range(0, 10):
        day = today - timedelta(days=offset)
        url = CME_SETTLEMENTS.format(day.strftime('%m/%d/%Y'))
        try:
            payload = json.loads(getter(url))
        except Exception as error:  # noqa: BLE001
            last_error = f'CME settlements unavailable ({type(error).__name__}).'
            continue
        averages = parse_settlements(payload)
        if averages:
            trade_date = payload.get('tradeDate') or day.strftime('%m/%d/%Y')
            _write_snapshot(trade_date, averages)
            return dict(tradeDate=trade_date, averages=averages, stale=False)
    cached = _read_snapshot()
    if cached:
        cached['stale'] = True
        cached['reason'] = last_error
        return cached
    raise ValueError(last_error)


def build(schedule, policy, today=None, get=None):
    today = today or date.today()
    if not policy or not policy.get('available'):
        return dict(available=False, reason='Target range unavailable.')
    try:
        fetched = fetch_settlements(today, get=get)
    except ValueError as error:
        return dict(available=False, reason=str(error))
    priced = price_meetings(fetched['averages'], schedule, policy.get('lower'), policy.get('upper'), today.isoformat())
    priced.update(tradeDate=fetched.get('tradeDate'), stale=bool(fetched.get('stale')), source=CME_SETTLEMENTS.split('?')[0])
    if fetched.get('stale'):
        priced['note'] = f"{NOTE} Last good settlement snapshot kept because the live CME download failed."
    return priced
