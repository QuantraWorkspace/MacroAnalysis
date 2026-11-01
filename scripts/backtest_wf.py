"""Walk-forward backtest of the monthly gold bias signal, net of trading costs, with the deflated Sharpe ratio.

Signal for month M uses drivers through M-1 (month-start vintage). Position = sign(net) when |net| >= threshold, else flat.
The threshold is chosen on the trailing BACKTEST_TRAIN_MONTHS only and applied to the next BACKTEST_TEST_MONTHS
(out of sample). Costs: BACKTEST_COST_BPS per unit of position change. Deflated Sharpe (Bailey & Lopez de Prado 2014)
corrects the out-of-sample Sharpe for the number of thresholds tried, skew and kurtosis.
FX pair signals: no archived score history exists before the v11 snapshot archive, so they are reported unavailable.
"""
from datetime import datetime, timezone
import json
import math
from statistics import NormalDist, fmean, pstdev
import sys

from config import (BACKTEST_COST_BPS, BACKTEST_START_MONTH, BACKTEST_TEST_MONTHS, BACKTEST_THRESHOLD_GRID,
                    BACKTEST_TRAIN_MONTHS, BACKTEST_TTL_H, SERIES_ARCHIVE_DIR)

EULER = 0.5772156649
N = NormalDist()


def returns_for(rows, thr, cost_bps):
    out, prev = [], 0
    for r in rows:
        pos = (1 if r['net'] > 0 else -1) if abs(r['net']) >= thr else 0
        out.append(pos * r['ret'] - abs(pos - prev) * cost_bps / 100)   # % per month
        prev = pos
    return out


def sharpe(rets):
    if len(rets) < 3:
        return None
    sd = pstdev(rets)
    return fmean(rets) / sd if sd else None


def moments(rets):
    m, sd = fmean(rets), pstdev(rets)
    if not sd:
        return 0.0, 3.0
    return (sum((x - m) ** 3 for x in rets) / len(rets) / sd ** 3, sum((x - m) ** 4 for x in rets) / len(rets) / sd ** 4)


def deflated_sharpe(sr, n_obs, skew, kurt, trial_srs):
    """Probability the true (per-period) Sharpe exceeds the max expected from len(trial_srs) unskilled trials."""
    k = len(trial_srs)
    var = pstdev(trial_srs) ** 2 if k > 1 else 0.0
    sr0 = math.sqrt(var) * ((1 - EULER) * N.inv_cdf(1 - 1 / k) + EULER * N.inv_cdf(1 - 1 / (k * math.e))) if k > 1 else 0.0
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0 or n_obs < 2:
        return None, sr0
    return N.cdf((sr - sr0) * math.sqrt(n_obs - 1) / math.sqrt(denom)), sr0


def walk_forward(rows, grid=BACKTEST_THRESHOLD_GRID, train=BACKTEST_TRAIN_MONTHS, test=BACKTEST_TEST_MONTHS, cost_bps=BACKTEST_COST_BPS):
    oos, folds, prev_pos = [], [], 0
    i = train
    while i < len(rows):
        tr, te = rows[i - train:i], rows[i:i + test]
        best = max(grid, key=lambda t: (sharpe(returns_for(tr, t, cost_bps)) or -9))
        for r in te:                                   # carry the position across folds so costs are charged correctly
            pos = (1 if r['net'] > 0 else -1) if abs(r['net']) >= best else 0
            oos.append(dict(month=r['month'], pos=pos, ret=round(pos * r['ret'] - abs(pos - prev_pos) * cost_bps / 100, 4), gold=r['ret']))
            prev_pos = pos
        folds.append(dict(trainFrom=tr[0]['month'], trainTo=tr[-1]['month'], testFrom=te[0]['month'], testTo=te[-1]['month'], threshold=best))
        i += test
    return oos, folds


def stats(rets, periods=12):
    if len(rets) < 3:
        return None
    sr = sharpe(rets)
    eq, peak, mdd = 0.0, 0.0, 0.0
    for r in rets:
        eq += r
        peak = max(peak, eq)
        mdd = min(mdd, eq - peak)
    return dict(months=len(rets), meanPct=round(fmean(rets), 3), volPct=round(pstdev(rets) * math.sqrt(periods), 2),
                sharpeAnn=round(sr * math.sqrt(periods), 2) if sr is not None else None, totalPct=round(sum(rets), 1),
                maxDrawdownPct=round(mdd, 1), hitRate=round(sum(r > 0 for r in rets) / max(1, sum(r != 0 for r in rets)) * 100, 1))


def fx_pairs_status():
    d = SERIES_ARCHIVE_DIR / 'fx-scorecards'
    n = len(list(d.glob('*.json'))) if d.exists() else 0
    return dict(available=False, snapshots=n,
                reason=f'FX scorecards have only {n} archived snapshot(s) (archive started with v11); a walk-forward test needs at least '
                       f'{BACKTEST_TRAIN_MONTHS + BACKTEST_TEST_MONTHS} months of point-in-time scores. Recomputing past scores from revised data would be hindsight.')


def build():
    from signal_history import history
    h = history(BACKTEST_START_MONTH)
    if not h.get('available'):
        return dict(available=False, reason=h.get('reason'), fxPairs=fx_pairs_status())
    rows = h['rows']
    if len(rows) < BACKTEST_TRAIN_MONTHS + BACKTEST_TEST_MONTHS:
        return dict(available=False, reason='Not enough signal history for one walk-forward fold.', fxPairs=fx_pairs_status())
    oos, folds = walk_forward(rows)
    r = [o['ret'] for o in oos]
    bh = [o['gold'] for o in oos]
    trials = [sharpe(returns_for(rows[BACKTEST_TRAIN_MONTHS:], t, BACKTEST_COST_BPS)) or 0.0 for t in BACKTEST_THRESHOLD_GRID]
    sr = sharpe(r) or 0.0
    sk, ku = moments(r)
    dsr, sr0 = deflated_sharpe(sr, len(r), sk, ku, trials)
    best_is = max(trials)
    eq, curve = 0.0, []
    for o in oos:
        eq += o['ret']
        curve.append(round(eq, 2))
    return dict(available=True, builtAt=datetime.now(timezone.utc).isoformat(timespec='seconds'), pointInTime=h['pointInTime'],
                dataNote=h['dataNote'], provenance=h['provenance'],
                config=dict(costBps=BACKTEST_COST_BPS, grid=list(BACKTEST_THRESHOLD_GRID), trainMonths=BACKTEST_TRAIN_MONTHS, testMonths=BACKTEST_TEST_MONTHS),
                strategy=stats(r), buyHold=stats(bh), folds=folds[-12:], foldCount=len(folds), curve=curve,
                deflated=dict(probability=round(dsr, 3) if dsr is not None else None, srPerMonth=round(sr, 3), sr0PerMonth=round(sr0, 3),
                              trials=len(trials), skew=round(sk, 2), kurtosis=round(ku, 2),
                              bestInSampleAnn=round(best_is * math.sqrt(12), 2)),
                fxPairs=fx_pairs_status(),
                note='Returns are % of notional per month, long or short gold for the whole month, flat when the signal is below threshold. '
                     'Deflated Sharpe = probability the true Sharpe beats the best of the thresholds tried by luck; ≥ 0.95 is the usual bar.')


def main(argv):
    from feed_cache import cached_or_fetch
    return cached_or_fetch('backtest-wf', build, BACKTEST_TTL_H, force='--refresh' in argv)


if __name__ == '__main__':
    print(json.dumps(main(sys.argv)))
