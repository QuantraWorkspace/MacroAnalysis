# AI estimate accuracy, phase 2: show it in the app Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show, inside the app, whether the AI release estimates add anything beyond the consensus, using the scoring added in phase 1.

**Architecture:** The Python accuracy report already returns `cohorts` and `minIndependent`, and the app passes the calendar report straight through, so this is display only. `app.ts` gains four small functions (`parseNumeric`, `compareWithConsensus`, `estimateVerdict`, `estimateCheckHtml`) and uses them in three places: the calendar's "Forecast accuracy" panel, the Accuracy tab's Economic calendar section, and a note under each AI estimate in the calendar table. A stand-in for the Electron data bridge in the check harness lets the checks run without a backend.

**Tech Stack:** TypeScript compiled to `app.js` with `tsc` 7, plain CSS, headless Electron checks, Python 3 apply scripts.

**Spec:** `docs/superpowers/specs/2026-10-16-ai-estimate-accuracy-design.md` (phase 1, already merged). The display design is below.

---

## What it shows

1. **A block titled "Does the AI estimate add anything beyond the consensus?"** at the top of the calendar's Forecast accuracy panel and in the Economic calendar section of the Accuracy tab. It has one plain sentence, then a table of the three estimate groups (blind and grounded, blind and unverified, earlier), then notes.
   - Nothing graded yet: "No blind estimate has been graded yet. New estimates are made without seeing the consensus; their results appear here after each release."
   - Too few calls: "Not enough evidence yet: 3 of 30 independent graded calls from grounded, blind estimates."
   - Enough calls: the share that leaned the right way with its 95% interval, then one of "above chance for past releases; it does not predict future accuracy", "below chance", or "The interval includes 50%, so there is no evidence the estimates beat a coin flip."
   - Your earlier estimates are explained from the real counts: "Earlier estimates (14 scored) were made with the consensus in the prompt, and 10 of those 14 equal it exactly."
2. **A note under each AI estimate in the calendar table:** "Same as consensus", or the difference such as "+0.1% vs consensus" or "-20K vs consensus". Estimates made while web search was unavailable say "Unverified · web search was unavailable"; older reports keep "Unverified analysis".
3. **The AI estimate column is widened from 120px to 136px** so the note fits on one line.

## Read this first

**Depends on two merged changes.** The redesign (`docs/superpowers/plans/2026-10-15-terminal-ui-redesign.md`, the check harness and the new calendar column widths) and phase 1 (the Python scoring, merged on 2026-10-16). Task 0 stops if either is missing.

**Verified.** These steps were replayed in order on a copy of the redesigned UI: 78 checks before, 78 after the harness step, the new group failing, then 93 of 93. I also saw the result in a live preview wired to the real backend and ledger.

**Conventions** (same as the redesign plan)

- Run every command from the repository root.
- Run the checks with: `env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs`. The command exits 1 if any check fails.
- After editing `electron/ui/app.ts`, recompile with: `node_modules/.bin/tsc --ignoreConfig electron/ui/app.ts --target ES2022 --module commonjs --lib ES2022,DOM --skipLibCheck`
- If an apply script stops with an assertion, edits made earlier in the same script may already be written. Run `git checkout -- electron/ui scripts` to return to the last commit, compare the text named in the message with the current file, and report the difference. Do not loosen an assertion.
- Stage only the files listed in each commit step. Never use `git add -A`, and never stage `data/quantra.db`.
- `electron/ui/index.html` is generated; Task 3 regenerates it.

## File structure

