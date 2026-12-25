# Macro Terminal

A high-performance institutional macro trading workstation that bridges live macroeconomic observations with quantitative trading models, cross-border relative valuations, and position sizing.

## Terminal Views & Features

1. **⚡ Trader Cockpit**:
   - **Automated Endogenous Scorecard (USD)**: Translates `Endogenous_Driver_Analysis - USD.xlsx` into an automated quantitative score (-100 to +100) across Growth, Inflation, Employment, and Monetary policy.
   - **Macro Regime Matrix (4-Quadrant SVG Chart)**: Growth momentum vs. Inflation pressures with a 3-month trailing vector trajectory (Reflation, Stagflation, Deflation, Goldilocks).
   - **Tactical Asset Class Playbook**: Real-time cross-asset strategies for Foreign Exchange (FX), Fixed Income/Yield Curve, Equities, and Commodities.

2. **💱 Exogenous FX Matrix**:
   - Translates `Exogenous_Driver_AUD_USD.xlsx` to evaluate cross-border currency pairs (**AUD/USD**, **EUR/USD**, **USD/JPY**).
   - Models relative GDP growth, 10Y sovereign yield spreads (carry incentives), and commodity terms of trade.

3. **📊 Indicator Monitor & Observatory**:
   - 15 macroeconomic indicators with sparklines, percentiles, interactive time-series SVG chart, and Intelligent Engine forward nowcasting.

4. **🧭 Research & Risk Review**:
   - Combines the current deterministic gold-bias model context with journal portfolio risk.
   - Shows expected shortfall, stop-loss risk, exposure concentration, risk-budget checks, review flags, next actions, and an immutable input fingerprint.
   - This view is deliberately not an order generator; AI can explain the record later, but it cannot change the numerical controls.

## Start

Double-click `Start Dashboard.command`, or run `python3 scripts/serve_dashboard.py --open` from the project folder. Open http://127.0.0.1:8765.

## Refresh observations

The Refresh button downloads 12 unique FRED series and produces 13 dashboard indicators. No FRED key is needed for these CSV downloads. Run `python3 scripts/live_data.py` to refresh from a terminal.

ISM manufacturing and services PMI refresh from the official ISM report pages. Each refresh reads the latest 12-month headline history. If a report page is gated, the last verified snapshot in `data/ism_verified.json` is kept. ISM percentiles have only 12 observations; old workbook history is not spliced into this incomplete window.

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
- Once a target appears, the outcome column prefers the ALFRED first-release value when vintages are loaded, otherwise the latest revised observation.

## Dashboard calculations

Percentile is `100 × count(values <= selected value) / count(values)`, including ties and the selected observation. Each metric uses its own history. The trailing 10-year window excludes observations at or before the same month ten years earlier. Level ranks can reflect long-term growth.

Inflation and M2 use `(current / same month last year − 1) × 100`. Payroll change uses the exact previous month. Rate changes are percentage points. Lines break over missing expected periods. A historical cutoff does not change saved current forecasts; their targets remain explicit.

## Rebuild

`npm run build` compiles Electron, builds the frontend modules, and regenerates the standalone page. The frontend entry point is `app.ts`; feature code lives in [`features/`](features/README.md) (plus `core/`, `data/`, `components/`, `shell/`). Edit those TypeScript sources, not the generated HTML or JavaScript. `npm run build:renderer` builds only the browser bundle, and `npm run test:renderer` checks frontend behavior without live providers or AI requests.

`python3 scripts/build_dashboard.py` rebuilds the standalone page from saved current data, template, CSS, and the generated `dist/renderer.js` bundle. It rebuilds that bundle when source files change, requiring Node.js and `npm install` on a fresh setup. It does not fetch new observations. `dashboard/archive.json` preserves the workbook extract. The `--archive` flag renders the workbook view; rerun without it to restore the current view.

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

## Research evidence and forecast accuracy

