"""Historical gold and USD reactions on past release days of the same US event.

Free, keyless sources only:
  * gold daily closes: XAUS chart proxy (same feed as the gold chart)
  * USD: FRED DTWEXBGS (broad trade-weighted dollar, daily)
  * FOMC decision dates: federalreserve.gov FOMC calendar page
Past release dates come from (a) events this app has observed in the calendar feed and
(b) documented schedule rules for events with a fixed rule, labelled as rule-derived.
Daily closes include all other news that day; this is descriptive, not causal.
"""
from datetime import date, datetime, timedelta, timezone
import calendar as cal
import json
import re
import sys
from urllib.request import Request, urlopen

KINDS = [
    ('nfp', 'Nonfarm payrolls', r'non-?farm (employment change|payrolls)'),
    ('core_pce', 'Core PCE', r'core pce'),
    ('cpi', 'CPI', r'\bcpi\b'),
    ('fomc', 'FOMC decision', r'fomc statement|federal funds rate'),
    ('gdp', 'GDP', r'\bgdp\b'),
    ('ism_services', 'ISM services PMI', r'ism services'),
    ('ism', 'ISM manufacturing PMI', r'ism manufacturing'),
    ('retail', 'Retail sales', r'retail sales'),
    ('claims', 'Jobless claims', r'unemployment claims|jobless claims'),
]
RULES = {
    'nfp': 'BLS Employment Situation is usually released on the first Friday of the month (approximate rule).',
    'claims': 'Weekly claims are released every Thursday (holiday shifts not modelled).',
    'ism': 'ISM manufacturing is released on the first business day of the month.',
    'fomc': 'Decision days from the Federal Reserve FOMC calendar page.',
}
FOMC_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
MONTHS = {m: i for i, m in enumerate(cal.month_name) if m}


def kind_of(title):
    t = (title or '').lower()
    for key, _label, pattern in KINDS:
        if re.search(pattern, t):
            return key
    return None


def label_of(kind):
    return next((label for key, label, _ in KINDS if key == kind), kind)


def parse_fomc(html):
    """Decision (second) day of each scheduled FOMC meeting, by year section."""
    out = []
    sections = re.split(r'(\d{4}) FOMC Meetings', html)
    for i in range(1, len(sections) - 1, 2):
        year = int(sections[i])
        for month, days in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', sections[i + 1], re.S):
            spans_months = '/' in month
            month = month.split('/')[-1].strip()
            month = {'Apr': 'April', 'Oct': 'October', 'Jan': 'January', 'Feb': 'February', 'Mar': 'March', 'May': 'May', 'Jun': 'June', 'Jul': 'July', 'Aug': 'August', 'Sep': 'September', 'Nov': 'November', 'Dec': 'December'}.get(month, month)
            if month not in MONTHS:
                continue
            last = re.findall(r'\d+', days)
            if not last:
                continue
            day = int(last[-1])
            month_no = MONTHS[month]
            if not spans_months and '-' in days and int(last[0]) > day:   # meeting spans a month end, e.g. "30-1"
                month_no = month_no % 12 + 1
            try:
                out.append(date(year, month_no, day).isoformat())
            except ValueError:
                continue
    return sorted(set(out))


def rule_dates(kind, start, end):
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    out = []
    if kind == 'claims':
        d = start + timedelta(days=(3 - start.weekday()) % 7)
        while d <= end:
            out.append(d.isoformat())
            d += timedelta(days=7)
        return out
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        first = date(y, m, 1)
        if kind == 'nfp':
            d = first + timedelta(days=(4 - first.weekday()) % 7)
        elif kind == 'ism':
            d = first
            while d.weekday() >= 5:
                d += timedelta(days=1)
        else:
            return []
        if start <= d <= end:
            out.append(d.isoformat())
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def daily_moves(rows):
    """Percent change of each close vs the previous available close."""
    rows = sorted(rows)
    return {d: (v / p - 1) * 100 for (pd, p), (d, v) in zip(rows, rows[1:]) if p}


def parse_number(text):
    m = re.search(r'-?\d+(\.\d+)?', str(text or '').replace(',', ''))
    if not m:
        return None
    value = float(m.group(0))
    scale = {'K': 1e3, 'M': 1e6, 'B': 1e9}.get(str(text).strip()[-1:].upper(), 1)
    return value * scale


def surprise_sign(row):
    a, c = parse_number(row.get('actual')), parse_number(row.get('consensus'))
    if a is None or c is None or a == c:
        return 0 if a is not None and c is not None else None
    return 1 if a > c else -1