| File | Change | Responsibility |
|---|---|---|
| `scripts/ui_harness.cjs` | modify | `electronApi` option: a stand-in for `window.electronAPI` returning fixture data. |
| `scripts/verify_ui_redesign.cjs` | modify | One new check group, `estimateAccuracyChecks` (15 checks). |
| `electron/ui/app.ts` | modify | The four functions, the three places that use them, and two helpers exposed on `quantraTerminal` for the checks. |
| `electron/ui/app.js` | regenerate | Compiled from `app.ts`. |
| `electron/ui/style.css` | modify | `.estimate-check`, `.estimate-verdict`, `.estimate-table`, `.cal-vs-consensus`. |
| `electron/ui/template.html` | modify | AI estimate column 120px to 136px. |
| `electron/ui/index.html` | regenerate (Task 3 only) | Built by `scripts/build_dashboard.py`. |

---

## Task 0: Preconditions

- [ ] **Step 1: Confirm the redesign is merged**

```bash
ls scripts/ui_harness.cjs scripts/verify_ui_redesign.cjs
grep -c 'class="sidebar"' electron/ui/template.html
env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
```

Expected: both files listed, `1`, and `78/78 checks passed`.

If any of that is missing or fails, **stop and tell the user**: this plan edits code and checks that the redesign creates.

- [ ] **Step 2: Confirm phase 1 is merged**

```bash
python3 scripts/economic_calendar.py accuracy | python3 -c "import json, sys; r = json.load(sys.stdin); print(len(r['cohorts']), r['minIndependent'])"
```

Expected: `3 30`. (This reads the real ledger the same way the app does and writes nothing new.)

- [ ] **Step 3: Branch**

```bash
git status --short
git switch -c ui/ai-accuracy
```

Expected: `git status` shows nothing (or only this plan under `docs/`); then `Switched to a new branch 'ui/ai-accuracy'`. If other files appear, uncommitted work that is not part of this change is present: **stop and tell the user**. Commit the plan with `git add docs/superpowers/plans/2026-10-16-ai-estimate-accuracy-ui.md` and a `docs(ui):` message.

---

## Task 1: Let the checks stand in for the Electron data bridge

**Files:**
- Modify: `scripts/ui_harness.cjs`

The real app reads data through `window.electronAPI`, which only exists in Electron with the preload script. The harness now accepts `electronApi`, a map from method name to the JSON it should return (`getEventResearch` maps an event id to its saved report); any other method returns an error object, as the real bridge does.

- [ ] **Step 1: Apply the change**

```bash
python3 - <<'PY'
from pathlib import Path

def edit(path, old, new):
    p = Path(path)
    text = p.read_text()
    assert text.count(old) == 1, f'{path}: expected exactly 1 match, found {text.count(old)} for: {old[:70]!r}'
    p.write_text(text.replace(old, new))

H = 'scripts/ui_harness.cjs'

edit(H, 'function composePreview() {', '''// Stand-in for the Electron preload bridge (window.electronAPI). `fixtures` maps a method name to the JSON it
// returns; getEventResearch maps an event id to its saved report. Any other method returns an error object,
// as the real bridge does when a service is unavailable.
function electronApiStub(fixtures) {
  return `<script>(() => { const fixtures = ${JSON.stringify(fixtures)}; window.electronAPI = new Proxy({
    isElectron: true, platform: 'darwin',
    getEventResearch: async id => (fixtures.getEventResearch || {})[id] || null,
  }, { get(target, key) {
    if (key in target) return target[key];
    if (typeof key === 'string' && key in fixtures) return async () => JSON.parse(JSON.stringify(fixtures[key]));
    return async () => ({ error: 'not available in checks' });
  } }); })();</script>`;
}

function composePreview({ electronApi = null } = {}) {''')
edit(H, ".replace('<head>', () => '<head>' + errorGuard);", ".replace('<head>', () => '<head>' + errorGuard + (electronApi ? electronApiStub(electronApi) : ''));")
edit(H, "async function openWindow({ width = 1440, height = 900, theme = 'dark', desktop = false } = {}) {",
        "async function openWindow({ width = 1440, height = 900, theme = 'dark', desktop = false, electronApi = null } = {}) {")
edit(H, 'await win.loadFile(composePreview());', 'await win.loadFile(composePreview({ electronApi }));')
print('p2 harness applied')
PY
```

