// Headless checks for the terminal UI redesign (see
// docs/superpowers/specs/2026-10-15-terminal-ui-redesign-design.md).
//
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/verify_ui_redesign.js
//
// Each check group below is an async function registered in GROUPS. Exit code is 1 if any check fails.
const { app, wait, openWindow, run } = require('./ui_harness.js');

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


// Sidebar, top bar, breadcrumb, shortcuts and the sidebar status button.
async function shellChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  const shell = await run(win, `(() => {
    const q = selector => document.querySelector(selector);
    return {
      groups: [...document.querySelectorAll('.nav-group')].map(group => ({
        label: group.querySelector('.nav-group-label')?.textContent.trim(),
        views: [...group.querySelectorAll('.nav-item')].map(item => item.dataset.view),
      })),
      hints: [...document.querySelectorAll('.nav-item kbd')].map(kbd => kbd.textContent.trim()),
      activeView: q('.nav-item.active')?.dataset.view,
      currentView: q('.nav-item[aria-current="page"]')?.dataset.view,
      sidebarWidth: q('.sidebar')?.getBoundingClientRect().width,
      topbarHeight: q('.topbar')?.getBoundingClientRect().height,
      sidebarPosition: q('.sidebar') && getComputedStyle(q('.sidebar')).position,
      topbarPosition: q('.topbar') && getComputedStyle(q('.topbar')).position,
      oldChrome: Boolean(q('.masthead, .terminal-statusbar')),
      crumb: [q('#crumb-group')?.textContent, q('#crumb-page')?.textContent],
      shortcuts: [...document.querySelectorAll('#shortcuts-modal .shortcut-row')].slice(0, 7)
        .map(row => [...row.children].map(cell => cell.textContent.trim()).join(' ')),
    };
  })()`);
  check('shell: three nav groups in the agreed order', JSON.stringify(shell.groups) === JSON.stringify([
    { label: 'Macro', views: ['cockpit', 'observatory', 'calendar'] },
    { label: 'Gold', views: ['exogenous', 'technical'] },
    { label: 'Review', views: ['accuracy', 'workspace'] },
  ]), JSON.stringify(shell.groups));
  check('shell: shortcut hints 1-7 follow sidebar order', shell.hints.join('') === '1234567', shell.hints.join(','));
  check('shell: Calendar is the landing view and marked current', shell.activeView === 'calendar' && shell.currentView === 'calendar', `${shell.activeView}/${shell.currentView}`);
  check('shell: sidebar is 208px wide and sticky', shell.sidebarWidth === 208 && shell.sidebarPosition === 'sticky', `${shell.sidebarWidth}/${shell.sidebarPosition}`);
  check('shell: top bar is 44px high and sticky', shell.topbarHeight === 44 && shell.topbarPosition === 'sticky', `${shell.topbarHeight}/${shell.topbarPosition}`);
  check('shell: old masthead and status bar are gone', !shell.oldChrome);
  check('shell: breadcrumb starts at Macro > Calendar', shell.crumb.join('>') === 'Macro>Calendar', shell.crumb.join('>'));
  check('shell: shortcuts dialog lists views in sidebar order', JSON.stringify(shell.shortcuts) === JSON.stringify([
    'Overview 1', 'Indicators 2', 'Calendar 3', 'XAU/USD relative value 4', 'Technical analysis 5', 'Accuracy dashboard 6', 'My workspace 7',
  ]), JSON.stringify(shell.shortcuts));

  const keyMap = [['1', 'cockpit', 'Macro>Overview'], ['2', 'observatory', 'Macro>Indicators'], ['3', 'calendar', 'Macro>Calendar'],
    ['4', 'exogenous', 'Gold>XAU/USD value'], ['5', 'technical', 'Gold>Technical analysis'], ['6', 'accuracy', 'Review>Accuracy'], ['7', 'workspace', 'Review>My workspace']];
  for (const [key, view, crumb] of keyMap) {
    await run(win, `document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '${key}', bubbles: true }))`);
    await wait(300);
    const state = await run(win, `({
      active: document.getElementById('view-${view}').classList.contains('active'),
      item: document.querySelector('.nav-item.active')?.dataset.view,
      crumb: document.getElementById('crumb-group').textContent + '>' + document.getElementById('crumb-page').textContent,
    })`);
    check(`shortcut ${key} opens ${view} and updates the breadcrumb`, state.active && state.item === view && state.crumb === crumb, JSON.stringify(state));
  }

  const status = await run(win, `(() => {
    const button = document.getElementById('sidebar-status');
    return { exists: Boolean(button), text: button?.textContent.replace(/\\s+/g, ' ').trim(), state: button?.dataset.state };
  })()`);
  check('status: sidebar footer shows source health and macro data time', status.exists && /(need(s)? attention|No sources need attention)/.test(status.text) && /Macro data/.test(status.text), JSON.stringify(status));
  await run(win, "document.getElementById('sidebar-status').click()");
  await wait(1200);
  const opened = await run(win, `({
    view: document.getElementById('view-cockpit').classList.contains('active'),
    panelOpen: document.querySelector('.source-health-panel')?.open,
    summaryTop: document.querySelector('.source-health-panel summary').getBoundingClientRect().top,
  })`);
  check('status: clicking it opens Overview with Data sources expanded', opened.view && opened.panelOpen === true && opened.summaryTop >= 44 && opened.summaryTop <= 80, JSON.stringify(opened));
  const errors = await run(win, 'window.__errs');
  check('shell: no uncaught errors', errors.length === 0, JSON.stringify(errors));
  const detailTop = await run(win, "getComputedStyle(document.querySelector('.detail-panel')).top");
  check('shell: indicator detail panel sticks just below the 44px top bar', detailTop === '56px', String(detailTop));
  win.destroy();

  const narrow = await openWindow({ width: 820, height: 800 });
  const rail = await run(narrow, `(() => ({
    width: document.querySelector('.sidebar').getBoundingClientRect().width,
    labelsHidden: [...document.querySelectorAll('.nav-label')].every(label => getComputedStyle(label).display === 'none'),
    clocks: getComputedStyle(document.querySelector('.topbar .world-clocks')).display,
  }))()`);
  check('responsive: sidebar collapses to a 56px icon rail below 900px', rail.width === 56 && rail.labelsHidden && rail.clocks !== 'none', JSON.stringify(rail));
  for (const view of ['calendar', 'cockpit', 'observatory']) {
    await run(narrow, `quantraTerminal.switchView('${view}')`);
    await wait(300);
    const overflow = await run(narrow, 'document.documentElement.scrollWidth - document.documentElement.clientWidth');
    check(`responsive: no horizontal page scroll at 820px (${view})`, overflow <= 0, `${overflow}px wider than the window`);
  }
  const PADDING_PROBE = "({ topbar: getComputedStyle(document.querySelector('.topbar')).paddingLeft, main: getComputedStyle(document.querySelector('main')).paddingLeft })";
  const pad820 = await run(narrow, PADDING_PROBE);
  check('responsive: top bar padding matches the page padding at 820px', pad820.topbar === pad820.main, JSON.stringify(pad820));
  narrow.destroy();

  const mid = await openWindow({ width: 860, height: 800 });
  const pad860 = await run(mid, PADDING_PROBE);
  check('responsive: top bar padding matches the page padding at 860px', pad860.topbar === pad860.main, JSON.stringify(pad860));
  mid.destroy();
}


