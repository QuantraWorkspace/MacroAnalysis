"""Everything about the US Federal Reserve on one page, from free official sources.

  policy       target range (DFEDTARU/DFEDTARL), effective rate (DFF), interest on reserves (IORB), last change
  meetings     FOMC decision days and which publish projections (federalreserve.gov FOMC calendar)
  pricing      Treasury bill and note yields minus the effective rate: a rough market read of the rate path
               (it includes term premium; it is not CME FedWatch)
  fedwatch     FOMC meeting cut/hold/hike odds from CME fed funds futures settlements
  mandate      core and headline PCE inflation against the 2% target; unemployment against CBO's natural rate (NROU);
               inflation expectations (5y5y breakeven, Michigan 1-year)
  rules        Taylor (1993) and balanced-approach rules, each with every input shown
  projections  latest FOMC Summary of Economic Projections medians (FRED)
  balance      balance sheet, holdings, reserves, reverse repo, Treasury General Account
  news         policy releases and speeches (federalreserve.gov RSS); upcoming Fed events from the saved calendar
  gold         gold on past FOMC decision days (event reaction history)

Every number carries its FRED series ID. A source that fails leaves its section unavailable; the rest still loads.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import re
import sys

from config import FED_PRESS_URL, FED_SPEECHES_URL, FED_TTL_H, FOMC_URL, FRED_SERIES_URL, LIQUIDITY_SERIES

SERIES = dict(
    upper='DFEDTARU', lower='DFEDTARL', effr='DFF', iorb='IORB',
    t3m='DTB3', t6m='DTB6', t1y='DGS1', t2y='DGS2',
    core_pce='PCEPILFE', pce='PCEPI', unrate='UNRATE', nrou='NROU', be5y5y='T5YIFR', mich='MICH',
    sep_rate='FEDTARMD', sep_rate_lr='FEDTARMDLR', sep_pce='PCECTPIMD', sep_core='JCXFEMD', sep_unrate='UNRATEMD', sep_gdp='GDPC1MD',
    treasuries='TREAST', mbs='WSHOMCB', reserves='WRESBAL', **LIQUIDITY_SERIES,   # assets, tga, rrp
)
# Balance-sheet series to $bn: FRED publishes some in millions.
TO_BN = dict(assets=1e-3, treasuries=1e-3, mbs=1e-3, reserves=1e-3, rrp=1, tga=1e-3)
POLICY_RELEASE = re.compile(r'FOMC|Federal Open Market|monetary policy|minutes|discount rate|implementation note|balance sheet', re.I)
FED_EVENT = re.compile(r'\bFOMC\b|\bFed\b|Powell|Federal Funds', re.I)
INFLATION_TARGET = 2.0
DEFAULT_R_STAR = 0.5   # real neutral rate when the FOMC longer-run median is unavailable


def url(series_id):
    return FRED_SERIES_URL.format(series_id)


def latest(rows):
    return rows[-1] if rows else (None, None)


def value_on(rows, day):
    """Last value on or before day."""
    out = None
    for d, v in rows:
        if d > day:
            break
        out = v
    return out


def last_change(rows):
    """Date and size (percentage points) of the most recent change in a step series, e.g. the target range."""
    for (d0, v0), (d1, v1) in zip(reversed(rows[:-1]), reversed(rows[1:])):
        if v1 != v0:
            return {'date': d1, 'change': round(v1 - v0, 4), 'from': v0, 'to': v1}
    return None


def change_over(rows, days):
    if not rows:
        return None
    then = value_on(rows, (date.fromisoformat(rows[-1][0]) - timedelta(days=days)).isoformat())
    return None if then is None else rows[-1][1] - then


def yoy(rows):
    """Year-over-year % change of a monthly index: [(date, %)]."""
    by_date = dict(rows)
    out = []
    for d, v in rows:
        prior = by_date.get(f'{int(d[:4]) - 1}{d[4:]}')
        if prior:
            out.append((d, round((v / prior - 1) * 100, 3)))
    return out


def annualised(rows, months):
    if len(rows) <= months or not rows[-1 - months][1]:
        return None
    return round(((rows[-1][1] / rows[-1 - months][1]) ** (12 / months) - 1) * 100, 3)


def monthly_last(rows, start):
    """Last observation in each month from start: for history charts."""
    out = {}
    for d, v in rows:
        if d >= start:
            out[d[:7]] = (d, v)
    return [out[m] for m in sorted(out)]


def policy(s):
    upper, lower, effr, iorb = (s.get(k, []) for k in ('upper', 'lower', 'effr', 'iorb'))
    if not upper or not lower:
        return {'available': False, 'reason': 'Target range unavailable from FRED.'}
    (d, hi), (_, lo) = latest(upper), latest(lower)
    start = (date.fromisoformat(d) - timedelta(days=3650)).isoformat()
    return {'available': True, 'date': d, 'upper': hi, 'lower': lo, 'mid': round((hi + lo) / 2, 4),
            'effr': latest(effr)[1], 'effrDate': latest(effr)[0], 'iorb': latest(iorb)[1],
            'lastChange': last_change(upper),
            'history': {'upper': monthly_last(upper, start), 'lower': monthly_last(lower, start), 'effr': monthly_last(effr, start)},
            'sources': {k: url(SERIES[k]) for k in ('upper', 'lower', 'effr', 'iorb')}}


def pricing(s):
    effr = latest(s.get('effr', []))
    if effr[1] is None:
        return {'available': False, 'reason': 'Effective federal funds rate unavailable.'}
    tenors = []
    for key, label in (('t3m', '3-month bill'), ('t6m', '6-month bill'), ('t1y', '1-year note'), ('t2y', '2-year note')):
        d, v = latest(s.get(key, []))
        if v is not None:
            tenors.append({'id': SERIES[key], 'label': label, 'date': d, 'yield': v, 'spreadBp': round((v - effr[1]) * 100),
                           'url': url(SERIES[key])})
    one_year = next((t for t in tenors if t['id'] == 'DGS1'), None)
    return {'available': bool(tenors), 'effr': effr[1], 'tenors': tenors,
            'implied12mBp': one_year['spreadBp'] if one_year else None,
            'implied12mCuts': round(-one_year['spreadBp'] / 25, 1) if one_year else None,
            'note': 'Yield minus the effective rate. Bills and notes also carry term premium and supply effects, so this is a rough read of the expected path, not a futures-implied probability.'}


def mandate(s, today):
    core, head = yoy(s.get('core_pce', [])), yoy(s.get('pce', []))
    unrate = s.get('unrate', [])
    nrou = [(d, v) for d, v in s.get('nrou', []) if d <= today]
    out = {'target': INFLATION_TARGET}
    if core:
        out['corePce'] = {'date': core[-1][0], 'yoy': core[-1][1], 'annualised3m': annualised(s['core_pce'], 3),
                          'annualised6m': annualised(s['core_pce'], 6), 'gap': round(core[-1][1] - INFLATION_TARGET, 3),
                          'spark': [v for _, v in core[-36:]], 'url': url(SERIES['core_pce'])}
    if head:
        out['pce'] = {'date': head[-1][0], 'yoy': head[-1][1], 'spark': [v for _, v in head[-36:]], 'url': url(SERIES['pce'])}
    if unrate:
        natural = latest(nrou)[1]
        out['unemployment'] = {'date': unrate[-1][0], 'rate': unrate[-1][1], 'natural': natural,
                               'gap': None if natural is None else round(unrate[-1][1] - natural, 3),
                               'change12m': change_over(unrate, 365), 'spark': [v for _, v in unrate[-36:]],
                               'url': url(SERIES['unrate']), 'naturalUrl': url(SERIES['nrou'])}
    expectations = []
    for key, label in (('be5y5y', '5-year, 5-year forward breakeven'), ('mich', 'Michigan 1-year expected inflation')):
        d, v = latest(s.get(key, []))
        if v is not None:
            expectations.append({'id': SERIES[key], 'label': label, 'date': d, 'value': v,
                                 'change1m': change_over(s[key], 30), 'url': url(SERIES[key])})
    out['expectations'] = expectations
    out['available'] = bool(core or unrate)
    return out


def rules(s, today, policy_now):
    """Taylor (1993): r* + pi + 0.5(pi - 2) + 0.5 x output gap; balanced approach: output gap weight 1.
    The output gap comes from the unemployment gap by Okun's law (gap = 2 x (natural - actual))."""
    core = yoy(s.get('core_pce', []))
    unrate = latest(s.get('unrate', []))[1]
    natural = latest([(d, v) for d, v in s.get('nrou', []) if d <= today])[1]
    if not core or unrate is None or natural is None:
        return {'available': False, 'reason': 'Core PCE, unemployment or the natural rate is unavailable.'}
    longer_run = latest(s.get('sep_rate_lr', []))[1]
    r_star = round(longer_run - INFLATION_TARGET, 3) if longer_run is not None else DEFAULT_R_STAR
    pi = core[-1][1]
    output_gap = 2 * (natural - unrate)
    base = r_star + pi + 0.5 * (pi - INFLATION_TARGET)
    mid = policy_now.get('mid') if policy_now.get('available') else None
    def rule(name, weight):
        value = round(base + weight * output_gap, 2)
        return {'name': name, 'outputGapWeight': weight, 'value': value, 'floored': max(value, 0.0),
                'vsPolicyBp': None if mid is None else round((value - mid) * 100)}
    return {'available': True, 'rules': [rule('Taylor (1993)', 0.5), rule('Balanced approach', 1.0)],
            'inputs': {'rStar': r_star, 'rStarSource': 'FOMC longer-run median minus 2%' if longer_run is not None else f'default {DEFAULT_R_STAR}%',
                       'inflation': pi, 'inflationDate': core[-1][0], 'unemployment': unrate, 'natural': natural,
                       'outputGap': round(output_gap, 3), 'policyMid': mid},
            'note': 'Rules of thumb the Fed publishes in its Monetary Policy Report, not a forecast of FOMC decisions.'}