Expected output: `p2 harness applied`.

- [ ] **Step 2: Run the checks**

```bash
env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
```

Expected: no `FAIL` lines and `78/78 checks passed` (nothing uses the new option yet).

- [ ] **Step 3: Commit**

```bash
git add scripts/ui_harness.cjs
git commit -m "test(ui): let checks stand in for the Electron data bridge" \
  -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

## Task 2: The estimate accuracy block and the notes under AI estimates

**Files:**
- Modify: `scripts/verify_ui_redesign.cjs`, `electron/ui/app.ts`, `electron/ui/app.js`, `electron/ui/style.css`, `electron/ui/template.html`

- [ ] **Step 1: Add the failing checks**

The group covers: the two pure helpers, six verdict cases, the calendar panel, the Accuracy tab, the three kinds of estimate cell, the column widths, and no uncaught errors.

```bash
python3 - <<'PY'
from pathlib import Path
p = Path('scripts/verify_ui_redesign.cjs')
s = p.read_text()
FUNC = r'''
// Estimate accuracy block, the "vs consensus" note on AI estimates, and the helpers behind them.
async function estimateAccuracyChecks({ check, openWindow, run, wait }) {
  const BASE = { scored: 0, pending: 0, echo: 0, independent: 0, actualEqualsConsensus: 0, directionN: 0, directionHits: 0,
    closer: 0, further: 0, tie: 0, hitRate: null, hitLow: null, hitHigh: null, enough: false };
  const cohortSet = (grounded = {}, unverified = {}, legacy = {}) => [
    { id: 'blind-grounded', label: 'Blind, grounded', ...BASE, ...grounded },
    { id: 'blind-unverified', label: 'Blind, unverified', ...BASE, ...unverified },
    { id: 'legacy', label: 'Earlier (consensus was in the prompt)', ...BASE, ...legacy },
  ];
  const LEGACY = { scored: 14, pending: 9, echo: 10, independent: 4, directionN: 4, directionHits: 3, closer: 3, further: 1, tie: 10, hitRate: 0.75, hitLow: 0.3, hitHigh: 0.95 };
  const reportOf = cohorts => ({ events: [], groups: [], scored: 14, pending: 9, minIndependent: 30, cohorts });
  const analyticsOf = report => ({ calendar: report, indicators: { groups: [], events: [], scored: 0, pending: 0 }, technical: { total: 0, events: [] } });

  const when = new Date(Date.now() + 6 * 3600 * 1000);
  const eventRow = (id, consensus) => ({ id, title: 'Non-Farm Employment Change', currency: 'USD', date: when.toISOString(), dateET: when.toISOString().slice(0, 10), timeKnown: true, impact: 'High', consensus, previous: '100K', actual: '' });
  const [idA, idB, idC] = ['a', 'b', 'c'].map(letter => letter.repeat(24));
  const saved = (predicted, extra) => ({ research: { predictedValue: predicted, blocks: [{ kind: 'paragraph', text: 'Test report.' }], goldDirection: 'Neutral (Sideways)', isPostRelease: false, evidenceVersion: 1, ...extra } });

  const win = await openWindow({ electronApi: {
    getAccuracy: reportOf(cohortSet({}, {}, LEGACY)),
    getAnalytics: analyticsOf(reportOf(cohortSet({}, {}, LEGACY))),
    getCalendar: { events: [eventRow(idA, '120K'), eventRow(idB, '120K'), eventRow(idC, '0.3%')], fetchedAt: new Date().toISOString(), source: 'Fixture', stale: false },
    getEventResearch: {
      [idA]: saved('100K', { groundingStatus: 'unverified', searchUsed: false }),
      [idB]: saved('120K', { groundingStatus: 'grounded', searchUsed: true }),
      [idC]: saved('0.4%', { groundingStatus: 'unverified' }),
    },
  } });

  // Pure helpers, exposed on window.quantraTerminal like the existing calendarSurprise.
  const pairs = [['100K', '120K'], ['120K', '120K'], ['0.4%', '0.3%'], ['0.3%', '0.2%'], ['$1.2B', '$1.0B'], ['100K', '0.3%'], ['Hawkish', '120K'], ['', '120K']];
  const compared = await run(win, `${JSON.stringify(pairs)}.map(([prediction, consensus]) => quantraTerminal.compareWithConsensus(prediction, consensus))`);
  check('estimate vs consensus: difference in the estimate\'s own unit, blank when not comparable',
    JSON.stringify(compared) === JSON.stringify(['-20K vs consensus', 'Same as consensus', '+0.1% vs consensus', '+0.1% vs consensus', '+$0.2B vs consensus', '', '', '']), JSON.stringify(compared));

  const verdictOf = cohorts => run(win, `quantraTerminal.estimateVerdict(${JSON.stringify(cohorts)}, 30)`);
  const cases = [
    ['nothing graded yet', cohortSet(), 'neutral', /No blind estimate has been graded yet/],
    ['only unverified blind estimates graded', cohortSet({}, { scored: 2 }), 'neutral', /No grounded blind estimate has been graded yet\. 2 blind estimates made without verified sources are shown separately/],
    ['too few independent calls', cohortSet({ scored: 5, directionN: 3, directionHits: 2, hitRate: 2 / 3, hitLow: 0.21, hitHigh: 0.94 }), 'caution', /Not enough evidence yet: 3 of 30 independent graded calls/],
    ['enough calls, interval above 50%', cohortSet({ scored: 40, directionN: 30, directionHits: 24, hitRate: 0.8, hitLow: 0.63, hitHigh: 0.9, enough: true }), 'above', /80% of 30 independent calls \(95% interval 63%–90%\)\. That is above chance for past releases; it does not predict future accuracy/],
    ['enough calls, interval includes 50%', cohortSet({ scored: 40, directionN: 30, directionHits: 16, hitRate: 0.53, hitLow: 0.36, hitHigh: 0.7, enough: true }), 'unclear', /The interval includes 50%, so there is no evidence the estimates beat a coin flip/],
    ['enough calls, interval below 50%', cohortSet({ scored: 40, directionN: 30, directionHits: 6, hitRate: 0.2, hitLow: 0.1, hitHigh: 0.37, enough: true }), 'below', /That is below chance/],
  ];
  for (const [name, cohorts, tone, pattern] of cases) {
    const verdict = await verdictOf(cohorts);
    check(`verdict (${name})`, verdict.tone === tone && pattern.test(verdict.text), JSON.stringify(verdict));
  }

  // Calendar: Forecast accuracy panel.
  await run(win, "quantraTerminal.switchView('calendar')");
  await run(win, "document.getElementById('calendar-accuracy-panel').open = true");
  await wait(900);
  const panel = await run(win, `(() => {
    const block = document.querySelector('#accuracy-content .estimate-check');
    return { exists: Boolean(block), rows: block ? [...block.querySelectorAll('.estimate-table tbody tr td:first-child')].map(td => td.textContent.trim()) : [],
      tone: block?.querySelector('.estimate-verdict')?.dataset.tone, note: block?.textContent.replace(/\\s+/g, ' ') || '' };
  })()`);
  check('calendar panel: shows the three estimate groups under a verdict', panel.exists && panel.tone === 'neutral'
    && JSON.stringify(panel.rows) === JSON.stringify(['Blind, grounded', 'Blind, unverified', 'Earlier (consensus was in the prompt)']), JSON.stringify(panel));
  check('calendar panel: explains the earlier estimates from the real counts', /Earlier estimates \(14 scored\) were made with the consensus in the prompt, and 10 of those 14 equal it exactly/.test(panel.note), panel.note.slice(0, 400));

  // Accuracy tab.
  await run(win, "quantraTerminal.switchView('accuracy')");
  await wait(900);
  const tab = await run(win, `(() => {
    const block = document.querySelector('#analytics-content .analytics-section .estimate-check');
    return { exists: Boolean(block), rows: block ? block.querySelectorAll('.estimate-table tbody tr').length : 0 };
  })()`);
  check('accuracy tab: the same block sits in the Economic calendar section', tab.exists && tab.rows === 3, JSON.stringify(tab));

  // Calendar table: note under each AI estimate.
  await run(win, "quantraTerminal.switchView('calendar')");
  await run(win, "document.querySelector('#cal-period-filters [data-period=\"all\"]').click()");
  await wait(1500);
  const cells = await run(win, `${JSON.stringify([idA, idB, idC])}.map(id => document.getElementById('pred-cell-' + id)?.textContent.replace(/\\s+/g, ' ').trim() || null)`);
  check('estimate cell: -20K vs consensus, and says web search was unavailable', /100K/.test(cells[0]) && /-20K vs consensus/.test(cells[0]) && /Unverified · web search was unavailable/.test(cells[0]), JSON.stringify(cells[0]));
  check('estimate cell: equal to the consensus says so, and grounded has no unverified label', /Same as consensus/.test(cells[1]) && !/Unverified/.test(cells[1]), JSON.stringify(cells[1]));
  check('estimate cell: older reports keep the original "Unverified analysis" wording', /\+0\.1% vs consensus/.test(cells[2]) && /Unverified analysis/.test(cells[2]), JSON.stringify(cells[2]));
  const columns = await run(win, `(() => { const heads = [...document.querySelectorAll('.cal-table thead th')]; const width = label => Math.round(heads.find(th => th.textContent.trim() === label).getBoundingClientRect().width); return { release: width('Release'), ai: width('AI estimate') }; })()`);
  check('calendar: AI estimate column fits the "vs consensus" note and Release stays wide', columns.ai >= 132 && columns.release >= 180, JSON.stringify(columns));
  const errors = await run(win, 'window.__errs');
  check('estimate accuracy: no uncaught errors', errors.length === 0, JSON.stringify(errors));
  win.destroy();
}
'''
old = 'const GROUPS = [baselineChecks, shellChecks, pageHeaderChecks, overviewChecks, headlineCardChecks, polishChecks, scorecardChecks, calendarNoteChecks, finalChecks];'
new = FUNC + '\n' + 'const GROUPS = [baselineChecks, shellChecks, pageHeaderChecks, overviewChecks, headlineCardChecks, polishChecks, scorecardChecks, calendarNoteChecks, finalChecks, estimateAccuracyChecks];'
assert s.count(old) == 1
p.write_text(s.replace(old, new))
PY
```

- [ ] **Step 2: Run the checks and watch the new group fail**

```bash
env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
```

Expected: the earlier 78 checks `PASS`; this `FAIL`: `estimateAccuracyChecks ran to completion` (the group stops at its first missing helper). `78/79 checks passed`.

- [ ] **Step 3: Apply the change**

```bash
python3 - <<'PY'
from pathlib import Path