// Same page header on every view, and source banners reduced to one-line captions.
async function pageHeaderChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  const headers = await run(win, `${JSON.stringify(VIEWS)}.map(view => {
    const section = document.getElementById('view-' + view);
    const bar = section.querySelector(':scope > .section-top-bar');
    return { view, ok: Boolean(bar && bar.querySelector(':scope > .page-intro > h2.page-title')) };
  })`);
  check('header: every view opens with .section-top-bar > .page-intro > h2.page-title', headers.every(h => h.ok), JSON.stringify(headers.filter(h => !h.ok)));

  const captions = await run(win, `['overview', 'fx', 'indicators', 'calendar'].map(name => {
    const caption = document.getElementById(name + '-source-status');
    const style = getComputedStyle(caption);
    return {
      name,
      followsHeader: caption.previousElementSibling?.classList.contains('section-top-bar'),
      border: style.borderTopWidth,
      background: style.backgroundColor,
      state: caption.dataset.state || '',
      text: caption.textContent.slice(0, 40),
    };
  })`);
  check('captions: each source line sits directly under its page header', captions.every(c => c.followsHeader), JSON.stringify(captions));
  check('captions: plain text, not a bordered box', captions.every(c => c.border === '0px' && c.background === 'rgba(0, 0, 0, 0)'), JSON.stringify(captions));
  const byName = Object.fromEntries(captions.map(c => [c.name, c]));
  check('captions: calendar failure reads as an error', byName.calendar.state === 'error' && /^Calendar unavailable/.test(byName.calendar.text), JSON.stringify(byName.calendar));
  check('captions: macro caption warns when sources need attention', byName.overview.state === 'warning' && byName.indicators.state === 'warning', JSON.stringify([byName.overview, byName.indicators]));

  const titleSize = await run(win, "getComputedStyle(document.querySelector('#view-cockpit .page-title')).fontSize");
  check('header: page title is 22px', titleSize === '22px', titleSize);
  win.destroy();
}


