"""Walk-forward backtest primitives and the deflated Sharpe ratio.

Signal for month M uses only data published before M-01. Thresholded models: position = sign(net) (or long/flat) when
|net| >= threshold; the threshold is chosen on the trailing BACKTEST_TRAIN_MONTHS only and applied to the next
BACKTEST_TEST_MONTHS. Costs: BACKTEST_COST_BPS_PER_SIDE per unit of |position change| (a flip short->long is 2 units).
Training windows start already positioned (no artificial entry cost). Returns are simple monthly % of notional;
equity and drawdown compound them. Deflated Sharpe (Bailey & Lopez de Prado 2014): N = every spec ever tried in this
research (config + Dev's file), V = sample variance of the out-of-sample monthly Sharpes of those trials (needs
>= DSR_MIN_TRIALS), sample skew/kurtosis of the strategy's monthly returns.
FX pair signals: no archived score history exists before the v11 snapshot archive, so they are reported unavailable.
"""
import csv
import json
import math
from statistics import NormalDist, fmean, stdev
import sys

from config import (BACKTEST_COST_BPS_PER_SIDE, BACKTEST_TEST_MONTHS, BACKTEST_THRESHOLD_GRID, BACKTEST_TRAIN_MONTHS,
                    DSR_MIN_TRIALS, RESEARCH_TRIALS_FILE, ROOT, SERIES_ARCHIVE_DIR)

EULER = 0.5772156649
N = NormalDist()


def pos_for(net, thr, long_only=False):
    if net is None or abs(net) < thr:
        return 0
    p = 1 if net > 0 else -1
    return max(p, 0) if long_only else p


def returns_for(rows, thr, cost_bps=BACKTEST_COST_BPS_PER_SIDE, long_only=False, prev=None):
    """Net monthly % returns. prev=None: start already in the first position (training windows)."""
    out = []
    for r in rows:
        pos = pos_for(r['net'], thr, long_only)
        if prev is None:
            prev = pos
        out.append(pos * r['ret'] - abs(pos - prev) * cost_bps / 100)
        prev = pos
    return out


def sharpe(rets):
    if len(rets) < 3:
        return None
    sd = stdev(rets)
    return fmean(rets) / sd if sd else None


def moments(rets):
    """Sample skewness and (non-excess) kurtosis."""
    n = len(rets)
    if n < 4:
        return 0.0, 3.0
    m, sd = fmean(rets), stdev(rets)
    if not sd:
        return 0.0, 3.0
    skew = n / ((n - 1) * (n - 2)) * sum(((x - m) / sd) ** 3 for x in rets)
    ex = n * (n + 1) / ((n - 1) * (n - 2) * (n - 3)) * sum(((x - m) / sd) ** 4 for x in rets) - 3 * (n - 1) ** 2 / ((n - 2) * (n - 3))
    return skew, ex + 3


def deflated_sharpe(sr, n_obs, skew, kurt, trial_srs, n_trials):
    """Probability the true monthly Sharpe exceeds the expected max of n_trials unskilled trials.
    Returns (prob or None, sr0 or None, reason)."""
    v = [x for x in trial_srs if x is not None]
    if len(v) < DSR_MIN_TRIALS:
        return None, None, f'Only {len(v)} trial Sharpes; at least {DSR_MIN_TRIALS} are needed for a stable variance.'
    var = stdev(v) ** 2
    k = max(n_trials, 2)
    sr0 = math.sqrt(var) * ((1 - EULER) * N.inv_cdf(1 - 1 / k) + EULER * N.inv_cdf(1 - 1 / (k * math.e)))
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0 or n_obs < 2:
        return None, sr0, 'Moments make the deflated Sharpe undefined.'
    return N.cdf((sr - sr0) * math.sqrt(n_obs - 1) / math.sqrt(denom)), sr0, None


def walk_forward(rows, grid=BACKTEST_THRESHOLD_GRID, train=BACKTEST_TRAIN_MONTHS, test=BACKTEST_TEST_MONTHS,
                 cost_bps=BACKTEST_COST_BPS_PER_SIDE, long_only=False):
    """rows: chronological {month, net, ret}. Returns (oos rows, folds). OOS positions carry across folds."""
    oos, folds, prev = [], [], 0
    i = train
    while i < len(rows):
        tr, te = rows[i - train:i], rows[i:i + test]
        scored = {t: sharpe(returns_for(tr, t, cost_bps, long_only)) for t in grid}
        best = max(grid, key=lambda t: scored[t] if scored[t] is not None else -9)
        for r in te:
            pos = pos_for(r['net'], best, long_only)
            oos.append(dict(month=r['month'], pos=pos, ret=round(pos * r['ret'] - abs(pos - prev) * cost_bps / 100, 4), gold=r['ret']))
            prev = pos
        folds.append(dict(trainFrom=tr[0]['month'], trainTo=tr[-1]['month'], testFrom=te[0]['month'], testTo=te[-1]['month'],
                          threshold=best, trainSharpeAnn=round(scored[best] * math.sqrt(12), 2) if scored[best] is not None else None))
        i += test
    return oos, folds


def fixed_positions(rows, cost_bps=BACKTEST_COST_BPS_PER_SIDE):
    """rows: {month, pos, ret} for parameter-free rules (no training). First month pays its entry."""
    out, prev = [], 0
    for r in rows:
        out.append(dict(month=r['month'], pos=r['pos'], ret=round(r['pos'] * r['ret'] - abs(r['pos'] - prev) * cost_bps / 100, 4), gold=r['ret']))
        prev = r['pos']
    return out


def stats(rets, periods=12):
    if len(rets) < 3:
        return None
    sr = sharpe(rets)
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in rets:
        eq *= 1 + r / 100
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    years = len(rets) / periods
    active = [r for r in rets if r != 0]
    return dict(months=len(rets), meanPct=round(fmean(rets), 3), volPct=round(stdev(rets) * math.sqrt(periods), 2),
                sharpeAnn=round(sr * math.sqrt(periods), 2) if sr is not None else None, totalPct=round((eq - 1) * 100, 1),
                cagrPct=round((eq ** (1 / years) - 1) * 100, 2) if eq > 0 else None, maxDrawdownPct=round(mdd * 100, 1),
                hitRate=round(sum(r > 0 for r in active) / len(active) * 100, 1) if active else None)


def dev_trials():
    """Dev's point-in-time specs (2006+, 3 bp per unit change): {spec: monthly Sharpe}. Buy-and-hold is a benchmark, not a trial."""
    path = ROOT / 'data' / RESEARCH_TRIALS_FILE
    if not path.exists():
        return {}
    with path.open() as f:
        return {r['spec']: float(r['sharpe']) / math.sqrt(12) for r in csv.DictReader(f) if r['spec'] != 'BUYHOLD' and r['sharpe']}


def fx_pairs_status():
    d = SERIES_ARCHIVE_DIR / 'fx-scorecards'
    n = len(list(d.glob('*.json'))) if d.exists() else 0
    return dict(available=False, snapshots=n,
                reason=f'FX scorecards have only {n} archived snapshot(s) (archive started with v11); a walk-forward test needs at least '
                       f'{BACKTEST_TRAIN_MONTHS + BACKTEST_TEST_MONTHS} months of point-in-time scores. Recomputing past scores from revised data would be hindsight.')


if __name__ == '__main__':
    # CLI entry (feeds.json "backtest-wf"): the comparison lives in gold_bias_v2, which builds on this module.
    # Imported only when run as a script, so the library has no import cycle with gold_bias_v2.
    from gold_bias_v2 import main as compare
    print(json.dumps(compare(sys.argv)))