def edit(path, old, new):
    p = Path(path)
    text = p.read_text()
    assert text.count(old) == 1, f'{path}: expected exactly 1 match, found {text.count(old)} for: {old[:70]!r}'
    p.write_text(text.replace(old, new))

APP = 'electron/ui/app.ts'
STYLE = 'electron/ui/style.css'
TEMPLATE = 'electron/ui/template.html'

# ---------------------------------------------------------------- app.ts: helpers, placed just above renderAccuracy()
HELPERS = r'''  // Mirrors scripts/accuracy.py numeric(): "120K", "0.3%", "$1.2B", "52.4".
  function parseNumeric(value) {
    const match = String(value ?? '').match(/^\s*(\$)?\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)\s*([KMBT%]?)\s*$/i);
    if (!match) return null;
    const suffix = match[3].toUpperCase();
    if (match[1] && suffix === '%') return null;
    const scale = { K: 1e3, M: 1e6, B: 1e9, T: 1e12 }[suffix] || 1;
    const amount = parseFloat(match[2].replace(/,/g, '')) * scale;
    if (!Number.isFinite(amount)) return null;
    return { amount, scale, unit: match[1] ? 'USD' : suffix === '%' ? '%' : 'number', letters: suffix };
  }

  // "-20K vs consensus" / "Same as consensus"; blank when either side is not a comparable number.
  function compareWithConsensus(prediction, consensus) {
    const estimate = parseNumeric(prediction), expected = parseNumeric(consensus);
    if (!estimate || !expected || estimate.unit !== expected.unit) return '';
    const difference = Number(((estimate.amount - expected.amount) / estimate.scale).toFixed(3));
    if (difference === 0) return 'Same as consensus';
    return `${difference > 0 ? '+' : '-'}${estimate.unit === 'USD' ? '$' : ''}${Math.abs(difference)}${estimate.letters} vs consensus`;
  }

  // One honest sentence about the headline group: blind estimates made with verified sources.
  function estimateVerdict(cohorts, minIndependent) {
    const byId = Object.fromEntries((cohorts || []).map(cohort => [cohort.id, cohort]));
    const grounded = byId['blind-grounded'], unverified = byId['blind-unverified'];
    if (!grounded || !unverified) return { tone: 'neutral', text: 'Estimate accuracy is unavailable.' };
    if (grounded.scored === 0) {
      if (!unverified.scored) return { tone: 'neutral', text: 'No blind estimate has been graded yet. New estimates are made without seeing the consensus; their results appear here after each release.' };
      const many = unverified.scored !== 1;
      return { tone: 'neutral', text: `No grounded blind estimate has been graded yet. ${unverified.scored} blind estimate${many ? 's' : ''} made without verified sources ${many ? 'are' : 'is'} shown separately below.` };
    }
    if (!grounded.enough) return { tone: 'caution', text: `Not enough evidence yet: ${grounded.directionN} of ${minIndependent} independent graded calls from grounded, blind estimates.` };
    const percent = value => `${Math.round(value * 100)}%`;
    const summary = `Leaned the right way relative to the consensus in ${percent(grounded.hitRate)} of ${grounded.directionN} independent calls (95% interval ${percent(grounded.hitLow)}–${percent(grounded.hitHigh)}).`;
    if (grounded.hitLow > 0.5) return { tone: 'above', text: `${summary} That is above chance for past releases; it does not predict future accuracy.` };
    if (grounded.hitHigh < 0.5) return { tone: 'below', text: `${summary} That is below chance.` };
    return { tone: 'unclear', text: `${summary} The interval includes 50%, so there is no evidence the estimates beat a coin flip.` };
  }

  // Shared by the calendar's Forecast accuracy panel and the Accuracy tab. `report` is the calendar accuracy report.
  function estimateCheckHtml(report) {
    const cohorts = report?.cohorts;
    if (!Array.isArray(cohorts)) return '';
    const verdict = estimateVerdict(cohorts, report.minIndependent || 30);
    const percent = value => `${Math.round(value * 100)}%`;
    const rows = cohorts.map(c => {
      const leaned = c.directionN ? `${c.directionHits} of ${c.directionN} (${percent(c.hitRate)}; 95% interval ${percent(c.hitLow)}–${percent(c.hitHigh)})` : '—';
      const errors = c.closer + c.further + c.tie ? `${c.closer} closer · ${c.further} further · ${c.tie} equal` : '—';
      return `<tr><td>${escape(c.label)}</td><td>${c.scored}${c.pending ? ` <span class="accuracy-note">+ ${c.pending} pending</span>` : ''}</td><td>${c.echo}</td><td>${c.independent}</td><td>${leaned}</td><td>${errors}</td></tr>`;
    }).join('');
    const legacy = cohorts.find(c => c.id === 'legacy');
    const legacyNote = legacy && legacy.scored ? `<p class="accuracy-note">Earlier estimates (${legacy.scored} scored) were made with the consensus in the prompt, and ${legacy.echo} of those ${legacy.scored} equal it exactly. They are kept for the record and are not comparable with blind estimates.</p>` : '';
    return `<section class="estimate-check" aria-label="Does the AI estimate add anything beyond the consensus?"><h3>Does the AI estimate add anything beyond the consensus?</h3><p class="estimate-verdict" data-tone="${verdict.tone}" role="status">${escape(verdict.text)}</p><div class="accuracy-scroll"><table class="accuracy-table estimate-table"><thead><tr><th>Estimates</th><th>Scored</th><th>Same as consensus</th><th>Independent calls</th><th>Leaned the right way</th><th>Error vs consensus</th></tr></thead><tbody>${rows}</tbody></table></div>${legacyNote}<p class="accuracy-note">An independent call is an estimate that differs from the consensus. "Leaned the right way" compares which side of the consensus the estimate and the actual fell on; actuals that landed exactly on the consensus are left out. The interval shows how uncertain a small sample is. Blind means the model was not shown the consensus. This describes past releases only.</p></section>`;
  }

'''
edit(APP, '  async function renderAccuracy() {\n', HELPERS + '  async function renderAccuracy() {\n')

