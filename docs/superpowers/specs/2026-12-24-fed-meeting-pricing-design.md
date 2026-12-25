# Fed meeting-dated pricing

Date: 2026-12-24

## Goal

Show FOMC meeting cut / hold / hike odds on the Fed page, computed from free CME 30-day fed funds futures settlements with the published FedWatch method.

## Data

- CME public settlements for product 305 (ZQ), walked back to the latest session with prices.
- Fetch with the app user agent. Browser-like agents were blocked.
- Existing FOMC decision dates, `DFEDTARU` / `DFEDTARL`, and `DFF`.
- If CME is empty or blocked, keep the last good snapshot and mark the block stale. Never invent odds.

## Math

Implied monthly EFFR = `100 - settlement`. Meeting months are unblended by days before and after the decision day (decision day counts as pre-change). Non-meeting months anchor the path. Each meeting splits into two adjacent 25 bp outcomes. Later meetings convolve those splits. Labels are the current target range shifted by cumulative 25 bp moves.

Ease / hold / hike for a meeting are the aggregated probabilities that the post-meeting range is below / equal / above the current target.

## UI

On Fed → Policy & pricing, add a meeting table above the existing yield table. Change the hero tile from the 1-year yield proxy to next-meeting odds. Keep the yield table as a cash-market check, still labeled as a rough read.

## Failure

If settlements or the calendar are missing, the meeting block says unavailable. The rest of the Fed page still loads.

## Tests

Pin the CME September 2022 worked example (10% / 90%). Pin settlement parsing and ease/hold/hike aggregation. No live network in unit tests.
