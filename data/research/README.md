# Research trial registry

`dev_trials_2006.csv` — Dev's 23 point-in-time gold specs plus buy-and-hold (copied from Dev's research run,
`results_2006.csv`). Window 2006-02..2026-10 (249 months), GC=F daily month-end closes, ALFRED first releases,
3 bp per unit of position change, compounded equity. Columns: spec, n, annualised Sharpe, max drawdown, hit rate,
turnover per year, CAGR, Dev's own DSR.

Used by `scripts/backtest_wf.py:dev_trials()` so the deflated Sharpe counts every spec ever tried in this research
(N = 23 + the thresholds tried for v1 and the v2 composite = 34) and estimates the trial-Sharpe variance from them.
Do not edit by hand; add new trials as new rows with their provenance here.