// Overview page order, the flat Daily briefing, and what is visible on the first screen.
async function overviewChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  await run(win, "quantraTerminal.switchView('cockpit')");
  await wait(700);
  const order = await run(win, `(() => {
    const keys = ['section-top-bar', 'data-source-strip', 'kpi-grid', 'daily-briefing', 'saved-watchlist', 'cockpit-grid', 'playbook-section', 'source-health-panel'];
    return [...document.getElementById('view-cockpit').children].map(el => keys.find(key => el.classList.contains(key)) || el.tagName);
  })()`);
  check('overview: sections are in the agreed order', order.join(' > ') === 'section-top-bar > data-source-strip > kpi-grid > daily-briefing > saved-watchlist > cockpit-grid > playbook-section > source-health-panel', order.join(' > '));

  const briefing = await run(win, `(() => {
    const article = document.querySelector('#daily-briefing-content .briefing-grid article');
    const style = getComputedStyle(article);
    return {
      radius: style.borderTopLeftRadius,
      background: style.backgroundColor,
      articles: document.querySelectorAll('#daily-briefing-content .briefing-grid article').length,
      oldLinks: document.querySelectorAll('.briefing-links, .briefing-conflicts').length,
      actions: [...document.querySelectorAll('#briefing-actions button')].map(b => b.dataset.openView),
      alertOrNote: document.querySelectorAll('#daily-briefing-content .briefing-alert, #daily-briefing-content .briefing-note').length,
      inHeader: Boolean(document.querySelector('.daily-briefing .ta-panel-heading #briefing-actions')),
    };
  })()`);
  check('briefing: four flat cells, no card chrome', briefing.articles === 4 && briefing.radius === '0px' && briefing.background === 'rgba(0, 0, 0, 0)', JSON.stringify(briefing));
  check('briefing: quick actions live in the panel header', briefing.inHeader && briefing.actions.join(',') === 'calendar,technical,accuracy' && briefing.oldLinks === 0, JSON.stringify(briefing));
  check('briefing: exactly one of alert row or no-conflict note', briefing.alertOrNote === 1, JSON.stringify(briefing));

  await run(win, "document.querySelector('#briefing-actions [data-open-view=\"calendar\"]').click()");
  await wait(300);
  check('briefing: View calendar opens the calendar', await run(win, "document.getElementById('view-calendar').classList.contains('active')"));
  const errors = await run(win, 'window.__errs');
  check('overview: no uncaught errors', errors.length === 0, JSON.stringify(errors));
  win.destroy();
}