def projections(s, today):
    rows = []
    for key, label in (('sep_rate', 'Federal funds rate'), ('sep_core', 'Core PCE inflation'), ('sep_pce', 'PCE inflation'),
                       ('sep_unrate', 'Unemployment rate'), ('sep_gdp', 'Real GDP growth')):
        series = s.get(key, [])
        if series:
            years = {d[:4]: v for d, v in series if d[:4] >= str(int(today[:4]) - 1)}
            rows.append({'id': SERIES[key], 'label': label, 'years': years, 'url': url(SERIES[key])})
    longer = latest(s.get('sep_rate_lr', []))
    return {'available': bool(rows), 'rows': rows, 'longerRun': longer[1], 'longerRunUrl': url(SERIES['sep_rate_lr']),
            'years': sorted({y for r in rows for y in r['years']}),
            'note': 'Medians from the latest FOMC Summary of Economic Projections, by calendar year (Q4 values).'}


def balance(s):
    items = []
    for key, label in (('assets', 'Total assets'), ('treasuries', 'Treasury securities'), ('mbs', 'Mortgage-backed securities'),
                       ('reserves', 'Bank reserves'), ('rrp', 'Overnight reverse repo'), ('tga', 'Treasury General Account')):
        raw = s.get(key, [])
        if not raw:
            continue
        rows = [(d, v * TO_BN[key]) for d, v in raw]
        peak = max(rows, key=lambda r: r[1])
        weekly = rows if key != 'rrp' else rows[::5]
        items.append({'id': SERIES[key], 'label': label, 'date': rows[-1][0], 'valueBn': round(rows[-1][1], 1),
                      'change13wBn': None if change_over(rows, 91) is None else round(change_over(rows, 91), 1),
                      'change52wBn': None if change_over(rows, 365) is None else round(change_over(rows, 365), 1),
                      'peakBn': round(peak[1], 1), 'peakDate': peak[0], 'spark': [round(v, 1) for _, v in weekly[-156:]],
                      'url': url(SERIES[key])})
    return {'available': bool(items), 'items': items, 'note': 'US$ billions. Weekly (reverse repo daily, sampled weekly).'}


