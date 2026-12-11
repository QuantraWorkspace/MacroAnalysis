"""Gold monthly bias v2 candidates, judged only out of sample against v1 and buy-and-hold.

Candidates (config.GOLD_V2_CANDIDATES):
  V2_COMPOSITE_LS   long/short on the equal-weight composite below; only the threshold is tuned, walk-forward.
  MOM_LF            long gold if its 12-month return to last month-end is > 0, else cash. Parameter-free.
  TREND_or_RYUSD_LF long if last month-end close > its 10-month average, OR the 10y real yield and the broad dollar
                    both fell over last month (published data only; dollar lagged 8 days). Parameter-free.
The composite:

Features (config.GOLD_V2_FEATURES) carry fixed economic signs; there are no fitted weights. For month M each feature
uses data published before M-01 (publication lag per series), is z-scored against its own earlier values only
(expanding window, >= GOLD_V2_Z_MIN_MONTHS), clipped, and signed. Composite = mean of available signed z-scores.
The only tuned parameter is the trading threshold, chosen on the trailing train window inside the walk-forward.
Ship rule: v2 becomes the live bias only if its out-of-sample deflated Sharpe beats v1 AND it beats buy-and-hold on
Sharpe or max drawdown; otherwise v1 stays live and v2 is experimental.
"""
from datetime import date, datetime, timedelta, timezone
import json
from statistics import fmean, stdev
import sys

from config import (BACKTEST_COST_BPS_PER_SIDE, BACKTEST_START_MONTH, BACKTEST_TEST_MONTHS, BACKTEST_TRAIN_MONTHS, COT_MARKETS, COT_URL,
                    GOLD_MOM_MONTHS, GOLD_TREND_MONTHS, GOLD_V2_CANDIDATES, GOLD_V2_COT_HISTORY_START, GOLD_V2_FEATURES, GOLD_V2_THRESHOLD_GRID, GOLD_V2_TTL_H,
                    GOLD_V2_UNAVAILABLE, GOLD_V2_Z_CLIP, GOLD_V2_Z_MIN_MONTHS, live_model_paths)
from series_registry import BROAD_USD, FED_ASSETS, GOLD_V2_INPUTS, NET_LIQUIDITY_INPUTS, REAL_YIELD_10Y, REVERSE_REPO, TGA


def month_start(m):
    return date(int(m[:4]), int(m[5:7]), 1)


def asof(rows, day):
    """Last (date, value) with date <= day; rows sorted."""
    lo, hi = 0, len(rows)
    while lo < hi:
        mid = (lo + hi) // 2
        if rows[mid][0] <= day:
            lo = mid + 1
        else:
            hi = mid
    return rows[lo - 1][1] if lo else None


def feature_value(f, rows, m):
    """Raw feature for month m using only observations dated <= (m-01 - 1 day - lag)."""
    cut = month_start(m) - timedelta(days=1 + f.get('lagDays', 0))
    prev = cut - timedelta(days=30)
    c = cut.isoformat()
    if f['kind'] in ('level', 'cot'):
        return asof(rows, c)
    if f['kind'] == 'change':
        a, b = asof(rows, c), asof(rows, prev.isoformat())
        return None if a is None or b is None else a - b
    if f['kind'] == 'pct':
        a, b = asof(rows, c), asof(rows, prev.isoformat())
        return None if not a or not b else (a / b - 1) * 100
    if f['kind'] == 'change13w':
        a, b = asof(rows, c), asof(rows, (cut - timedelta(weeks=13)).isoformat())
        return None if a is None or b is None else a - b
    if f['kind'] == 'momentum':
        a, b = asof(rows, c), asof(rows, (cut - timedelta(days=30 * f['months'])).isoformat())
        return None if not a or not b else (a / b - 1) * 100
    if f['kind'] == 'trend':
        a = asof(rows, c)
        pts = [asof(rows, (cut - timedelta(days=30 * i)).isoformat()) for i in range(f['months'])]
        pts = [p for p in pts if p]
        return None if not a or len(pts) < f['months'] else (a / fmean(pts) - 1) * 100
    raise ValueError(f"Unknown feature kind {f['kind']}")


