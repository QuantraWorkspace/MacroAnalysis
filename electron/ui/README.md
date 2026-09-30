# Global Macro Trading Terminal & Observatory

A high-performance institutional macro trading workstation that bridges live macroeconomic observations with quantitative trading models, cross-border relative valuations, and position sizing.

## Terminal Views & Features

1. **⚡ Trader Cockpit**:
   - **Automated Endogenous Scorecard (USD)**: Translates `Endogenous_Driver_Analysis - USD.xlsx` into an automated quantitative score (-100 to +100) across Growth, Inflation, Employment, and Monetary policy.
   - **Macro Regime Matrix (4-Quadrant SVG Chart)**: Growth momentum vs. Inflation pressures with a 3-month trailing vector trajectory (Reflation, Stagflation, Deflation, Goldilocks).
   - **Tactical Asset Class Playbook**: Real-time cross-asset strategies for Foreign Exchange (FX), Fixed Income/Yield Curve, Equities, and Commodities.

2. **💱 Exogenous FX Matrix**:
   - Translates `Exogenous_Driver_AUD_USD.xlsx` to evaluate cross-border currency pairs (**AUD/USD**, **EUR/USD**, **USD/JPY**).
   - Models relative GDP growth, 10Y sovereign yield spreads (carry incentives), and commodity terms of trade.

3. **📐 Kelly Position Sizer & Risk Management Engine**:
   - Translates `Video 18 - Kelly_Criterion.xlsx` and `Video 19 - Portfolio Performance Statistics.xlsx`.
   - Real-time calculator implementing the reverse causality principle: Half-Kelly, Quarter-Kelly, recommended position sizing in lots/units, breakeven win rate ($1 / (1 + R)$), and expected value ($EV$).

4. **📊 Indicator Monitor & Observatory**:
   - 15 macroeconomic indicators with sparklines, percentiles, interactive time-series SVG chart, and Google Gemini AI forward nowcasting.

## Start

Double-click `Start Dashboard.command`, or run `python3 scripts/serve_dashboard.py --open` from the project folder. Open http://127.0.0.1:8765.

## Refresh observations

The Refresh button downloads 12 unique FRED series and produces 13 dashboard indicators. No FRED key is needed for these CSV downloads. Run `python3 scripts/live_data.py` to refresh from a terminal.

ISM manufacturing and services PMI use a **manually verified 12-month snapshot** from official August 2026 reports. Refresh does not update ISM. The programmatic download returned HTTP 403; no bypass is attempted. Update `data/ism_verified.json` with newly verified values, report URLs, and verification date when new reports are published. Provider and verification dates appear in the UI. ISM percentiles have only 12 observations; old workbook history is not spliced into this incomplete window.

FRED history replaces old workbook history, including revisions. A failed source download keeps previous observations and marks the series as failed. GDP uses FRED reference-quarter dates and is already in percent. Treasury yields use GS10 monthly averages. WALCL assets use the last weekly reading in each completed month, excluding the incomplete current month. PPI measures finished goods, not the broader final-demand headline series.

Dates are observation/reference-period labels, not publication dates. The cutoff does not recreate information known at that time. Refreshing FRED never resets the verification date of the ISM snapshot.

## Configure Gemini

Set `GEMINI_API_KEY` and `GEMINI_MODEL` in the project-root `.env` file. The file is already created with an empty key. `.env.example` documents the variables.

The backend reads `.env` on each status check and generation request. After editing, reload the dashboard; no server restart is needed. Process environment variables take precedence. Then click **Generate forecasts**. Requests use your Google project quota and billing.

There is no key-entry form or configuration endpoint in the web app. `.env` has owner-only permissions, is excluded from Git, and is never served to the browser. No forecasts are fabricated when the key is absent.

## Forecast method

- Targets are the next monthly period after each latest observation and the next quarter for GDP. A target can be a nowcast when its reference period has already begun or ended but the reading is unpublished.
- Gemini receives up to 36 available readings, explicit gap dates, indicator definitions, retrieval dates, and a persistence benchmark. Missing months are not imputed. Only public macro data is sent.
- Failed refreshes, monthly inputs older than 100 days, quarterly inputs older than 220 days, and histories shorter than 12 observations are excluded. At least six consecutive period pairs are needed for the benchmark; pairs crossing a gap are excluded. Data downloaded more than seven days ago must be refreshed first.
- Payroll levels are derived from the Gemini payroll-change forecast to maintain consistency.
- Persistence carries the last reading forward. Its recent MAE is the mean absolute one-step error over up to 24 preceding pairs on revised data. This is a benchmark, not a Gemini backtest.
- Gemini ranges are **uncalibrated scenarios**, not confidence intervals. Predictive accuracy is not established.
- Responses are validated for complete IDs, exact target dates, finite numbers, ordered bounds, and PMI range limits. Model text is escaped before display.
- Successful forecasts and exact input contexts are saved in `.local/forecasts/`; the latest result is `dashboard/forecast.json`. Changes to downloaded inputs mark saved forecasts as using an earlier snapshot. Forecasts are never silently regenerated.
- Once a target appears, the outcome column shows its latest revised observation and absolute Gemini and baseline errors. This is not a first-release-vintage evaluation.

## Dashboard calculations

Percentile is `100 × count(values <= selected value) / count(values)`, including ties and the selected observation. Each metric uses its own history. The trailing 10-year window excludes observations at or before the same month ten years earlier. Level ranks can reflect long-term growth.

Inflation and M2 use `(current / same month last year − 1) × 100`. Payroll change uses the exact previous month. Rate changes are percentage points. Lines break over missing expected periods. A historical cutoff does not change saved current forecasts; their targets remain explicit.

## Rebuild

`python3 scripts/build_dashboard.py` rebuilds the standalone page from saved current data, template, CSS, and JavaScript. It does not fetch new observations. `dashboard/archive.json` preserves the workbook extract. The `--archive` flag renders the workbook view; rerun without it to restore the current view.

## References

- FRED observations: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- GDP: https://fred.stlouisfed.org/series/A191RL1Q225SBEA
- Monthly Treasury yield: https://fred.stlouisfed.org/series/GS10
- Fed assets: https://fred.stlouisfed.org/series/WALCL
- ISM manufacturing: https://www.ismworld.org/supply-management-news-and-reports/reports/ism-pmi-reports/pmi/august/
- ISM services: https://www.ismworld.org/supply-management-news-and-reports/reports/ism-pmi-reports/services/august/
- Gemini models: https://ai.google.dev/gemini-api/docs/models
- Structured REST output: https://ai.google.dev/gemini-api/docs/generate-content/structured-output
- API key handling: https://ai.google.dev/gemini-api/docs/api-key