# calendar "Forecast accuracy" panel
edit(APP, '        <p>${result.scored} scored · ${result.pending} pending. The first prediction completed before each release is frozen; re-analysis cannot overwrite it.</p>',
          '        ${estimateCheckHtml(result)}\n        <p>${result.scored} scored · ${result.pending} pending. The first prediction completed before each release is frozen; re-analysis cannot overwrite it.</p>')

# Accuracy tab, Economic calendar section
edit(APP, 'Comparisons use matched releases.</p>${c.groups.length ?', 'Comparisons use matched releases.</p>${estimateCheckHtml(c)}${c.groups.length ?')

# note under each AI estimate in the calendar table
edit(APP, '''    if (predCell && r.groundingStatus !== 'grounded') predCell.insertAdjacentHTML('beforeend', '<small style="display:block;color:var(--text-muted)">Unverified analysis</small>');
''', '''    if (predCell) {
      const versus = compareWithConsensus(predValue, calendarData?.events?.find(ev => ev.id === eventId)?.consensus);
      if (versus) predCell.insertAdjacentHTML('beforeend', `<small class="cal-vs-consensus">${escape(versus)}</small>`);
      if (r.groundingStatus !== 'grounded') predCell.insertAdjacentHTML('beforeend', `<small style="display:block;color:var(--text-muted)">${r.searchUsed === false ? 'Unverified · web search was unavailable' : 'Unverified analysis'}</small>`);
    }
''')