def signals(months, data, features=GOLD_V2_FEATURES):
    """Per month: signed, clipped expanding z-score per feature and their mean (composite)."""
    hist = {f['id']: [] for f in features}
    out = []
    for m in months:
        zs = {}
        for f in features:
            rows = data.get(f['series'])
            v = feature_value(f, rows, m) if rows else None
            h = hist[f['id']]
            if v is not None and len(h) >= GOLD_V2_Z_MIN_MONTHS:
                sd = stdev(h) if len(h) > 1 else 0
                if sd:
                    zs[f['id']] = max(-GOLD_V2_Z_CLIP, min(GOLD_V2_Z_CLIP, (v - fmean(h)) / sd)) * f['sign']
            if v is not None:
                h.append(v)                      # appended AFTER scoring: month m never sees its own value in its z
        out.append(dict(month=m, z=zs, net=round(fmean(zs.values()), 4) if zs else None))
    return out


# ---- data ----------------------------------------------------------------------
def cot_gold_history():
    """Weekly XAU speculator net with a rolling 3y percentile computed from past reports only."""
    from urllib.parse import urlencode
    from http_util import http_get
    from series_util import percentile
    q = {'$select': 'report_date_as_yyyy_mm_dd,noncomm_positions_long_all,noncomm_positions_short_all',
         '$where': f"cftc_contract_market_code='{COT_MARKETS['XAU']}' AND report_date_as_yyyy_mm_dd >= '{GOLD_V2_COT_HISTORY_START}'",
         '$order': 'report_date_as_yyyy_mm_dd ASC', '$limit': '5000'}
    rows = json.loads(http_get(f'{COT_URL}?{urlencode(q)}', timeout=60))
    nets = [(r['report_date_as_yyyy_mm_dd'][:10], float(r['noncomm_positions_long_all']) - float(r['noncomm_positions_short_all'])) for r in rows]
    out = []
    for i, (d, n) in enumerate(nets):
        window = [x for _, x in nets[max(0, i - 155):i + 1]]
        if len(window) >= 52:
            out.append([d, percentile(window, n)])
    return out


def load_data():
    """Driver series (FRED market series: published daily, effectively unrevised), COT, and the GC=F month-end series."""
    from feed_cache import cached_or_fetch
    from liquidity import net_liquidity
    from series_util import fred_rows
    import gold_series
    data, notes = {}, {}
    for sid in GOLD_V2_INPUTS:
        try:
            data[sid] = [tuple(r) for r in fred_rows(sid)[0]]
        except Exception as e:  # noqa: BLE001
            notes[sid] = f'unavailable ({type(e).__name__})'
    if all(k in data for k in NET_LIQUIDITY_INPUTS):
        data['netliq'] = net_liquidity(data[FED_ASSETS], data[TGA], data[REVERSE_REPO])
    cot = cached_or_fetch('cot-xau-history', cot_gold_history, GOLD_V2_TTL_H * 7)
    if isinstance(cot, list):
        data['cot'] = [tuple(r) for r in cot]
    else:
        notes['cot'] = f"unavailable ({cot.get('error')})"
    rows, err = gold_series.daily()
    if rows is None:
        return data, notes, None, None, err
    through = gold_series.current_month()          # exclusive: the in-progress month is dropped
    ends = gold_series.month_end_closes(rows, through)                       # {YYYY-MM: (date, close)}
    data['gold'] = [tuple(v) for _, v in sorted(ends.items())]
    return data, notes, gold_series.monthly_returns(rows, through), ends, None


def months_back(m, k):
    y, mo = int(m[:4]), int(m[5:7]) - k
    while mo < 1:
        y, mo = y - 1, mo + 12
    return f'{y}-{mo:02d}'