// Headline cards: FX and rates mirror the playbook for the regime shown in the Regime card; the score meter is centred on zero.
async function headlineCardChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  await run(win, "quantraTerminal.switchView('cockpit')");
  await wait(700);
  const read = () => run(win, `(() => {
    const text = id => document.getElementById(id).textContent.trim();
    const biasAt = index => document.querySelectorAll('#playbook-cards .playbook-bias')[index]?.textContent.trim();
    const meter = document.getElementById('kpi-score-meter');
    return {
      score: parseFloat(text('kpi-score-val')),
      regimePill: text('kpi-regime-pill'),
      fx: { value: text('kpi-fx-val'), pill: text('kpi-fx-pill'), desc: text('kpi-fx-desc') },
      rates: { value: text('kpi-rates-val'), pill: text('kpi-rates-pill'), desc: text('kpi-rates-desc') },
      playbook: { fx: biasAt(0), rates: biasAt(1) },
      meterWidth: parseFloat(meter.style.width),
      meterLeft: parseFloat(meter.style.left),
    };
  })()`);

  let now = await read();
  const same = (card, bias) => card.value.toLowerCase() === (bias || '').toLowerCase();
  check('cards: FX and rates headlines equal the playbook headlines for the live regime', same(now.fx, now.playbook.fx) && same(now.rates, now.playbook.rates), JSON.stringify(now));
  check('cards: pills name the regime playbook they come from', now.fx.pill === `${now.regimePill} playbook` && now.rates.pill === `${now.regimePill} playbook`, JSON.stringify(now));
  const staticText = await run(win, "/Bunds|JGB|Underweight Duration|Long USD vs JPY/.test(document.getElementById('kpi-fx-card').textContent + document.getElementById('kpi-rates-card').textContent)");
  check('cards: hard-coded FX and rates text is gone', staticText === false);

  // What-if simulation moves the Regime card, so the FX and rates cards must follow it.
  await run(win, `for (const [id, value] of [['sim-growth', '-5'], ['sim-infl', '4']]) { const input = document.getElementById(id); input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); }`);
  await wait(300);
  now = await read();
  check('cards: follow a simulated regime (growth -5, inflation +4 is Q2)', now.regimePill === 'Q2' && now.fx.pill === 'Q2 playbook' && same(now.fx, 'Bullish USD / short carry') && same(now.rates, 'Bear flattener / short bonds'), JSON.stringify(now));
  await run(win, `for (const [id, value] of [['sim-growth', '-10'], ['sim-infl', '-10']]) { const input = document.getElementById(id); input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); }`);
  await wait(300);
  now = await read();
  check('meter: a negative score fills the bar to the left of the zero mark', now.score < 0 && Math.abs(now.meterLeft + now.meterWidth - 50) < 0.01 && Math.abs(now.meterWidth - Math.abs(now.score) / 2) < 0.01, JSON.stringify(now));
  await run(win, "document.getElementById('sim-reset-btn').click()");
  await wait(300);

  // Playbook regime tabs are for browsing; the headline cards keep showing the live regime.
  const before = await read();
  await run(win, `(() => { const live = quantraTerminal.computeMacroCalculations().regimeId; [...document.querySelectorAll('.regime-switch-btn')].find(button => button.dataset.regime !== 'actual' && button.dataset.regime !== live).click(); })()`);
  await wait(300);
  const after = await read();
  check('cards: browsing another playbook tab does not change them', JSON.stringify(before.fx) === JSON.stringify(after.fx) && JSON.stringify(before.rates) === JSON.stringify(after.rates) && after.playbook.fx !== before.playbook.fx, JSON.stringify({ before, after }));
  await run(win, "document.querySelector('.regime-switch-btn[data-regime=\"actual\"]').click()");

  const expectedWidth = Math.abs(before.score) / 2;
  const expectedLeft = before.score >= 0 ? 50 : 50 - expectedWidth;
  check('meter: bar is centred on zero and scaled to the -100..+100 score', Math.abs(before.meterWidth - expectedWidth) < 0.01 && Math.abs(before.meterLeft - expectedLeft) < 0.01, JSON.stringify(before));
  const structure = await run(win, `({
    meters: document.querySelectorAll('.kpi-card .kpi-meter-track').length,
    scoreIsStaticGreen: document.getElementById('kpi-score-val').classList.contains('text-bullish'),
  })`);
  check('cards: only the score card has a meter, and its number is not hard-coded green', structure.meters === 1 && !structure.scoreIsStaticGreen, JSON.stringify(structure));

  const screen = await run(win, `({
    height: window.innerHeight,
    kpiBottom: document.querySelector('#view-cockpit .kpi-grid').getBoundingClientRect().bottom,
    briefingBottom: document.querySelector('#view-cockpit .daily-briefing').getBoundingClientRect().bottom,
  })`);
  check('overview: headline cards and the whole briefing fit on the first screen (900px window)', screen.kpiBottom <= screen.height && screen.briefingBottom <= screen.height, JSON.stringify(screen));
  const errors = await run(win, 'window.__errs');
  check('cards: no uncaught errors', errors.length === 0, JSON.stringify(errors));
  win.destroy();
}