Search-grounded citations retain the provider's claim-to-source mappings. Background links are listed separately and never assigned to claims by keyword. Reports without grounding, including legacy reports, are labeled unverified. Source grounding does not establish forecast accuracy.

Open **Forecast accuracy** in the calendar to inspect new frozen predictions and recorded outcomes. The first numeric prediction completed before a known release time is retained with its consensus, model, data fingerprint, and evidence status. Re-analysis cannot overwrite it. Predictions finishing after the scheduled release, tentative events, and qualitative estimates are excluded. Historical reports are not retroactively scored.

Actuals come from an explicit calendar-provider actual field when available, or from the **Record actual** form after release. Enter the released number, matching units, and an HTTPS release source URL. Manual source entries are user recorded, not independently verified. The first recorded actual is frozen. When the calendar page is blocked, the fallback prefers the ALFRED vintage on the release date and labels a revised FRED print if that vintage is unavailable. AI post-mortem values never enter the score ledger.

The tracker shows mean absolute error, bias (prediction minus actual), and matched-release comparison with the frozen consensus. Metrics are grouped by exact release title and unit/scale. Small samples do not establish predictive skill.

Before each pre-release estimate the app downloads the leading indicators mapped to that release type from FRED (no key needed) and passes them to the model with their series IDs and dates: ADP and weekly claims before payrolls, petrol and crude before CPI, CPI before PCE, GDPNow before GDP, the regional Fed surveys before manufacturing data, the fed funds rate and short yields before a rate decision. Readings dated after the release are never included. A series that cannot be downloaded is marked unavailable and does not stop the estimate. Copies are cached for six hours in `.local/calendar/leading/`. The model still never sees the consensus.

The gold call for a release with a clean dollar read is a rule: a print above the consensus calls gold down, one below calls it up, reversed for the unemployment rate and jobless claims. The AI estimate against the consensus decides which side applies; the badge tooltip shows both. Oil and gas inventories, speeches and statements keep the model's own call. Each frozen call is graded once, 75 minutes after the release, by the indicative XAU/USD move from the release time to 60 minutes later (15-minute candles, so only releases from the last 25 days can be graded).

The scorecard above the tables splits estimates by evidence: web-grounded, with fetched indicators, no inputs, and earlier estimates that saw the consensus. For each it shows how often the estimate was closer to the actual than the consensus, how often the actual landed on the side of the consensus the estimate leaned to, and how often the gold call matched the move, each with a 95% range. Below 30 graded calls a hit rate is not evidence of skill. Outcomes are stored locally in `.local/calendar/accuracy.json` with locked, atomic updates. No paid AI request is needed to view or score outcomes.

## Workspace layout

The tab bar under the top bar lists the views in three groups, Macro, Gold and Review, with keys 1–7 opening them in that order. The top bar shows the brand, the data-freshness status, the market clocks and the search, Refresh, alerts, theme and shortcut buttons. The status button next to the brand it opens Data sources & freshness at the bottom of Overview. On Overview the FX and rates headline cards show the playbook headline for the regime in the Regime card and follow the what-if simulation. Forecast accuracy is below the calendar; AI forecasts expand beneath the indicator workspace. Both dark and light themes use neutral surfaces, consistent table spacing, and keyboard focus outlines. Core header controls remain visible without the remote icon library; typography uses local font fallbacks without a blocking font download.


### How AI claims are checked

Every AI feature follows one rule before its text reaches the screen. A claim is shown as fact only when it was checked against the official page it cites or against the app's own live data, with that source beside it. Anything that cannot be checked is marked ⚠️ and never presented as fact. `py/macro_terminal/briefs/claim_check.py` does the checking for every feature, and `components/claims.ts` shows the result the same way everywhere:

- **✓ with a source** (such as "✓ figures: app data" or "✓ quote found"): checked. For prose, every number in the sentence matches a number in the data the AI was given, allowing for rounding and unit changes. For quotes, the excerpt is in the cited document word for word. A figure check confirms the numbers, not the reasoning around them.
- **⚠️**: not checked, with the reason on hover. A specific failure, such as a number that is not in the data, is printed beside it. A sentence with no number and no quote is interpretation and is always ⚠️.
- **⚠️ Estimate**: a prediction, which cannot be checked until the number is released. The accuracy tracker grades it afterwards.

