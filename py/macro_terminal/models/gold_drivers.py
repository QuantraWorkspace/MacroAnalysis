"""Gold vs real rates: fair value + daily driver decomposition (descriptive regressions, not forecasts).

Fair value: OLS of gold level on the 10y TIPS real yield over the last GOLD_FV_WINDOW_DAYS; gap = actual - fit,
z = gap / residual std. Since 2022 central-bank buying has weakened this link, so the fit quality (R^2) is shown.
Decomposition: OLS of daily gold % returns on daily driver changes (GOLD_DRIVERS) over the last
GOLD_DECOMP_WINDOW_DAYS trading days; the latest day's move = sum(beta_i * x_i) + unexplained.
"""
from datetime import date, timedelta
import json
import sys

import numpy as np

from config import (FRED_SERIES_URL, GOLD_DECOMP_WINDOW_DAYS, GOLD_DRIVERS, GOLD_DRIVERS_TTL_H, GOLD_FLOWS_UNAVAILABLE,
                    GOLD_FV_WINDOW_DAYS)
from series_util import fred_rows, gold_daily
from series_registry import REAL_YIELD_10Y


def ols(X, y):
    X = np.column_stack([np.ones(len(y)), X])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    fit = X @ beta
    ss_res = float(((y - fit) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum()) or 1.0
    return beta, fit, 1 - ss_res / ss_tot, (ss_res / max(len(y) - X.shape[1], 1)) ** .5


def fair_value(gold, real, window_days=GOLD_FV_WINDOW_DAYS):
    r = dict(real)
    if not gold:
        return dict(available=False, reason='Gold daily closes unavailable.')
    cutoff = (date.fromisoformat(gold[-1][0]) - timedelta(days=window_days)).isoformat()
    pts = [(d, g, r[d]) for d, g in gold if d >= cutoff and d in r]
    if len(pts) < 60:
        return dict(available=False, reason='Fewer than 60 common days of gold and DFII10.')
    y = np.array([p[1] for p in pts]); x = np.array([p[2] for p in pts])
    beta, fit, r2, sd = ols(x.reshape(-1, 1), y)
    gap = float(y[-1] - fit[-1])
    return dict(available=True, date=pts[-1][0], gold=round(float(y[-1]), 2), realYield=float(x[-1]), fair=round(float(fit[-1]), 2),
                gap=round(gap, 2), gapPct=round(gap / float(fit[-1]) * 100, 2), z=round(gap / sd, 2) if sd else None,
                slope=round(float(beta[1]), 1), r2=round(r2, 3), n=len(pts), windowDays=window_days,
                series=[dict(d=p[0], gold=round(p[1], 2), fair=round(float(f), 2)) for p, f in list(zip(pts, fit))[-250:]])


def transform(rows, kind):
    out = {}
    for (d0, v0), (d1, v1) in zip(rows, rows[1:]):
        out[d1] = (v1 - v0) if kind == 'diff' else (v1 / v0 - 1) * 100 if v0 else None
    return out


def decomposition(gold, drivers, window=GOLD_DECOMP_WINDOW_DAYS):
    g = transform(gold, 'pct')
    xs = {spec['id']: transform(drivers[spec['id']], spec['kind']) for spec in GOLD_DRIVERS if drivers.get(spec['id'])}
    if len(xs) < len(GOLD_DRIVERS):
        missing = [s['name'] for s in GOLD_DRIVERS if s['id'] not in xs]
        return dict(available=False, reason=f'Missing driver data: {", ".join(missing)}.')
    days = [d for d in sorted(g) if g[d] is not None and all(xs[k].get(d) is not None for k in xs)][-window:]
    if len(days) < 60:
        return dict(available=False, reason='Fewer than 60 days with gold and every driver.')
    ids = [s['id'] for s in GOLD_DRIVERS]
    X = np.array([[xs[k][d] for k in ids] for d in days]); y = np.array([g[d] for d in days])
    beta, fit, r2, _ = ols(X, y)
    last = days[-1]
    contrib = [dict(id=s['id'], name=s['name'], series=s['series'], beta=round(float(beta[i + 1]), 3), change=round(float(X[-1, i]), 4),
                    contribution=round(float(beta[i + 1] * X[-1, i]), 3), unit='pp' if s['kind'] == 'diff' else '%',
                    url=FRED_SERIES_URL.format(s['series'])) for i, s in enumerate(GOLD_DRIVERS)]
    explained = sum(c['contribution'] for c in contrib) + float(beta[0])
    return dict(available=True, date=last, goldMove=round(float(y[-1]), 3), drivers=contrib, intercept=round(float(beta[0]), 3),
                unexplained=round(float(y[-1]) - explained, 3), r2=round(r2, 3), n=len(days), flows=dict(available=False, reason=GOLD_FLOWS_UNAVAILABLE),
                note='Rolling OLS of daily gold % change on driver changes. Unexplained = flows, geopolitics, positioning, noise.')


def fetch():
    gold = gold_daily()[0]
    real = fred_rows(REAL_YIELD_10Y, 1200)[0]
    drivers = {s['id']: fred_rows(s['series'], 800)[0] for s in GOLD_DRIVERS}
    return dict(fairValue=fair_value(gold, real), decomposition=decomposition(gold, drivers))


if __name__ == '__main__':
    from feed_cache import cached_or_fetch
    print(json.dumps(cached_or_fetch('gold-drivers', fetch, GOLD_DRIVERS_TTL_H, '--refresh' in sys.argv), allow_nan=False))