// Shared component styles: one badge style, one button hierarchy, one panel shape, in both themes.
async function polishChecks({ check, openWindow, run, wait }) {
  for (const theme of ['dark', 'light']) {
    const win = await openWindow({ theme });
    const result = await run(win, `(() => {
      const first = selector => document.querySelector(selector);
      const style = selector => getComputedStyle(first(selector));
      const probe = css => { const el = document.createElement('i'); el.style.cssText = css; document.body.appendChild(el); const value = getComputedStyle(el); const out = { color: value.color, background: value.backgroundColor }; el.remove(); return out; };
      const badges = ['.source-status', '.kpi-pill', '.badge-pill', '.playbook-bias', '.regime-badge', '.ta-feed-badge'].map(selector => ({
        selector,
        found: Boolean(first(selector)),
        radius: first(selector) ? parseFloat(style(selector).borderTopLeftRadius) : 0,
        border: first(selector) ? style(selector).borderTopWidth : '',
      }));
      const accent = probe('background: var(--accent-cyan)').background;
      const onAccent = probe('color: var(--on-accent)').color;
      return {
        badges,
        analyzeIsPrimary: first('#ta-analyze').classList.contains('btn-primary'),
        primary: { background: style('.btn-primary').backgroundColor, color: style('.btn-primary').color, accent, onAccent },
        secondaryBackground: style('#ta-journal').backgroundColor,
        ghosts: [...document.querySelectorAll('.btn-ghost')].map(el => el.id).sort(),
        panel: { radius: style('.panel').borderTopLeftRadius, shadow: style('.panel').boxShadow },
        kpiRadius: style('.kpi-card').borderTopLeftRadius,
        panelTitle: style('.panel-title').fontSize,
      };
    })()`);
    const bad = result.badges.filter(b => !b.found || b.radius < 100 || b.border !== '0px');
    check(`badges (${theme}): all six badge classes are borderless pills`, bad.length === 0, JSON.stringify(bad));
    check(`buttons (${theme}): Analyze & mark POI is the filled primary`, result.analyzeIsPrimary && result.primary.background === result.primary.accent && result.primary.color === result.primary.onAccent, JSON.stringify(result.primary));
    check(`buttons (${theme}): secondary is an outline, minor actions are ghost`, result.secondaryBackground === 'rgba(0, 0, 0, 0)' && result.ghosts.join(',') === 'exo-reset-btn,sim-reset-btn,ta-reset-chart,ta-zoom-in,ta-zoom-out', JSON.stringify({ background: result.secondaryBackground, ghosts: result.ghosts }));
    check(`panels (${theme}): 8px radius, no shadow, 13px titles`, result.panel.radius === '8px' && result.kpiRadius === '8px' && result.panel.shadow === 'none' && result.panelTitle === '13px', JSON.stringify(result));
    const extra = await run(win, `(() => {
      const channels = css => (css.match(/[\\d.]+/g) || []).slice(0, 3).map(Number);
      const luminance = rgb => { const [r, g, b] = rgb.map(v => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a, b) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
      const probe = css => { const el = document.createElement('i'); el.style.cssText = css; document.body.appendChild(el); const value = getComputedStyle(el); const out = { color: value.color }; el.remove(); return out; };
      const primary = getComputedStyle(document.querySelector('.btn-primary'));
      const ghost = getComputedStyle(document.querySelector('.btn-ghost'));
      const good = document.querySelector('.source-status[data-state="good"]');
      return {
        primaryContrast: ratio(channels(primary.color), channels(primary.backgroundColor)),
        onAccentDiffersFromText: probe('color: var(--on-accent)').color !== getComputedStyle(document.body).color,
        ghost: { background: ghost.backgroundColor, border: ghost.borderTopColor },
        good: good ? { background: getComputedStyle(good).backgroundColor, color: getComputedStyle(good).color, bullish: probe('color: var(--bullish)').color } : null,
      };
    })()`);
    check(`buttons (${theme}): primary text is readable on the accent (at least 4.5:1) and --on-accent is defined`, extra.primaryContrast >= 4.5 && extra.onAccentDiffersFromText, JSON.stringify(extra));
    check(`buttons (${theme}): ghost buttons are transparent`, extra.ghost.background === 'rgba(0, 0, 0, 0)' && extra.ghost.border === 'rgba(0, 0, 0, 0)', JSON.stringify(extra.ghost));
    check(`badges (${theme}): a good-state source badge keeps its green tint`, extra.good && extra.good.background !== 'rgba(0, 0, 0, 0)' && extra.good.color === extra.good.bullish, JSON.stringify(extra.good));
    win.destroy();
  }

  // Pills must wrap rather than widen table cells at a small window.
  const small = await openWindow({ width: 1180, height: 900 });
  await run(small, "quantraTerminal.switchView('observatory')");
  await wait(600);
  const overflow = await run(small, "(() => { const box = document.querySelector('.indicators-table').closest('.table-scroll'); return box.scrollWidth - box.clientWidth; })()");
  check('badges: source pills do not widen the Indicators table at 1180px', overflow <= 0, `${overflow}px of sideways scroll`);
  small.destroy();
}