def rule_positions(months, ends, data):
    """Point-in-time positions for the parameter-free rules: {name: {month: pos}} (pos for month M uses data before M-01)."""
    import gold_series as g
    mom, trend = {}, {}
    ry = {f['id']: f for f in GOLD_V2_FEATURES}
    for m in months:
        p = g.prev_month(m)
        c = ends.get(p, (None, None))[1]
        c12 = ends.get(months_back(p, GOLD_MOM_MONTHS), (None, None))[1]
        if c and c12:
            mom[m] = 1 if c / c12 > 1 else 0
        win = [ends.get(months_back(p, i), (None, None))[1] for i in range(GOLD_TREND_MONTHS)]
        up = None if not c or None in win else c > fmean(win)
        r = feature_value(ry['real_chg'], data.get(REAL_YIELD_10Y), m) if data.get(REAL_YIELD_10Y) else None
        u = feature_value(ry['usd_chg'], data.get(BROAD_USD), m) if data.get(BROAD_USD) else None
        if up is not None:
            trend[m] = 1 if up or (r is not None and u is not None and r < 0 and u < 0) else 0
    return {'MOM_LF': mom, 'TREND_or_RYUSD_LF': trend}


def trend_detail(m, ends, data):
    """Why TREND_or_RYUSD_LF says long or cash for month m (inputs as of the prior month-end)."""
    import gold_series as g
    p = g.prev_month(m)
    c = ends.get(p, (None, None))[1]
    win = [ends.get(months_back(p, i), (None, None))[1] for i in range(GOLD_TREND_MONTHS)]
    sma = None if None in win else fmean(win)
    ry = {f['id']: f for f in GOLD_V2_FEATURES}
    r = feature_value(ry['real_chg'], data.get(REAL_YIELD_10Y), m) if data.get(REAL_YIELD_10Y) else None
    u = feature_value(ry['usd_chg'], data.get(BROAD_USD), m) if data.get(BROAD_USD) else None
    up = None if c is None or sma is None else c > sma
    both = None if r is None or u is None else (r < 0 and u < 0)
    pos = None if up is None else int(bool(up or both))
    parts = []
    if up is not None:
        parts.append(f"Gold {'above' if up else 'below'} its {GOLD_TREND_MONTHS}-month average ({c:,.0f} vs {sma:,.0f} at {p} close)")
    if both is not None:
        parts.append(f"10y real yield {r:+.2f} pp and broad dollar {u:+.2f}% over the month: {'both fell' if both else 'not both falling'}")
    return dict(pos=pos, month=m, asOf=p, close=c, sma=round(sma, 2) if sma else None, realChg=r, usdChg=u, trendUp=up, realAndDollarFell=both,
                reason='; '.join(parts) + ('.' if parts else ''))


# ---- evaluation ------------------------------------------------------------------
def summarise(oos, folds=None):
    import backtest_wf as b
    r = [o['ret'] for o in oos]
    curve, eq = [], 1.0
    for o in oos:
        eq *= 1 + o['ret'] / 100
        curve.append(round((eq - 1) * 100, 2))
    sr = b.sharpe(r)
    sk, ku = b.moments(r)
    return dict(strategy=b.stats(r), buyHold=b.stats([o['gold'] for o in oos]), curve=curve,
                folds=(folds or [])[-12:], foldCount=len(folds or []),
                fromMonth=oos[0]['month'] if oos else None, toMonth=oos[-1]['month'] if oos else None,
                exposure=round(sum(o['pos'] != 0 for o in oos) / len(oos) * 100, 1) if oos else None,
                _sr=sr, _n=len(r), _sk=sk, _ku=ku)


