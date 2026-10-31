# Kairos Macro Terminal

Desktop macro trading workstation (Electron + TypeScript UI, Python backend). It pulls live FRED macro data, scores the USD, tracks a gold bias with monthly accuracy scoring, runs an economic calendar, and generates Gemini forecasts.

Full feature and methodology notes: [`electron/ui/README.md`](electron/ui/README.md).

## Setup

Requires Node.js and Python 3.

```sh
npm install
python3 -m pip install -r requirements.txt        # runtime
python3 -m pip install -r requirements-dev.txt    # tests (PDF readback)
cp .env.example .env                              # then fill in values
```

The local SQLite database `data/quantra.db` is not tracked in git; it is created automatically on first run.

## Run

```sh
npm start            # builds everything, then launches Electron
```

Browser-only alternative: `python3 scripts/serve_dashboard.py --open` (http://127.0.0.1:8765). Refresh FRED data from a terminal with `python3 scripts/live_data.py`.

## Environment variables (`.env`)

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Google Gemini API key for forecasts and analysis. Optional; without it no forecasts are generated. |
| `GEMINI_MODEL` | Gemini model name, e.g. `gemini-flash-lite-latest`. |

`.env` is git-ignored and never served to the browser. Process environment variables override it.

## Build and test

```sh
npm run build                 # scripts, Electron main/preload, renderer bundle, standalone dashboard
npm run test:renderer         # frontend behaviour checks (no network or AI calls)
python3 -m pytest -q scripts  # Python tests (offline; use a frozen data fixture)
```

`electron/main.js`, `electron/preload.js`, `electron/ui/dist/` and `.local/scripts/` are build outputs; edit the `.ts` sources instead.