Where it applies: the Fed brief (quotes against the crawled Fed documents), calendar research (web-grounded paragraphs, or figures against your indicators and the event's consensus and previous reading; the prediction sections are estimates; after release, the AI's "actual value" is compared with the actual the calendar recorded), indicator nowcasts (estimates, with the reason and risk text checked against the observed series), technical analysis (the bias is an estimate; the summary and zone reasons are checked against the candles and calculated levels), why gold moved, the morning brief and release summaries (figures against their inputs), and headline impact notes (opinions, always ⚠️). Reports saved before checking existed are marked when they load: only web-grounded paragraphs count as checked.

### Fed page

**Fed** (key `=`, in the Macro group) gathers the Federal Reserve in one place, from free official sources: FRED and federalreserve.gov. `scripts/fed.py` builds it and caches it for 6 hours; the refresh button fetches again. Each series fails on its own: a missing series shows as unavailable, and the page fails only when no FRED series downloads at all.

- **Fed brief**: `scripts/fed_brief.py` reads the internet for the page and caches the result for 6 hours; Read sources again fetches it now. It reads from federalreserve.gov: the latest two FOMC statements, the latest minutes, the latest Beige Book summary and up to four recent policy speeches. It also reads Fed headlines from Reuters, AP, CNBC, Bloomberg, WSJ and the FT through Google News; those are titles only. The tab shows what changed word by word between the last two statements (and the vote), and the list of sources read. Gemini then writes a brief from those documents only, with web search off. It writes a headline, the Committee's lean, key points and what to watch. Each item names one document and copies a verbatim quote from it. The app checks every quote against the downloaded text. An item whose quote is not there is flagged, with the closest real sentence from that document. The brief is written once on opening the page when the Fed documents changed or it is over a day old; after that, only through Rewrite brief. It needs a Gemini key; the diff and sources do not.
- **Policy & pricing**: target range, effective rate and interest on reserves, the last move, and ten years of the range against the effective rate. Meeting odds are settlement-implied cut/hold/hike probabilities for each upcoming FOMC meeting, computed from CME 30-day fed funds futures with the published FedWatch method. A cash-market check still shows each Treasury yield minus the effective rate; that spread includes term premium, so it is a rough read, not the meeting odds. Policy rules: the Taylor (1993) and balanced-approach rules, with every input shown. r* is the FOMC longer-run median minus 2%, and the output gap is 2 × (CBO natural rate − unemployment). Then the FOMC meeting calendar, with projection meetings marked.
- **Dual mandate**: core and headline PCE inflation against the 2% target (year on year, 3- and 6-month annualised), and unemployment against CBO's natural rate. Inflation expectations: 5y5y breakeven and Michigan 1-year.
- **Projections**: the latest Summary of Economic Projections medians by year, plus the longer-run rate.
- **Balance sheet**: total assets, Treasuries, MBS, bank reserves, reverse repo and the TGA in US$ billions, with 13- and 52-week changes and the peak.
- **Statements & speeches**: the Fed press-release and speech RSS feeds, and Fed events in the saved calendar week.
- **Gold on FOMC days**: how much gold and the dollar moved on past decision days against an ordinary day. Descriptive only.

### Live gold technical analysis

The gold feed connects automatically and polls every 60 seconds, retrying after errors. XAUS supplies indicative OHLC history via its Yahoo Finance chart proxy; prices may differ from broker XAU/USD quotes. The 4h timeframe aggregates complete hourly bars in UTC.