def deflate(models, trial_srs, n_trials, point_in_time):
    import backtest_wf as b
    for m in models.values():
        sr, n, sk, ku = m.pop('_sr'), m.pop('_n'), m.pop('_sk'), m.pop('_ku')
        if not point_in_time:
            m['deflated'] = dict(probability=None, reason='Withheld: inputs are not point-in-time.')
            continue
        p, sr0, why = b.deflated_sharpe(sr or 0.0, n, sk, ku, trial_srs, n_trials)
        m['deflated'] = dict(probability=round(p, 3) if p is not None else None, srPerMonth=round(sr, 3) if sr is not None else None,
                             sr0PerMonth=round(sr0, 3) if sr0 is not None else None, trials=n_trials,
                             trialSharpes=len([x for x in trial_srs if x is not None]), skew=round(sk, 2), kurtosis=round(ku, 2), reason=why)


def ship_decision(v1, v2):
    d1, d2 = v1['deflated'].get('probability'), v2['deflated'].get('probability')
    s2, bh = v2['strategy'], v2['buyHold']
    beats_dsr = d1 is not None and d2 is not None and d2 > d1
    beats_bh_sharpe = (s2['sharpeAnn'] or -9) > (bh['sharpeAnn'] or -9)
    beats_bh_dd = s2['maxDrawdownPct'] > bh['maxDrawdownPct']
    ship = beats_dsr and (beats_bh_sharpe or beats_bh_dd)
    passes_bar = d2 is not None and d2 >= 0.95
    return dict(live='v2' if ship else 'v1', ship=ship, beatsV1DeflatedSharpe=beats_dsr, beatsBuyHoldSharpe=beats_bh_sharpe,
                beatsBuyHoldDrawdown=beats_bh_dd, passesDeflatedBar=passes_bar,
                rule='Ship v2 only if its out-of-sample deflated Sharpe beats v1 and it beats buy-and-hold on Sharpe or max drawdown.',
                framing='Risk reduction versus buy-and-hold, not a proven edge.' if ship and not beats_bh_sharpe else None,
                caveat=None if passes_bar else 'No model clears the usual 0.95 deflated-Sharpe bar: any edge is unproven.')