// USD scorecard: one line per driver, formula and contribution on demand.
async function scorecardChecks({ check, openWindow, run, wait }) {
  const win = await openWindow();
  await run(win, "quantraTerminal.switchView('cockpit')");
  await wait(700);
  const table = await run(win, `(() => {
    const rows = [...document.querySelectorAll('#scorecard-rows .scorecard-row-interactive')];
    return {
      headers: [...document.querySelectorAll('.scorecard-table thead th')].map(th => th.textContent.trim()),
      rows: rows.length,
      tallest: Math.max(...rows.map(row => row.offsetHeight)),
      toggles: rows.filter(row => row.querySelector('.sc-toggle[aria-expanded="false"]') && document.getElementById(row.querySelector('.sc-toggle').getAttribute('aria-controls'))?.hidden === true).length,
      bars: document.querySelectorAll('#scorecard-rows .score-bar-fill').length,
      flags: document.querySelectorAll('#scorecard-rows .sc-flag[aria-label]').length,
    };
  })()`);
  check('scorecard: four columns (Driver, Latest, Score, Stance)', table.headers.length === 4 && table.headers[0] === 'Driver' && table.headers[1] === 'Latest' && /^Score/.test(table.headers[2]) && table.headers[3] === 'Stance', JSON.stringify(table.headers));
  const fit = await run(win, `(() => { const box = document.querySelector('.scorecard-table').closest('.table-scroll'); return { scroll: box.scrollWidth, visible: box.clientWidth }; })()`);
  check('scorecard: all columns fit the panel at 1440px (no sideways scroll)', fit.scroll <= fit.visible, `table needs ${fit.scroll}px, panel shows ${fit.visible}px`);
  const laptop = await openWindow({ width: 1366, height: 800 });
  await run(laptop, "quantraTerminal.switchView('cockpit')");
  await wait(700);
  const laptopFit = await run(laptop, `(() => { const box = document.querySelector('.scorecard-table').closest('.table-scroll'); return { needs: box.scrollWidth, shows: box.clientWidth }; })()`);
  check('scorecard: all columns fit the panel at 1366px (a common laptop width)', laptopFit.needs <= laptopFit.shows, JSON.stringify(laptopFit));
  laptop.destroy();
  check('scorecard: every driver row is compact (52px or less)', table.rows >= 10 && table.tallest <= 52, `${table.rows} rows, tallest ${table.tallest}px`);
  check('scorecard: every row has a collapsed detail toggle and a score bar', table.toggles === table.rows && table.bars === table.rows, JSON.stringify(table));
  const sub = await run(win, "document.querySelector('#scorecard-rows .scorecard-row-interactive td.sc-num .sc-sub').textContent.trim()");
  check('scorecard: reference period and change stay visible on the row', /^[A-Z][a-z]{2} \d{4} · /.test(sub), sub);
  const valueGap = await run(win, "document.querySelector('#scorecard-rows .scorecard-row-interactive td.sc-num').firstChild.nodeValue");
  check('scorecard: value and unit are separated by a space', /\s$/.test(valueGap), JSON.stringify(valueGap));
  check('scorecard: sources needing attention are flagged on the row', table.flags > 0, JSON.stringify(table));

  await run(win, "document.querySelector('#scorecard-rows .sc-toggle').click()");
  await wait(200);
  const opened = await run(win, `(() => {
    const toggle = document.querySelector('#scorecard-rows .sc-toggle');
    const detail = document.getElementById(toggle.getAttribute('aria-controls'));
    return { expanded: toggle.getAttribute('aria-expanded'), hidden: detail.hidden, text: detail.textContent.replace(/\\s+/g, ' ').trim(), view: document.querySelector('.nav-item.active').dataset.view };
  })()`);
  check('scorecard: toggle reveals formula, contribution, insight and source without leaving the page', opened.expanded === 'true' && opened.hidden === false && /Formula/.test(opened.text) && /USD contribution/.test(opened.text) && /group weight/.test(opened.text) && /Insight/.test(opened.text) && /Source/.test(opened.text) && opened.view === 'cockpit', JSON.stringify(opened));

  await run(win, "document.querySelector('#scorecard-rows .scorecard-row-interactive td:nth-child(2)').click()");
  await wait(400);
  check('scorecard: clicking the row still opens the indicator', await run(win, "document.getElementById('view-observatory').classList.contains('active')"));

  await run(win, "quantraTerminal.switchView('cockpit')");
  await wait(300);
  await run(win, "document.querySelector('.scorecard-filter-btn[data-grp=\"Inflation\"]').click()");
  await wait(300);
  const filtered = await run(win, `({ groupRows: [...document.querySelectorAll('#scorecard-rows .scorecard-group-row td:first-child')].map(td => td.textContent.trim()), rows: document.querySelectorAll('#scorecard-rows .scorecard-row-interactive').length })`);
  check('scorecard: group filter still works', filtered.groupRows.length === 1 && /INFLATION/.test(filtered.groupRows[0]) && filtered.rows > 0 && filtered.rows < table.rows, JSON.stringify(filtered));
  const errors = await run(win, 'window.__errs');
  check('scorecard: no uncaught errors', errors.length === 0, JSON.stringify(errors));
  win.destroy();
}