# testable helpers, like the existing calendarSurprise
edit(APP, '    scoreContribution\n  };', '    scoreContribution,\n    compareWithConsensus,\n    estimateVerdict\n  };')

# The AI estimate column was trimmed to 120px by the calendar-width fix; the new note needs about 132px.
edit(TEMPLATE, '<th style="width: 120px;">AI estimate</th>', '<th style="width: 136px;">AI estimate</th>')

# ---------------------------------------------------------------- style.css (appended last)
CSS = '''
/* --------------------------------------------------------------------------
   ESTIMATE ACCURACY: "does the AI estimate add anything beyond the consensus?"
   -------------------------------------------------------------------------- */
.estimate-check { margin: 16px 0 20px; }
.estimate-check:first-child { margin-top: 0; }
.estimate-check > .accuracy-note { margin: 8px 0 0; }
.estimate-check h3 { margin: 0 0 8px; color: var(--text-highlight); font-size: 13px; font-weight: 600; }
.estimate-verdict { margin: 0 0 12px; padding: 10px 12px; border-left: 3px solid var(--border-hover); border-radius: 4px; background: var(--bg-inset); color: var(--text-main); font-size: 13px; line-height: 1.5; }
.estimate-verdict[data-tone="caution"] { border-left-color: var(--neutral); }
.estimate-verdict[data-tone="above"] { border-left-color: var(--bullish); }
.estimate-verdict[data-tone="below"] { border-left-color: var(--bearish); }
.estimate-verdict[data-tone="unclear"] { border-left-color: var(--accent-cyan); }
.estimate-table th:not(:first-child), .estimate-table td:not(:first-child) { white-space: nowrap; }
.cal-vs-consensus { display: block; color: var(--text-secondary); font-size: 11px; }
'''
text = Path(STYLE).read_text()
Path(STYLE).write_text(text.rstrip('\n') + '\n' + CSS)
print('phase 2 UI applied')
PY
```

Expected output: `phase 2 UI applied`.

- [ ] **Step 4: Recompile `app.ts`**

```bash
node_modules/.bin/tsc --ignoreConfig electron/ui/app.ts --target ES2022 --module commonjs --lib ES2022,DOM --skipLibCheck
```

Expected: no output.

- [ ] **Step 5: Run the checks again**

```bash
env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
```

Expected: no `FAIL` lines and `93/93 checks passed`.

- [ ] **Step 6: Commit**

```bash
git add electron/ui/app.ts electron/ui/app.js electron/ui/style.css electron/ui/template.html scripts/verify_ui_redesign.cjs
git commit -m "feat(ui): show whether AI estimates beat the consensus" \
  -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