def build():
    from signal_history import history
    import backtest_wf as b
    from config import BACKTEST_THRESHOLD_GRID
    h1 = history(BACKTEST_START_MONTH)
    if not h1.get('available'):
        return dict(available=False, reason=h1.get('reason') or 'v1 signal history unavailable.')
    data, notes, rets, ends, err = load_data()
    if rets is None:
        return dict(available=False, reason=f'Gold month-end series unavailable: {err}')
    v1_rows = [dict(month=r['month'], net=r['net'], ret=rets[r['month']]) for r in h1['rows'] if r['month'] in rets]
    months = [r['month'] for r in v1_rows]
    sig = {s['month']: s for s in signals(sorted(rets), data)}
    comp_rows = [dict(month=m, net=sig[m]['net'] if sig.get(m) else None, ret=rets[m]) for m in months]
    oos1, f1 = b.walk_forward(v1_rows, grid=BACKTEST_THRESHOLD_GRID)
    oos2, f2 = b.walk_forward(comp_rows, grid=GOLD_V2_THRESHOLD_GRID)
    span = [o['month'] for o in oos1]                                   # common out-of-sample span
    rules = rule_positions(sorted(rets), ends, data)
    models = {'v1': summarise(oos1, f1), 'V2_COMPOSITE_LS': summarise(oos2, f2)}
    full = {}
    for name, pos in rules.items():
        models[name] = summarise(b.fixed_positions([dict(month=m, pos=pos[m], ret=rets[m]) for m in span if m in pos]))
        full[name] = summarise(b.fixed_positions([dict(month=m, pos=pos[m], ret=rets[m]) for m in months if m in pos]))
    full['BUYHOLD'] = summarise([dict(month=m, pos=1, ret=rets[m], gold=rets[m]) for m in months])
    # Trial registry: every spec tried in this research. Dev's 23 (2006+); ours that Dev did not run, one per threshold tried.
    dev = b.dev_trials()
    ours = {k: v['_sr'] for k, v in models.items() if k not in dev}
    n_trials = len(dev) + len(BACKTEST_THRESHOLD_GRID) + len(GOLD_V2_THRESHOLD_GRID)
    trial_srs = list(dev.values()) + list(ours.values())
    pit = bool(h1.get('pointInTime'))
    deflate(models, trial_srs, n_trials, pit)
    deflate(full, trial_srs, n_trials, pit)
    cands = [c for c in GOLD_V2_CANDIDATES if models.get(c)]
    best = max(cands, key=lambda c: models[c]['deflated'].get('probability') or -1)
    decision = dict(ship_decision(models['v1'], models[best]), v2Model=best)
    now = gold_series_current()
    latest_sig = signals(sorted(rets) + [now], data)[-1]
    cur_rules = rule_positions([now], ends, data)
    current = {'V2_COMPOSITE_LS': dict(net=latest_sig['net'], z={k: round(v, 2) for k, v in latest_sig['z'].items()}),
               'MOM_LF': dict(pos=cur_rules['MOM_LF'].get(now)), 'TREND_or_RYUSD_LF': trend_detail(now, ends, data)}
    feats = [dict(id=f['id'], name=f['name'], series=f['series'], sign=f['sign'], lagDays=f['lagDays'],
                  available=f['series'] in data, note=notes.get(f['series'])) for f in GOLD_V2_FEATURES]
    built = datetime.now(timezone.utc).isoformat(timespec='seconds')
    out = dict(available=True, builtAt=built, pointInTime=pit, dataNote=h1.get('dataNote'), provenance=h1.get('provenance'),
               month=now, months=len(span),
               config=dict(costBpsPerSide=BACKTEST_COST_BPS_PER_SIDE, trainMonths=BACKTEST_TRAIN_MONTHS, testMonths=BACKTEST_TEST_MONTHS,
                           v1Grid=list(BACKTEST_THRESHOLD_GRID), v2Grid=list(GOLD_V2_THRESHOLD_GRID), zMinMonths=GOLD_V2_Z_MIN_MONTHS),
               models=models, fullPeriod=full, decision=decision, features=feats, unavailable=GOLD_V2_UNAVAILABLE, current=current,
               trials=dict(count=n_trials, dev=len(dev), ours=len(BACKTEST_THRESHOLD_GRID) + len(GOLD_V2_THRESHOLD_GRID),
                           note="N counts Dev's 23 point-in-time specs plus every threshold tried for v1 and the composite. "
                                "V uses Dev's 2006+ Sharpes and our out-of-sample Sharpes. v1's driver weights were chosen by "
                                "looking at 2006-2026 history, so v1 is in-sample-tuned and its record is optimistic."),
               labels={'v1': 'In-sample-tuned weights', 'V2_COMPOSITE_LS': 'Fixed signs, equal weight', 'MOM_LF': 'Parameter-free',
                       'TREND_or_RYUSD_LF': 'Parameter-free'},
               goldSeries='Yahoo GC=F front-month futures, daily closes to month-end closes (contract rolls add small jumps; no roll adjustment).',
               note='All models on the same out-of-sample months, point-in-time inputs, costs per side included, equity compounded. '
                    'The "Since 2006" line repeats the parameter-free rules over every month from 2006 for comparison with Dev.')
    write_path, _ = live_model_paths()
    write_path.parent.mkdir(parents=True, exist_ok=True)
    write_path.write_text(json.dumps(dict(live=decision['live'], v2Model=best, decidedAt=built, decision=decision,
        summary={k: dict(deflated=v['deflated'].get('probability'), sharpe=v['strategy']['sharpeAnn'], maxDD=v['strategy']['maxDrawdownPct'])
                 for k, v in models.items()}), indent=2) + '\n')
    return out


def gold_series_current():
    import gold_series
    return gold_series.current_month()


def main(argv):
    from feed_cache import cached_or_fetch
    return cached_or_fetch('gold-bias-v2', build, GOLD_V2_TTL_H, force='--refresh' in argv)


if __name__ == '__main__':
    print(json.dumps(main(sys.argv)))