Drag the chart horizontally and vertically, scroll or use zoom controls, and reset to the latest candles. Technical analysis starts only when **Analyze & mark POI** is clicked. It calculates confirmed 2-left/2-right pivots, support/resistance, three-bar fair value gaps and ATR in Python. The AI selects and explains calculated candidates; zone prices and source candles come from calculations. Closed higher-timeframe bars are cut off at the requested analysis time. Unavailable context is explicitly reported. These rules and qualitative confidence do not establish predictive accuracy.

### Daily briefing and data sources

Overview combines the rule-based macro regime and USD score, largest score contributions and period changes, upcoming scheduled releases from the available calendar feed, and the latest requested gold analysis. It flags conflicting macro and higher-timeframe gold signals. The macro cutoff and active simulations are labeled. Calendar and gold remain current feeds rather than historical reconstructions.

Data-source labels distinguish retrieval/verification time from the reference period. Refresh failures, older observations, missing retrieval metadata, manual snapshots and retrievals older than seven days are identified. Overview contains the complete source table; Indicators and the USD scorecard carry the same status badges.

Relative value shows XAU/USD only. The page keeps the live monthly long/cash call and adds the live chart price when the feed is up, otherwise the fresher of the XAUS daily close or COMEX GC=F, labelled with its source, plus 1-day, 1-week and 1-month moves from that same series, the v2 rule checklist, a macro direction lean from liquidity, real yields and the dollar, real-rate fair value and gap, the copper/gold ratio, real yield, dollar, GVZ and VIX, gold COT, net liquidity, and the latest daily driver decomposition. Those figures come from the same feeds as Markets. The COMEX gold futures block shows the liquid month, delayed last, settlement, volume, open interest, roll status, and the active month curve, from the cme-gold feed. A missing feed stays labelled unavailable. The v1 driver list, out-of-sample model stats and the policy-rate slider stay in About this data. The slider changes an explicitly hypothetical v1 rate assumption and does not generate a gold price target. AUD/USD, EUR/USD and USD/JPY cards have been removed.

### App-wide accuracy dashboard

The **Accuracy** tab (shortcut 6) combines calendar accuracy, indicator forecast outcomes and descriptive technical zone interactions. Reading it does not request AI generation. Calendar outcomes retain the existing frozen pre-release ledger and its provider/user-source limitations.

New indicator forecasts freeze the first estimate and persistence baseline per indicator and target period. Targets already present in input data are excluded. The tracker freezes the first subsequent downloaded observation it sees; this may already contain revisions, so it is not guaranteed first-release data. MAE and bias are grouped by indicator and units; derived payroll levels are labeled. Legacy forecasts are excluded from retrospective scoring. Refresh outcomes after downloading new observations to record newly available targets.

Each requested gold analysis saves an immutable snapshot. Subsequent live feed requests for the same timeframe evaluate closed candles starting after analysis completion. The tracker records zone touches and closes beyond invalidation boundaries without assuming intrabar ordering or trade profitability. Coverage gaps, including periods when the app is offline, are flagged. The latest 50 snapshots and 100 indicator outcomes are displayed; all records remain in `.local/analytics/outcomes.json` under locked atomic writes.

Macro regime, USD scorecard, gold macro context and playbooks remain unscored. There is no combined accuracy percentage. Reload the browser after UI changes; restart Electron after preload or IPC changes.

### Personal workspace and score explanations

**My workspace** (shortcut 7) saves a macro watchlist, a preferred gold-chart timeframe, and optional high-impact release reminders. The watchlist appears in Overview and links directly to each indicator or the preferred gold chart. Reminders are in-app messages, evaluated while the terminal is open; stale schedules are excluded and reminders are deduplicated in local browser storage. No background notification delivery is provided.

The scorecard shows each driver's reference period and previous-period change on its row; expand a row with ▸ for its formula, group weight, and contribution to the USD total. All individual scores are clamped to −10…+10. Contribution calculations use the full available group even when rows are filtered. Active growth/inflation simulations are labeled because observed row contributions do not reproduce the simulated total. GDP is labeled annualized rather than year-over-year.