def meetings(schedule, today):
    if not schedule:
        return {'available': False, 'reason': 'FOMC calendar unavailable.'}
    upcoming = [m for m in schedule if m['date'] >= today]
    past = [m for m in schedule if m['date'] < today]
    nxt = upcoming[0] if upcoming else None
    return {'available': True, 'next': nxt, 'daysToNext': (date.fromisoformat(nxt['date']) - date.fromisoformat(today)).days if nxt else None,
            'upcoming': upcoming[:6], 'last': past[-1] if past else None, 'source': FOMC_URL,
            'note': 'Decision day of each scheduled meeting; the statement is released at 2:00 pm New York time. Projections (dot plot) come with marked meetings.'}


def news(press, speeches, calendar_events, now):
    policy_items = [i for i in press if POLICY_RELEASE.search(i['title'])][:8]
    upcoming = sorted((e for e in calendar_events if e.get('currency') == 'USD' and FED_EVENT.search(e.get('title', ''))
                       and (e.get('date') or '') >= now), key=lambda e: e['date'])[:8]
    return {'available': bool(policy_items or speeches or upcoming), 'releases': policy_items, 'speeches': speeches[:8],
            'upcoming': [{k: e.get(k) for k in ('title', 'date', 'impact', 'consensus', 'previous')} for e in upcoming],
            'sources': {'releases': FED_PRESS_URL, 'speeches': FED_SPEECHES_URL}}


