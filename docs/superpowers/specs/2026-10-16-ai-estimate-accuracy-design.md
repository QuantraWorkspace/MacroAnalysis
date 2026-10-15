# AI release estimates, phase 1: honest predictions

Date: 2026-10-16 · Status: decisions approved by the user (2026-10-16); implemented on branch `feat/blind-ai-estimates`

## Goal

Make the calendar's "AI estimate" trustworthy: stop it echoing the consensus, record how each estimate was produced, and score it in a way that cannot flatter it. This phase changes only Python (`economic_calendar.py`, `accuracy.py`) and their tests. The UI that displays the new numbers is phase 2 and waits for the UI redesign, which edits the same files.

## Evidence (from the user's own ledger, 2026-10-16)

- 18 recorded predictions, all `groundingStatus: unverified`, all from `gemini-flash-lite-latest`.
- 27 of 43 saved research reports ran with no web-search queries at all: `call_research` quietly falls back to a no-search call when the search tool returns 400 or 429.
- In 10 of 14 scored releases the AI number equals the consensus exactly. The prompt states the consensus, so the model anchors on it. Of the 4 that differed, the AI was closer in 3 and further in 1: too few to show any skill.
- The prompt both asks for a "bias adjustment based on the trailing error audit" and says "do not change model weights based on this small sample".

## Decisions (user)

1. **When search is unavailable:** keep the estimate, label it unverified, and score it separately from grounded estimates. Nothing stops working.
2. **Consensus:** blind forecast. The model never sees the consensus.

## Design

### 1. Blind request (`economic_calendar.py`)

- New pure function `blind_event(event)`: a copy of the event without `consensus` and `actual`. It is the only event data sent to the model.
- New pure function `build_research_request(event, context, now)` returns `(system_prompt, contents)`; `call_research` uses it. The prompt:
  - states the previous reading and says plainly that the market consensus is not provided and must not be looked up or cited;
  - drops the "Market Expectations" source bullet, the "Likely outcome vs consensus" section and the trailing post-mortem block;
  - drops the "bias adjustment" step, replacing it with a sensitivity note (which single input would move the estimate most);
  - describes USD scenarios relative to the model's own estimate and the previous reading, not to consensus.
- `PROMPT_VERSION = 2`. The result carries `promptVersion`.
- `get_trailing_post_mortems_for_event` has no remaining caller and is removed.

### 2. Record how the estimate was produced

- `call_research` returns `searchUsed`: true only when the search-grounded call succeeded, false when it fell back to the direct call.
- `accuracy.freeze` stores three new fields on the ledger row: `promptVersion`, `searchUsed` and `previous`. Existing rows lack them and are treated as `promptVersion` 1 (consensus was in the prompt).

### 3. Honest scoring (`accuracy.py`)

Every ledger row belongs to one cohort:

| Cohort id | Rule | Meaning |
|---|---|---|
| `blind-grounded` | `promptVersion >= 2` and `groundingStatus == 'grounded'` | the headline number |
| `blind-unverified` | `promptVersion >= 2` and not grounded | blind, but no verified sources |
| `legacy` | `promptVersion < 2` or missing | consensus was in the prompt; not comparable |

`report()` keeps `events`, `groups`, `scored` and `pending` unchanged (each event gains `cohort`) and adds `cohorts` (always the three above, in that order) and `minIndependent` (30). Each cohort summary has:

- `scored`, `pending`
- `echo`: scored rows where the estimate equals the consensus
- `independent`: scored rows with a consensus and an estimate that differs from it
- `actualEqualsConsensus`: independent rows where the actual landed exactly on the consensus (the direction is undefined, so they are excluded from the hit rate)
- `directionN`, `directionHits`, `hitRate`, `hitLow`, `hitHigh`: did the estimate lean the same way as the actual relative to the consensus, with a 95% Wilson interval
- `closer`, `further`, `tie`: absolute error of the estimate against the absolute error of the consensus, over scored rows with a consensus
- `enough`: `directionN >= minIndependent`

Units must match as in the existing scoring; rows with mismatched units are ignored by the new counters, as they are by the existing ones.

## Not in this phase

The UI, a stronger model, repeated runs, real data feeds (such as the Cleveland Fed inflation nowcast), and scoring the gold-direction call. Known limitation: with search on, the model could still find the consensus by itself. The prompt forbids it, and the saved `searchQueries` make it auditable.

## Tests (written first)

`test_accuracy.py`: `test_freeze_records_prompt_version_search_and_previous`, `test_legacy_rows_without_new_fields_are_cohort_legacy`, `test_cohorts_split_blind_grounded_unverified_and_legacy`, `test_echo_independent_and_direction_counts`, `test_wilson_interval_and_evidence_gate`.

`test_economic_calendar.py`: `test_research_request_never_contains_the_consensus`, `test_research_prompt_has_no_bias_adjustment_or_trailing_history`, `test_search_fallback_is_recorded`, `test_research_freezes_blind_prompt_version_and_search_flag`.

## Rollout

No migration. The 18 existing rows stay as the `legacy` cohort. New estimates are blind from the first request after merge. Nothing is called against the paid API by the tests.