## Task 3: Build and verify with real data

**Files:**
- Regenerate: `electron/ui/index.html` (and `electron/ui/app.js` if it changed)

- [ ] **Step 1: Run the full build**

```bash
npm run build
```

Expected: `tsc` finishes without errors and the last line is `Built <N> indicators`. This also writes a snapshot into `data/quantra.db`; do not stage it.

- [ ] **Step 2: Confirm only the expected files changed**

```bash
git status --short
```

Expected: `M electron/ui/index.html` and `M data/quantra.db`, nothing else.

- [ ] **Step 3: Run all checks once more**

```bash
env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
```

Expected: no `FAIL` lines and `93/93 checks passed`.

- [ ] **Step 4: Check it in the real app**

Start the app with `npm start` (it needs the Python backend). Then:

1. **Accuracy tab:** under "Economic calendar", the block shows the verdict "No blind estimate has been graded yet. ...", three rows (Blind, grounded; Blind, unverified; Earlier), and for the earlier row the real counts from the ledger (at the time of writing: 14 scored plus 9 pending, 10 equal to the consensus, 3 of 4 independent calls leaning the right way). The note says "Earlier estimates (14 scored) were made with the consensus in the prompt, and 10 of those 14 equal it exactly."
2. **Calendar, Forecast accuracy panel:** open it; the same block is at the top.
3. **Calendar table, "All dates":** under the AI estimates of released events, notes such as "Same as consensus" and "+0.1% vs consensus" sit on one line each; "Release" is still wide enough that names do not wrap onto three lines.
4. **Light theme** (`T`): the verdict has a coloured left bar and all text is readable.
5. **Optional, one paid request:** run research on an upcoming numeric release. The new "Blind, ..." row should then show "0 + 1 pending", and the estimate cell shows "Unverified · web search was unavailable" if the search tool was not available for that request.

- [ ] **Step 5: Commit the regenerated page**

```bash
git add electron/ui/index.html electron/ui/app.js
git commit -m "build(ui): regenerate index.html for estimate accuracy" \
  -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

If `git status` showed no change to `app.js`, drop it from the `git add` line.

- [ ] **Step 6: Hand off**

Run `git log --oneline ui/ai-accuracy ^main` and `git diff --stat main..ui/ai-accuracy`. Report the commits, the check result, and which manual checks passed. Use `superpowers:finishing-a-development-branch` to decide how to integrate.

**Not in this phase:** a stronger model, repeated runs, real data feeds such as the Cleveland Fed inflation nowcast, and scoring the gold-direction call.