def gold_on_fomc(reactions):
    fomc = (reactions or {}).get('kinds', {}).get('fomc')
    if not fomc:
        return {'available': False, 'reason': 'Event reaction history unavailable.'}
    return {'available': True, **fomc, 'note': (reactions or {}).get('note')}


def fed_macro_context(series_rows, cutoff=None):
    """Pure macro/policy context from {key_or_fred_id: [[date, value], ...]}, strictly filtered <= cutoff."""
    import math
    cutoff_day = (cutoff.isoformat() if hasattr(cutoff, 'isoformat') else str(cutoff or date.today().isoformat()))[:10]
    fred_to_key = {fred_id: key for key, fred_id in SERIES.items()}

    filtered = {}
    for raw_key, rows in (series_rows or {}).items():
        if not rows:
            continue
        key = raw_key if raw_key in SERIES else fred_to_key.get(raw_key)
        if not key:
            continue
        cleaned = []
        for row in rows:
            if not row or len(row) < 2 or row[0] is None or row[1] is None:
                continue
            day = str(row[0])[:10]
            if day > cutoff_day:
                continue
            try:
                val = float(row[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(val):
                cleaned.append((day, val))
        cleaned.sort(key=lambda item: item[0])
        if cleaned:
            # Prefer explicit short key if both short key and FRED ID were supplied.
            if raw_key in SERIES or key not in filtered:
                filtered[key] = cleaned

    pol = policy(filtered)
    policy_out = {k: v for k, v in pol.items() if k not in ('history', 'sources')}

    pr = pricing(filtered)
    by_tenor = {t['id']: t for t in pr.get('tenors', [])}
    effr_val = pr.get('effr')
    t3m_y = by_tenor.get('DTB3', {}).get('yield')
    t2y_y = by_tenor.get('DGS2', {}).get('yield')
    pricing_out = {
        'available': pr.get('available', False),
        'effr': effr_val,
        'tenors': [{k: v for k, v in t.items() if k != 'url'} for t in pr.get('tenors', [])],
        'spread3mBp': by_tenor.get('DTB3', {}).get('spreadBp'),
        'spread2yBp': by_tenor.get('DGS2', {}).get('spreadBp'),
        'spread3m': round(t3m_y - effr_val, 4) if (t3m_y is not None and effr_val is not None) else None,
        'spread2y': round(t2y_y - effr_val, 4) if (t2y_y is not None and effr_val is not None) else None,
        'implied12mBp': pr.get('implied12mBp'),
        'implied12mCuts': pr.get('implied12mCuts'),
    }
    if not pricing_out['available'] and pr.get('reason'):
        pricing_out['reason'] = pr['reason']

    sep_rows = filtered.get('sep_rate', [])
    sep_lr_rows = filtered.get('sep_rate_lr', [])
    sep_out = {
        'available': bool(sep_rows or sep_lr_rows),
        'median': latest(sep_rows)[1],
        'medianDate': latest(sep_rows)[0],
        'longerRun': latest(sep_lr_rows)[1],
        'longerRunDate': latest(sep_lr_rows)[0],
        'years': {d[:4]: v for d, v in sep_rows},
    }

    mand = mandate(filtered, cutoff_day)
    mandate_out = {'target': mand['target'], 'available': mand['available']}
    if 'corePce' in mand:
        mandate_out['corePce'] = {k: v for k, v in mand['corePce'].items() if k not in ('spark', 'url')}
    if 'pce' in mand:
        mandate_out['pce'] = {k: v for k, v in mand['pce'].items() if k not in ('spark', 'url')}
    if 'unemployment' in mand:
        mandate_out['unemployment'] = {k: v for k, v in mand['unemployment'].items() if k not in ('spark', 'url', 'naturalUrl')}
    mandate_out['expectations'] = [{k: v for k, v in e.items() if k != 'url'} for e in mand.get('expectations', [])]

    rls = rules(filtered, cutoff_day, pol)
    rules_out = {k: v for k, v in rls.items() if k != 'note'}
    if rls.get('available') and len(rls.get('rules', [])) >= 2:
        rules_out['taylorRate'] = rls['rules'][0]['value']
        rules_out['balancedRate'] = rls['rules'][1]['value']

    return {
        'available': bool(policy_out.get('available') or pricing_out.get('available')
                          or mandate_out.get('available') or rules_out.get('available') or sep_out['available']),
        'cutoff': cutoff_day,
        'policy': policy_out,
        'pricing': pricing_out,
        'sep': sep_out,
        'mandate': mandate_out,
        'rules': rules_out,
    }


def build(s, schedule, press, speeches, calendar_events, reactions, now=None):
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    p = policy(s)
    return {'generatedAt': now.isoformat(timespec='seconds'), 'policy': p, 'meetings': meetings(schedule, today),
            'pricing': pricing(s), 'mandate': mandate(s, today), 'rules': rules(s, today, p),
            'projections': projections(s, today), 'balance': balance(s),
            'news': news(press, speeches, calendar_events, now.isoformat()), 'gold': gold_on_fomc(reactions),
            'missing': sorted(SERIES[k] for k in SERIES if not s.get(k))}


def _fred(key):
    from series_util import fred_rows
    try:
        rows, offline = fred_rows(SERIES[key])
        return key, rows, offline
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) else 'Source unavailable.'
        return key, [], dict(offline=True, offlineReason=reason)


def _rss(feed_url, name):
    from fx_scorecards import _get
    from news import parse_feed
    try:
        return parse_feed(_get(feed_url, timeout=15), {'id': 'fed', 'name': name})
    except Exception:
        return []


def _reactions():
    from feed_cache import load, with_cache
    cached = load('event-reactions')
    if cached:
        return cached['payload']
    try:
        from event_reaction import fetch_all
        return with_cache('event-reactions', fetch_all)[0]
    except Exception:
        return None


def fetch():
    from event_parsing import parse_fomc_meetings
    from fx_scorecards import _get
    from calendar_events import read_json
    from config import CALENDAR_DIR
    # Import what the workers use before they start: the scripts/ shims swap themselves in sys.modules, and a
    # first import racing across threads can see a half-loaded module.
    import news, series_util  # noqa: F401
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(_fred, SERIES))
        press, speeches = pool.submit(_rss, FED_PRESS_URL, 'Federal Reserve'), pool.submit(_rss, FED_SPEECHES_URL, 'Federal Reserve speeches')
        try:
            schedule = parse_fomc_meetings(_get(FOMC_URL, timeout=20))
        except Exception:
            schedule = []
        press, speeches = press.result(), speeches.result()
    today = date.today().isoformat()
    series = {k: [(d, v) for d, v in rows if d <= today or k == 'nrou' or k.startswith('sep_')] for k, rows, _off in fetched}
    offline_policy = [SERIES[k] for k, rows, off in fetched if k in ('upper', 'lower', 'effr', 'iorb') and (off or not rows)]
    if offline_policy:
        raise ValueError('Fed policy series unavailable from a live download: ' + ', '.join(offline_policy))
    if not any(series.values()):
        raise ValueError('FRED is unavailable; no Fed data could be downloaded.')
    calendar_events = (read_json(CALENDAR_DIR / 'calendar.json') or {}).get('events', [])
    payload = build(series, schedule, press, speeches, calendar_events, _reactions())
    try:
        from fed_watch import build as build_fedwatch
        payload['fedwatch'] = build_fedwatch(schedule, payload['policy'])
    except Exception:
        payload['fedwatch'] = dict(available=False, reason='Meeting odds unavailable.')
    offline_ids = sorted(SERIES[k] for k, rows, off in fetched if off)
    if offline_ids:
        payload.update(offline=True, offlineSeries=offline_ids, offlineReason='Some FRED series came from cache.')
    return payload


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    # Web mode (MACRO_WEB_MODE) never blocks on a full FRED crawl — see cached_or_fetch.
    print(json.dumps(cached_or_fetch('fed', fetch, FED_TTL_H, '--refresh' in sys.argv), allow_nan=False))