def reaction_stats(dates, moves, surprises=None, usd_up_on_hot=True):
    """Average absolute move on release days vs all days, share of up days, and hit rate.

    surprises: {date: +1 hot / -1 cold}. A 'hit' for USD is moving with the surprise sign
    (for claims a hot print is USD-negative, so pass usd_up_on_hot=False).
    """
    days = [d for d in dates if d in moves]
    all_abs = [abs(v) for v in moves.values()]
    result = dict(n=len(days), avgAbsMove=None, baselineAvgAbsMove=None, upShare=None,
                  surpriseN=0, surpriseHits=0, surpriseHitRate=None)
    if all_abs:
        result['baselineAvgAbsMove'] = round(sum(all_abs) / len(all_abs), 3)
    if days:
        result['avgAbsMove'] = round(sum(abs(moves[d]) for d in days) / len(days), 3)
        result['upShare'] = round(sum(1 for d in days if moves[d] > 0) / len(days), 3)
    if surprises:
        graded = [(d, s) for d, s in surprises.items() if s and d in moves and moves[d] != 0]
        sign = 1 if usd_up_on_hot else -1
        hits = sum(1 for d, s in graded if (moves[d] > 0) == (s * sign > 0))
        result.update(surpriseN=len(graded), surpriseHits=hits,
                      surpriseHitRate=round(hits / len(graded), 3) if graded else None)
    return result


def build(gold_rows, usd_rows, fomc_dates, history, today=None):
    today = today or date.today()
    gold, usd = daily_moves(gold_rows), daily_moves(usd_rows)
    start = min([d for d, _ in gold_rows] or [today.isoformat()])
    observed = {}
    for row in (history or {}).values():
        k = kind_of(row.get('title'))
        if k and row.get('dateET'):
            observed.setdefault(k, {})[row['dateET']] = surprise_sign(row)
    out = {}
    for key, label, _ in KINDS:
        rule = fomc_dates if key == 'fomc' else rule_dates(key, start, today.isoformat())
        rule = [d for d in rule if start <= d <= today.isoformat()]
        seen = observed.get(key, {})
        dates = sorted(set(rule) | set(seen))
        surprises = {d: s for d, s in seen.items() if s is not None}
        hot_usd = key != 'claims'
        out[key] = dict(
            kind=key, label=label,
            dateSource='rule' if rule and not seen else 'observed' if seen and not rule else 'rule+observed' if seen else 'none',
            rule=RULES.get(key), dates=len(dates), lastDates=dates[-6:],
            gold=reaction_stats(dates, gold, surprises, usd_up_on_hot=not hot_usd),
            usd=reaction_stats(dates, usd, surprises, usd_up_on_hot=hot_usd),
        )
    return dict(kinds=out, generatedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                goldFrom=start, note='Close-to-close daily moves on release days vs all days. Other news on the same day is included; descriptive only.')


def _get(url, timeout=20):
    with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0 (Kairos Macro Terminal)'}), timeout=timeout) as r:
        return r.read(6_000_000).decode('utf-8-sig')


def fetch_all():
    raw = json.loads(_get('https://xaus.com/api/v1/chart?symbol=xau&interval=1d&range=5y'))
    gold = [(datetime.fromtimestamp(p['t'], timezone.utc).date().isoformat(), float(p['c']))
            for p in raw.get('points', []) if p.get('c') is not None]
    if len(gold) < 200:
        raise ValueError('Gold daily history unavailable.')
    from live_data import parse_fred
    usd = parse_fred(_get('https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTWEXBGS'), 'DTWEXBGS')
    usd = [r for r in usd if r[0] >= gold[0][0]]
    fomc = parse_fomc(_get(FOMC_URL))
    if not fomc:
        raise ValueError('FOMC calendar could not be parsed.')
    from economic_calendar import CACHE, read_json
    history = read_json(CACHE / 'history.json') or {}
    return build(gold, usd, fomc, history)


if __name__ == '__main__':
    try:
        from feed_cache import load, with_cache
        cached = load('event-reactions')
        fresh = cached and (datetime.now(timezone.utc) - datetime.fromisoformat(cached['savedAt'])).total_seconds() < 12 * 3600
        if fresh:
            payload, offline = cached['payload'], None
        else:
            payload, offline = with_cache('event-reactions', fetch_all)
        print(json.dumps({**payload, **(offline or {})}, allow_nan=False))
    except Exception as error:
        print(json.dumps({'error': str(error) if isinstance(error, ValueError) else 'Event reaction data unavailable.'}))
