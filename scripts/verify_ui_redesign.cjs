// Headless checks for the terminal UI redesign (see
// docs/superpowers/specs/2026-10-15-terminal-ui-redesign-design.md).
//
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/verify_ui_redesign.cjs
//
// Each check group below is an async function registered in GROUPS. Exit code is 1 if any check fails.
const { app, wait, openWindow, run } = require('./ui_harness.cjs');

const VIEWS = ['calendar', 'cockpit', 'exogenous', 'observatory', 'technical', 'accuracy', 'workspace'];

// A subset of the element IDs: those in the redesign's zone that app.ts reads or writes. The redesign
// may move or restyle them but must not drop them.
const REQUIRED_IDS = [
  'refresh', 'refresh-icon', 'theme-toggle', 'theme-icon', 'shortcuts-btn',
  'clock-utc', 'clock-ny', 'clock-lon', 'masthead-updated-val',
  'overview-source-status', 'indicators-source-status', 'fx-source-status', 'calendar-source-status',
  'daily-briefing-content', 'watchlist-content', 'source-health-content',
  'kpi-score-card', 'kpi-score-val', 'kpi-score-pill', 'kpi-score-desc', 'kpi-score-meter',
  'kpi-regime-card', 'kpi-regime-val', 'kpi-regime-pill', 'kpi-regime-desc', 'kpi-fx-card', 'kpi-rates-card',
  'scorecard-rows', 'scorecard-search', 'playbook-cards',
  'shortcuts-modal', 'close-shortcuts-modal', 'toast-container',
];

async function baselineChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  const missing = await run(win, `${JSON.stringify(REQUIRED_IDS)}.filter(id => !document.getElementById(id))`);
  check('contract: required element IDs exist', missing.length === 0, `missing: ${missing.join(', ')}`);
  const startupErrors = await run(win, 'window.__errs');
  check('startup: no uncaught errors', startupErrors.length === 0, JSON.stringify(startupErrors));
  for (const view of VIEWS) {
    try {
      await run(win, `document.querySelector('[data-view="${view}"]').click()`);
      await wait(400);
      const state = await run(win, `(() => {
        const section = document.getElementById('view-${view}');
        return { active: section.classList.contains('active'), shown: section.getBoundingClientRect().height > 0, activeCount: document.querySelectorAll('.view-section.active').length };
      })()`);
      check(`view opens: ${view}`, state.active && state.shown && state.activeCount === 1, JSON.stringify(state));
    } catch (error) {
      check(`view opens: ${view}`, false, error.message);
    }
  }
  const errors = await run(win, 'window.__errs');
  check('navigation: no uncaught errors across all views', errors.length === 0, JSON.stringify(errors));
  win.destroy();
}

const GROUPS = [baselineChecks];

const results = [];
const check = (name, ok, detail = '') => results.push({ name, ok: Boolean(ok), detail });

app.whenReady().then(async () => {
  for (const group of GROUPS) {
    try {
      await group({ check, openWindow, run, wait });
    } catch (error) {
      check(`${group.name} ran to completion`, false, error.stack);
    }
  }
  for (const { name, ok, detail } of results) {
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || !detail ? '' : `\n        ${detail}`}`);
  }
  const failed = results.filter(r => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  app.exit(failed ? 1 : 0);
});