Calendar **Actual** and **Surprise** columns use provider values. Forex Factory's free weekly JSON supplies the schedule, consensus and previous readings; its public calendar page supplies released actuals without an API key. When that page is blocked (common on Cloud Run), known USD prints are filled from FRED. While a recent timed release is still pending, the backend rechecks about every 15 seconds; otherwise about every two minutes. The open calendar polls the backend every 15 seconds (faster while `pendingActuals` is set) and on focus, and keeps hunting in the background after a print even if you switched views. Provider publication delays can still leave rows Pending briefly; this is not a guaranteed tick-by-tick feed.

Results are matched by currency, exact event name and UTC release timestamp. Future, leaked, tentative and all-day readings are excluded from automatic actuals. Released events remain visible by default. Missing results show **Pending** after the scheduled time, and source failures preserve already received results with a status message. If the provider changes its page format or blocks access, results remain pending; no access bypass or AI-generated replacement is used. The source link and retrieval time are available on each actual. AI post-release research is labeled separately and does not populate the Actual column.

Surprise is actual minus consensus with compatible units; percentages are expressed as percentage-point differences. Scaled counts such as K and M are normalized. Missing or incompatible inputs show a dash. The first observed provider actual is frozen for forecast scoring; later values displayed in the calendar may include revisions. The feed does not supply verified first-release vintages or post-release market-price reactions.

### Export an event analysis

Open an event's **View Details** or **Post-Mortem**, then choose **Export Excel** or **Export PDF**. Desktop exports open a native Save dialog; browser exports download the file. A saved analysis is required, and exporting never generates another AI report or refreshes the provider feed.

Both formats include the scheduled release, previous and consensus readings, AI estimate, latest locally saved calendar actual, AI-reported actual labeled separately, outcome, gold direction, full research text and source links. Timestamps include their timezone. Existing evidence warnings and the distinction between grounded references and background reading are retained. Excel prose is stored as literal text; PDF reports wrap and paginate longer analyses.

Python dependencies are listed in the project-root `requirements.txt`; install them with `python3 -m pip install -r requirements.txt` on a new setup. Fully quit and reopen Electron after updating the export bridge; reloading its window does not update the main process. Restart the local Python server after updating browser routes.

Export regression checks use `requirements-dev.txt` for PDF readback: `python3 -m unittest discover -s scripts -p 'test_analysis_export*.py'`, `node .local/scripts/verify_analysis_export_ipc.js`, and `node .local/scripts/verify_calendar_ui.js`.

### Paper-trading journal

Record simulated XAU/USD trades in USD per troy ounce and quantities in troy ounces. **Journal this analysis** links a new entry to a saved technical snapshot. The snapshot must exist and have completed before the recorded entry. Linked metadata is copied into the trade record; future analyses cannot change it. Manual entries without an analysis are also supported.

Record an exit price, exit time, total additional costs, and exit notes. Prices should already include intended spread/slippage; only additional costs belong in the cost field to avoid double counting. Net result is `(exit − entry) × ounces × direction − additional costs`, with direction +1 for long and −1 for short. Closed records are frozen; exit time cannot precede entry. Journal totals describe manually recorded paper trades, not validated live strategy performance or AI accuracy. CSV export includes analysis IDs and protects free-text cells against spreadsheet formula injection.

Preferences and trade records are stored locally in `.local/workspace/journal.json` with locked atomic writes. Browser and Electron share the same workspace. Nothing is sent to a broker or an AI provider by these workspace actions. Restart Electron after updating IPC/preload; reload browser pages after UI changes.

### Research & Risk Engine

The `research-risk` feed is a deterministic review snapshot built from the local trade journal, the risk model, and the cached gold-bias-v2 result. It records the engine version, generated time, source list, and SHA-256 input fingerprint. Expected shortfall is withheld until at least 50 common daily observations exist; stop-loss risk excludes missing or incorrectly placed stops and raises a review flag. Supplying `equity` and `riskBudgetPct` as feed input enables a portfolio budget check. The engine never creates an order, entry, target, or size recommendation.
