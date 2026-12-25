# Frontend modules

Edit these TypeScript source modules rather than generated JavaScript or `index.html`.
`../app.ts` imports the public feature functions, registers view callbacks, and starts
the application. It contains no feature rendering or calculation logic.

| Directory | Responsibility |
| --- | --- |
| `core/` | Shared state, DOM access, formatting, notifications, source health |
| `shell/` | Navigation, keyboard shortcuts, theme, clocks, timestamps |
| `macro/` | Indicator summaries, USD scoring, macro regime calculations |
| `overview/` | Cockpit, scorecard, regime chart, playbooks, daily briefing |
| `indicators/` | Indicator table, charts, filtering, CSV export |
| `forecasts/` | Forecast display, backend connection, refresh/generation controls |
| `gold/` | Monthly bias, XAU/USD desk with labelled gold price backup and COMEX futures block, live technical chart and POIs |
| `calendar/` | Feed, calendar table, research formatting/actions, report modal/export, accuracy |
| `analytics/` | App-wide accuracy dashboard |
| `workspace/` | Watchlist, reminders, paper journal, CSV export |

Each feature keeps its controls with its rendering functions. Shared mutable values
live in `core/state.ts` and `calendar/state.ts`; request and modal state stay in the
feature that owns them. Imports initialize declarations only. Timers, DOM listeners,
and public `window` actions are installed by explicit `init...` calls in `app.ts`.
Navigation, calendar polling, and research completion receive callbacks from the
entry point so they do not import the views they trigger.

Run `npm run build:renderer` to typecheck and bundle the modules into
`../dist/renderer.js`. This ignored build artifact is embedded in the standalone HTML
by `scripts/build_dashboard.py`, preserving browser and Electron operation without
runtime imports or a development server. The old `app.js` is no longer used.

Run `npm run build` to regenerate the complete application, or
`npm run test:renderer` for isolated renderer regression checks. Existing renderer
code retains its previous type-checking exemptions where applicable; this refactor
does not change analysis, scoring, or persistence rules.