// Calendar: the long explanation moves behind a collapsed "How this feed works" note, and the Release column keeps its width beside the sidebar.
async function calendarNoteChecks({ check, openWindow, run }) {
  const win = await openWindow();
  const note = await run(win, `(() => {
    const details = document.querySelector('#view-calendar > details.feed-note');
    return {
      exists: Boolean(details),
      open: details?.open,
      summary: details?.querySelector('summary')?.textContent.trim(),
      text: details?.querySelector('p')?.textContent.trim().slice(0, 60),
      looseNote: Boolean(document.querySelector('#view-calendar > p.accuracy-note')),
    };
  })()`);
  check('calendar: feed explanation is a collapsed "How this feed works" note', note.exists && note.open === false && note.summary === 'How this feed works', JSON.stringify(note));
  check('calendar: the explanation text is unchanged and no longer sits loose under the table', /^The app checks for updates every minute/.test(note.text || '') && !note.looseNote, JSON.stringify(note));
  const table = await run(win, `(() => {
    const table = document.querySelector('.cal-table');
    const box = table.closest('.table-scroll');
    return { release: Math.round(table.querySelectorAll('thead th')[1].getBoundingClientRect().width), needs: box.scrollWidth, shows: box.clientWidth };
  })()`);
  check('calendar: Release column is at least 180px wide at 1440px and the table fits its panel', table.release >= 180 && table.needs <= table.shows, JSON.stringify(table));
  // The offline harness has no calendar rows, so inject one built like renderCalendar's: a released event whose actual is not published.
  const spill = await run(win, `(() => {
    const row = document.createElement('tr');
    row.className = 'cal-row';
    row.innerHTML =
      '<td class="cal-cell-datetime"><div class="cal-date-label">Fri, Oct 2</div><div class="cal-time-sub"><span>08:30 AM</span><span class="cal-countdown-released">Scheduled time passed</span></div></td>' +
      '<td class="cal-cell-event"><a href="#" class="cal-event-title">Non-Farm Employment Change</a><div class="cal-event-meta"><span class="cal-currency-tag">USD</span></div></td>' +
      '<td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td>';
    document.querySelector('#calendar-rows').appendChild(row);
    const label = row.querySelector('.cal-countdown-released').getBoundingClientRect();
    const cell = row.querySelector('.cal-cell-datetime').getBoundingClientRect();
    row.remove();
    return { labelRight: Math.round(label.right * 10) / 10, cellRight: Math.round(cell.right * 10) / 10, spill: Math.round((label.right - cell.right) * 10) / 10 };
  })()`);
  check('calendar: "Scheduled time passed" stays inside the Date column', spill.labelRight <= spill.cellRight + 0.5, JSON.stringify(spill));
  win.destroy();
}


// Cleanup and accessibility: no dead shell CSS, readable text in both themes.
async function finalChecks({ check, openWindow, run }) {
  for (const theme of ['dark', 'light']) {
    const win = await openWindow({ theme });
    const result = await run(win, `(() => {
      const dead = [];
      const scan = rules => { for (const rule of rules) { if (rule.cssRules) scan(rule.cssRules); if (rule.selectorText && /masthead|nav-tab|terminal-statusbar|brand-section/.test(rule.selectorText)) dead.push(rule.selectorText); } };
      for (const sheet of document.styleSheets) scan(sheet.cssRules);

      const channels = css => (css.match(/[\\d.]+/g) || []).slice(0, 4).map(Number);
      const composite = (top, bottom) => { const a = top[3] === undefined ? 1 : top[3]; return [0, 1, 2].map(i => top[i] * a + bottom[i] * (1 - a)); };
      const backdrop = el => {
        const layers = [];
        for (let node = el; node; node = node.parentElement) {
          const c = channels(getComputedStyle(node).backgroundColor);
          if (c.length && (c[3] === undefined || c[3] > 0)) layers.push(c);
        }
        let color = [255, 255, 255];
        for (const layer of layers.reverse()) color = composite(layer, color);
        return color;
      };
      const luminance = rgb => { const [r, g, b] = rgb.map(v => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a, b) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

      const targets = ['.nav-item:not(.active)', '.nav-item.active', '.nav-group-label', '.nav-item kbd', '.breadcrumb span', '.side-status small', '.side-status b',
        '#overview-source-status', '.page-intro p', '.kpi-label', '.kpi-desc', '.kpi-pill', '.briefing-context', '.briefing-grid p', '.sc-sub', '.sc-name strong', '.badge-pill', '.playbook-bias', '.sc-detail dt', '.sc-unit'];
      const low = [];
      for (const selector of targets) {
        const found = [...document.querySelectorAll(selector)];
        if (!found.length) { low.push(selector + ': not found'); continue; }
        const min = Math.min(...found.map(el => ratio(channels(getComputedStyle(el).color).slice(0, 3), backdrop(el))));
        if (min < 4.5) low.push(selector + ' ' + min.toFixed(2));
      }
      return { dead, low };
    })()`);
    check(`cleanup (${theme}): no stylesheet rules left for the old masthead, tabs or status bar`, result.dead.length === 0, result.dead.join(' | '));
    check(`contrast (${theme}): shell, caption, card and scorecard text is at least 4.5:1`, result.low.length === 0, result.low.join(' | '));
    win.destroy();
  }
}

const GROUPS = [baselineChecks, shellChecks, pageHeaderChecks, overviewChecks, headlineCardChecks, polishChecks, scorecardChecks, calendarNoteChecks, finalChecks];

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
