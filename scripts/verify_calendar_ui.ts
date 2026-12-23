// Isolated calendar renderer checks; no provider requests, AI calls or ledger writes.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ui = path.resolve(__dirname, '../../web');
const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
const DATA = JSON.parse(html.match(/const DATA = (.*?);<\/script>/s)[1]);
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    id, style: {}, dataset: {}, value: '1h', checked: false, handlers: {}, innerHTML: '',
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener(type, fn) { this.handlers[type] = fn; },
    insertAdjacentHTML(_position, content) { this.innerHTML += content; },
    setAttribute() {}, removeAttribute() {}, querySelectorAll() { return []; },
    querySelector() { return null; }, contains() { return false; },
    scrollIntoView() {}, appendChild() {}, remove() { this.removed = true; },
    click() { this.clicked = true; }
  });
  return elements.get(id);
}
const now = Date.parse('2026-10-15T13:00:00Z');
class Clock extends Date {
  constructor(...args) { super(...(args.length ? args : [now])); }
  static now() { return now; }
}
const id = char => char.repeat(24);
const event = (char, title, offset, actual = '') => ({
  id: id(char), title, currency: 'USD', impact: 'High', timeKnown: true,
  date: new Clock(now + offset).toISOString(), dateET: '2026-10-15',
  consensus: '0.2%', previous: '0.1%', actual,
  sourceUrl: 'https://www.forexfactory.com/calendar',
  actualSource: 'Fixture released values', actualSourceUrl: 'https://example.com/release'
});
const schedule = {
  source: 'Fixture calendar', fetchedAt: new Clock().toISOString(), stale: false,
  actualsStatus: 'current', actualsSource: 'Fixture release source',
  actualsFetchedAt: new Clock().toISOString(), actualsWarning: '',
  events: [event('a', 'Released CPI <img>', -60000, '0.3%'), event('b', 'Pending payrolls', -30000), event('c', 'Future release', 60000)]
};
const deferred = () => { let resolve: any; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const first = deferred();
let calendarCalls = 0;
let calendarResponse = () => first.promise;
let researchResponse: any;
let researchCalls = 0;
let savedResearchCalls = 0;
let exportResponse: any;
const exportCalls = [];
const research = { research: { predictedValue: '0.2%', actualValue: '9.9%', isPostRelease: true, groundingStatus: 'unverified', blocks: [{kind: 'paragraph', text: 'Fixture research claim.'}] } };
let fetchResponse = async (url: string = '') => {
  const path = String(url || '');
  if (path.startsWith('/api/event-research?')) {
    savedResearchCalls++;
    return {
      ok: true,
      async json() { return path.includes(`eventId=${id('a')}`) ? research : { research: null }; },
    };
  }
  if (path === '/api/status') return { ok: true, async json() { return { csrf: 'fixture-token' }; } };
  throw new Error(`Unexpected web request: ${path}`);
};
const timers = [];
const timeouts = [];
const createdUrls = [];
const revokedUrls = [];
const windowEvents = {};
const documentEvents = {};
const documentListeners: Record<string, Array<(...args: any[]) => void>> = {};
const researchLogListeners: Array<(entry: any) => void> = [];
const toasts = [];
const emptyAccuracy = { scored: 0, pending: 0, groups: [], events: [] };
const window = {
  addEventListener(type, fn) { windowEvents[type] = fn; },
  Toastify(options) { return { showToast() { toasts.push(options.text); } }; },
  electronAPI: {
    getCalendar() { calendarCalls++; return calendarResponse(); },
    async getAccuracy() { return emptyAccuracy; },
    async getEventResearch(eventId) { savedResearchCalls++; return eventId === id('a') ? research : null; },
    exportEventAnalysis(eventId, format) { exportCalls.push({eventId, format}); return exportResponse.promise; },
    researchEvent() { researchCalls++; return researchResponse.promise; },
    onResearchLog(fn: (entry: any) => void) { researchLogListeners.push(fn); return () => {}; },
    async getWorkspace() { return { preferences: { indicators: ['cpi'], goldTimeframe: '1h', releaseAlertMinutes: 0 }, trades: [], summary: {open: 0, closed: 0, netPnl: 0} }; },
    async getForecast() { return null; },
    async getGoldMarketData() { return {error: 'Fixture market unavailable'}; }
  }
};
const document = {
  visibilityState: 'visible', getElementById: element, querySelectorAll() { return []; },
  addEventListener(type, fn) { documentEvents[type] = fn; if (!documentListeners[type]) documentListeners[type] = []; documentListeners[type].push(fn); },
  documentElement: { setAttribute() {} }, createElement: element, body: { appendChild() {} },
  createElementNS(ns: string, tagName: string) {
    const attrs: Record<string, string> = {};
    return {
      namespaceURI: ns,
      tagName,
      attributes: attrs,
      innerHTML: '',
      setAttribute(name: string, value: string) { attrs[name] = String(value); },
      getAttribute(name: string) { return Object.hasOwn(attrs, name) ? attrs[name] : null; },
      hasAttribute(name: string) { return Object.hasOwn(attrs, name); }
    };
  }
};
vm.runInNewContext(fs.readFileSync(path.join(ui, 'dist/renderer.js'), 'utf8'), {
  DATA, window, document, Intl, Date: Clock, console,
  fetch: (...args) => fetchResponse(...args),
  URL: { createObjectURL(blob) { createdUrls.push(blob); return 'blob:fixture-export'; }, revokeObjectURL(url) { revokedUrls.push(url); } },
  localStorage: { getItem() { return 'dark'; }, setItem() {} }, location: {protocol: 'http:'},
  setInterval(fn, ms) { timers.push({fn, ms}); }, setTimeout(fn, ms) { timeouts.push({fn, ms}); }, clearTimeout() {}
});
const settle = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  // Drive the calendar poll interval (and any other timers sharing that period).
  const pollTimers = timers.filter(timer => timer.ms === 15000);
  assert(pollTimers.length >= 1, 'A visible calendar refreshes every 15 seconds.');
  const minute = { fn() { pollTimers.forEach(timer => timer.fn()); } };
  minute.fn();
  windowEvents.focus();
  assert.equal(calendarCalls, 1, 'Overlapping initialization, timer and focus share one fetch.');
  first.resolve(schedule);
  await settle();
  await settle();
  assert.equal(window.quantraTerminal.state.calUpcomingOnly, false);
  assert.equal(element('cal-stat-total').textContent, '3');
  assert.equal(element('cal-stat-impact').textContent, '3');
  assert.equal(element('cal-stat-released').textContent, '1', 'Past events without actual values are not counted as received.');
  assert.match(element('cal-stat-next-label').textContent, /Future release/);
  assert.match(element('calendar-rows').innerHTML, /Released CPI &lt;img&gt;/);
  assert.match(element('calendar-rows').innerHTML, />Pending<\/td>/);
  assert.match(element('calendar-rows').innerHTML, /href="https:\/\/example.com\/release"/);
  assert.match(element('calendar-rows').innerHTML, />0\.3%<\/a>/);
  assert.doesNotMatch(element('calendar-rows').innerHTML, /9\.9%/);
  assert.match(element(`pred-cell-${id('a')}`).innerHTML, /Research-reported actual/);
  assert.match(element('calendar-source-status').textContent, /Fixture release source: checked · delayed updates/);
  await window.viewEventAnalysis(id('a'));
  assert.match(element('modal-metrics-bar').innerHTML, /Calendar actual/);
  assert.match(element('modal-metrics-bar').innerHTML, /Research-reported: 9\.9%/);
  assert.doesNotMatch(element('modal-metrics-bar').innerHTML, /Official Actual/);

  calendarResponse = async () => ({error: 'Fixture outage'});
  minute.fn();
  await settle();
  await settle();
  assert.match(element('calendar-rows').innerHTML, />0\.3%<\/a>/, 'An outage preserves received actuals.');
  assert.match(element('calendar-source-status').textContent, /Refresh failed: Fixture outage/);

  calendarResponse = async () => ({...schedule, events: [schedule.events[0], {...schedule.events[1], actual: '0.4%'}, schedule.events[2]]});
  const beforeFocus = calendarCalls;
  windowEvents.focus();
  await settle();
  await settle();
  assert.equal(calendarCalls, beforeFocus + 1);
  assert.match(element('calendar-rows').innerHTML, />0\.4%<\/a>/);
  assert.doesNotMatch(element('calendar-source-status').textContent, /Fixture outage/);
  const beforeHidden = calendarCalls;
  document.visibilityState = 'hidden';
  minute.fn();
  windowEvents.focus();
  assert.equal(calendarCalls, beforeHidden, 'Hidden documents do not poll.');
  document.visibilityState = 'visible';
  window.quantraTerminal.state.view = 'cockpit';
  minute.fn();
  assert.equal(calendarCalls, beforeHidden, 'Other views do not poll the calendar.');
  window.quantraTerminal.state.view = 'calendar';

  const manual = deferred();
  calendarResponse = () => manual.promise;
  const beforeToast = toasts.length;
  const click = element('refresh-calendar').handlers.click();
  assert.equal(element('refresh-calendar').disabled, true);
  assert.equal(toasts.length, beforeToast, 'Manual refresh does not announce success while pending.');
  manual.resolve({error: 'Manual fixture outage'});
  await click;
  assert.equal(element('refresh-calendar').disabled, false);
  assert.match(toasts.at(-1), /Manual fixture outage/);

  researchResponse = deferred();
  fetchResponse = async (url: string = '', options: any = {}) => {
    const path = String(url || '');
    if (path === '/api/status') return { ok: true, async json() { return { csrf: 'fixture-token' }; } };
    if (path === '/api/event-research' && options?.method === 'POST') {
      researchCalls++;
      const body = await researchResponse.promise;
      return { ok: true, status: 200, async json() { return body; } };
    }
    if (path.startsWith('/api/event-research?')) {
      savedResearchCalls++;
      const wants = path.includes(`eventId=${id('a')}`) || path.includes(`eventId=${id('b')}`);
      return { ok: true, async json() { return wants ? research : { research: null }; } };
    }
    throw new Error(`Unexpected web request: ${path}`);
  };
  const analysis = window.analyzeEvent(id('b'));
  await settle();
  const duringAnalysis = element('calendar-rows').innerHTML;
  calendarResponse = async () => schedule;
  minute.fn();
  await settle();
  assert.equal(element('calendar-rows').innerHTML, duringAnalysis, 'Automatic refresh keeps in-flight research controls stable.');
  assert.match(element(`pred-cell-${id('b')}`).innerHTML, /Researching release/);
  researchResponse.resolve(research);
  await analysis;
  await settle();
  assert.match(element(`pred-cell-${id('b')}`).innerHTML, /Research-reported actual/);
  assert.equal(researchCalls, 1, 'Refresh never generates paid AI research.');
  const savedBefore = savedResearchCalls;
  minute.fn();
  await settle();
  await settle();
  assert.equal(savedResearchCalls, savedBefore + 1, 'Received research is restored from memory; only the unsaved event is queried.');
  const template = fs.readFileSync(path.join(ui, 'template.html'), 'utf8');
  assert.doesNotMatch(template, /id="cal-upcoming-only"\s+checked/);
  assert.match(template, /checks for new actuals about every 15 seconds/);
  assert.match(template, /id="modal-export-excel-btn"[^>]*disabled/);
  assert.match(template, /id="modal-export-pdf-btn"[^>]*disabled/);

  await window.viewEventAnalysis(id('c'));
  assert.equal(element('modal-export-excel-btn').disabled, true, 'Unsaved research cannot be exported.');
  const beforeNoResearch = exportCalls.length;
  await element('modal-export-pdf-btn').handlers.click();
  assert.equal(exportCalls.length, beforeNoResearch);

  await window.viewEventAnalysis(id('a'));
  assert.equal(element('modal-export-excel-btn').disabled, false);
  exportResponse = deferred();
  const savedBeforeExport = toasts.length;
  const exportExcel = element('modal-export-excel-btn').handlers.click();
  assert.equal(element('modal-export-excel-btn').disabled, true);
  assert.equal(element('modal-export-pdf-btn').disabled, true);
  assert.equal(toasts.length, savedBeforeExport, 'Export waits for a completed save before showing success.');
  await element('modal-export-pdf-btn').handlers.click();
  assert.equal(exportCalls.length, beforeNoResearch + 1, 'A second click cannot start another in-flight export.');
  await window.viewEventAnalysis(id('b'));
  assert.equal(element('modal-export-pdf-btn').disabled, true, 'Changing modal event preserves the export lock.');
  exportResponse.resolve({success: true, filename: 'cpi-analysis.xlsx'});
  await exportExcel;
  assert.equal(exportCalls.at(-1).eventId, id('a'), 'The export retains the selected event even when the modal changes.');
  assert.equal(exportCalls.at(-1).format, 'xlsx');
  assert.match(toasts.at(-1), /Saved cpi-analysis.xlsx/);
  assert.equal(element('modal-export-pdf-btn').disabled, false);

  exportResponse = deferred();
  const beforeCancel = toasts.length;
  const canceled = element('modal-export-pdf-btn').handlers.click();
  exportResponse.resolve({canceled: true});
  await canceled;
  assert.equal(toasts.length, beforeCancel, 'Canceling the save dialog is quiet.');
  exportResponse = deferred();
  const failed = element('modal-export-pdf-btn').handlers.click();
  exportResponse.resolve({error: 'Fixture export failure'});
  await failed;
  assert.match(toasts.at(-1), /Fixture export failure/);
  assert.equal(element('modal-export-pdf-btn').disabled, false);

  // The browser uses the same saved reports and downloads authenticated binary output.
  window.electronAPI = null;
  const webCalls = [];
  fetchResponse = async (url, options) => {
    webCalls.push({url, options});
    if (url.startsWith('/api/event-research?')) return {ok: true, async json() { return url.endsWith(id('d')) ? research : {research: null}; }};
    if (url === '/api/status') return {ok: true, async json() { return {csrf: 'fixture-token'}; }};
    if (url === '/api/event-analysis/export') return {
      ok: true, headers: {get() { return "attachment; filename*=UTF-8''CPI%20analysis.pdf"; }},
      async blob() { return {type: 'application/pdf'}; }
    };
    throw new Error(`Unexpected browser request: ${url}`);
  };
  await window.viewEventAnalysis(id('d'));
  assert.equal(element('modal-export-pdf-btn').disabled, false, 'Saved browser research enables export.');
  await element('modal-export-pdf-btn').handlers.click();
  const request = webCalls.find(call => call.url === '/api/event-analysis/export');
  assert.equal(request.options.method, 'POST');
  assert.equal(request.options.headers['X-Macro-Token'], 'fixture-token');
  assert.deepEqual(JSON.parse(request.options.body), {eventId: id('d'), format: 'pdf'});
  assert.equal(element('a').download, 'CPI analysis.pdf');
  assert.equal(element('a').clicked, true);
  assert.equal(element('a').removed, true);
  assert.equal(createdUrls.length, 1);
  assert.equal(revokedUrls.length, 0, 'The blob URL remains available until the browser has started its download.');
  timeouts.filter(timer => timer.ms === 60000).at(-1).fn();
  assert.deepEqual(revokedUrls, ['blob:fixture-export']);
  assert.match(toasts.at(-1), /Download started: CPI analysis.pdf/);
  const noDownloadBefore = createdUrls.length;
  fetchResponse = async () => ({ok: false, async json() { return {error: 'Saved report missing'}; }});
  await element('modal-export-pdf-btn').handlers.click();
  assert.match(toasts.at(-1), /Saved report missing/);
  assert.equal(createdUrls.length, noDownloadBefore, 'Failed web exports do not download an error document.');
  assert.equal(researchCalls, 1, 'Opening and exporting saved reports never regenerates AI research.');
  element('calendar-search').handlers.input({target: {value: 'no matching release'}});
  await settle();
  assert.equal(element('cal-stat-total').textContent, '0', 'The summary follows the table search.');
  assert.equal(element('cal-stat-released').textContent, '0');
  assert.equal(element('cal-stat-next').textContent, '—');
  assert.match(element('cal-stat-next-label').textContent, /No upcoming releases/);
  element('calendar-search').handlers.input({target: {value: 'Future release'}});
  await settle();
  assert.equal(element('cal-stat-total').textContent, '1');
  assert.equal(element('cal-stat-impact').textContent, '1');
  assert.equal(element('cal-stat-released').textContent, '0');
  assert.match(element('cal-stat-next-label').textContent, /Future release/);

  // Verify offline icons (no unpkg CDN), modal dialog ARIA, and sequential shortcut sync.
  assert.doesNotMatch(template, /unpkg\.com\/lucide/);
  assert.match(template, /id="analysis-detail-modal"[^>]*aria-hidden="true"/);
  assert.match(template, /id="shortcuts-modal"[^>]*aria-hidden="true"/);
  assert.match(template, /scope="col"[^>]*>AI estimate<\/th>/);
  assert.match(element('shortcuts-modal-list').innerHTML, /Markets &amp; news|Markets & news/);
  assert.match(element('shortcuts-modal-list').innerHTML, /⌘K/);

  // Verify Quant + dead-zone + conditional Gold playbook + SVG forecast positioning strip + real provenance.
  const richEventId = id('e');
  const richResearch = {
    research: {
      predictedValue: '0.3%', unit: '%', rangeLow: 0.2, rangeHigh: 0.4, confidence: 'high',
      quantBaseline: 0.28, appliedAdjustment: 0.02, shockCategory: 'tariff',
      adjustmentRationale: 'Tariff pass-through adds +0.02% to core goods.',
      estimateRationale: 'The estimate lands at 0.3% because the Ridge nowcaster baseline is 0.28% on sticky shelter and firmer gasoline, plus a +0.02% tariff pass-through overlay.',
      quantModelType: 'ridge_regression', quantBaselineMean: 0.25, quantOosMae: 0.08,
      quantDrivers: [
        { id: 'CUSR0000SAH1', label: 'CPI Shelter (lag 1m MoM %)', value: 0.38, beta: 0.42, contribution: 0.041 },
        { id: 'GASREGW', label: 'Retail Gasoline (MoM %)', value: -1.2, beta: 0.15, contribution: -0.011 }
      ],
      ensembleN: 3, model: 'gemini-2.5-flash', leadingInputs: ['CPIAUCSL', 'GASREGW'],
      groundingStatus: 'unverified', goldDirection: 'Neutral (Sideways)', goldBasis: 'rule',
      goldLean: 'in line', withinDeadZone: true, deadZone: 0.1,
      goldIfAbove: 'Bearish (Down)', goldIfBelow: 'Bullish (Up)',
      goldConditional: { ifAbove: 'Bearish (Down)', ifBelow: 'Bullish (Up)', transmission: 'Higher CPI lifts real yields.' },
      blocks: [{ kind: 'heading', text: 'Overview' }, { kind: 'paragraph', text: 'Structured estimate.', status: 'checked', why: 'ok' }],
      check: { checked: 1, unchecked: 0, estimates: 0, total: 1 },
    }
  };
  fetchResponse = async (url) => {
    if (url.startsWith('/api/event-research?')) return { ok: true, async json() { return richResearch; } };
    if (url === '/api/accuracy') {
      const payload = {
          scored: 2, blindScored: 2, legacyScored: 0, pending: 0, minIndependent: 30,
          cohorts: [{
            id: 'blind-inputs', label: 'Blind, with fetched indicators', scored: 2, pending: 0,
            closer: 1, further: 1, tie: 0, closerThanPrevious: 2, furtherFromPrevious: 0, tiePrevious: 0,
            directionHits: 1, directionN: 2, hitLow: 0.1, hitHigh: 0.9, enough: false,
            goldHits: 1, goldN: 2, goldLow: 0.1, goldHigh: 0.9, goldEnough: false, goldPending: 0,
            gold15mHits: 2, gold15mN: 2, gold15mPending: 0,
          }],
          groups: [{
            title: 'CPI m/m', unit: '%', count: 2, mae: 0.05, bias: 0.0,
            pairedModelMae: 0.05, consensusMae: 0.1, consensusCount: 2,
            pairedModelPersistenceMae: 0.05, persistenceMae: 0.15, persistenceCount: 2,
          }],
          legacyGroups: [],
          events: [{
            eventId: richEventId, title: 'CPI m/m', scheduledAt: '2026-10-15T12:30:00Z',
            predictedAt: '2026-10-15T10:30:00Z', hoursBeforeRelease: 2.0, prediction: '0.3%',
            consensus: '0.2%', actual: '0.3%', actualSource: 'https://example.com', actualSourceKind: 'calendar',
            absoluteError: 0, errorUnit: '%', groundingStatus: 'unverified', inputs: ['CPIAUCSL'],
            goldDirection: 'Bearish (Down)', goldBasis: 'rule',
            goldMove15m: { pct: -0.35 }, goldMove: { pct: -0.52 },
          }],
        };
      return { ok: true, status: 200, async json() { return payload; }, async text() { return JSON.stringify(payload); } };
    }
    throw new Error(`Unexpected request: ${url}`);
  };
  await window.viewEventAnalysis(richEventId);
  assert.match(element('modal-analysis-body').innerHTML, /modal-range-svg/);
  assert.match(element('modal-analysis-body').innerHTML, /why-estimate-card/);
  assert.match(element('modal-analysis-body').innerHTML, /Why this estimate · 0\.3%/);
  assert.match(element('modal-analysis-body').innerHTML, /sticky shelter and firmer gasoline/);
  assert.match(element('modal-analysis-body').innerHTML, /why-quant-table/);
  assert.match(element('modal-analysis-body').innerHTML, /CUSR0000SAH1/);
  assert.match(element('modal-analysis-body').innerHTML, /\+0\.041/);
  assert.match(element('modal-analysis-body').innerHTML, /gold-playbook-grid/);
  assert.match(element('modal-model-name').textContent, /Quant nowcaster · gemini-2\.5-flash · 3-run median · 2 FRED inputs/);

  // Verify Accuracy table separates 15m/60m moves and shows persistence + 15m Gold columns.
  element('calendar-search').handlers.input({ target: { value: '' } });
  await settle();
  assert.match(element('accuracy-content').innerHTML, /Gold 15m right/);
  assert.match(element('accuracy-content').innerHTML, /Closer \/ further vs previous/);
  assert.match(element('accuracy-content').innerHTML, /acc-move-list/);
  assert.match(element('accuracy-content').innerHTML, /15m: -0\.35%/);
  assert.match(element('accuracy-content').innerHTML, /60m: -0\.52%/);
  assert.match(element('accuracy-content').innerHTML, /acc-win/);
  assert.match(element('accuracy-content').innerHTML, /acc-gate-bar/);

  // 1. CSS contract checks on built web/style.css.
  const styleCss = fs.readFileSync(path.join(ui, 'style.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const cssRules = new Map<string, string[]>();
  for (const match of styleCss.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = match[1].split(',').map((s: string) => s.replace(/\s+/g, ' ').trim()).filter(Boolean);
    const body = match[2];
    for (const selector of selectors) {
      const list = cssRules.get(selector) || [];
      list.push(body);
      cssRules.set(selector, list);
    }
  }
  const hasBoundedDim = (decl: string, prop: 'width' | 'height') => {
    const m = decl.match(new RegExp(`(?:^|;)\\s*${prop}\\s*:\\s*([0-9]+(?:\\.[0-9]+)?)(px|rem|em)\\s*(?:;|$)`));
    if (!m) return false;
    const val = Number(m[1]);
    return val > 0 && (m[2] === 'px' ? val <= 32 : val <= 2.5);
  };
  const hasFlexNoShrink = (decl: string) => /(?:^|;)\s*(?:flex-shrink\s*:\s*0|flex\s*:\s*none)\s*(?:;|$)/.test(decl);
  const lucideBaseDecls = cssRules.get(':where(svg.lucide)') || [];
  assert(lucideBaseDecls.some(hasFlexNoShrink), ':where(svg.lucide) must prevent flex shrinkage.');
  for (const selector of [
    '.modal-metric-box .metric-val svg',
    '.modal-postmortem-banner .banner-title svg',
    '.modal-notice-banner .notice-title svg',
    '.analysis-citation-link svg'
  ]) {
    const combined = (cssRules.get(selector) || []).join(';');
    assert(hasBoundedDim(combined, 'width'), `${selector} must set a bounded width.`);
    assert(hasBoundedDim(combined, 'height'), `${selector} must set a bounded height.`);
    assert(hasFlexNoShrink(combined), `${selector} must set flex-shrink: 0.`);
  }
  const metricValDecls = cssRules.get('.modal-metric-box .metric-val') || [];
  assert(
    metricValDecls.some((d: string) => /(?:^|;)\s*overflow-wrap\s*:\s*break-word\s*(?:;|$)/.test(d)),
    '.modal-metric-box .metric-val must use overflow-wrap: break-word.'
  );
  assert(
    metricValDecls.every((d: string) => !/(?:^|;)\s*overflow-wrap\s*:\s*anywhere\s*(?:;|$)/.test(d)),
    '.modal-metric-box .metric-val must not use overflow-wrap: anywhere.'
  );
  const citationListDecls = (cssRules.get('.analysis-citation-list') || []).join(';');
  const citationLinkDecls = (cssRules.get('.analysis-citation-link') || []).join(';');
  assert(
    /(?:^|;)\s*grid-template-columns\s*:\s*minmax\(\s*0\s*,\s*1fr\s*\)\s*(?:;|$)/.test(citationListDecls)
    || /(?:^|;)\s*min-width\s*:\s*0\s*(?:;|$)/.test(citationLinkDecls),
    '.analysis-citation-list must constrain its grid track (minmax(0, 1fr)) or .analysis-citation-link must set min-width: 0 so long URLs truncate instead of overflowing.'
  );

  // 2. Offline Lucide SVG rendering check (icons.ts).
  const expectedIcons = ['sparkles', 'minus', 'info', 'external-link'];
  interface MockSvgNode {
    tagName: string;
    innerHTML: string;
    attributes: Record<string, string>;
    getAttribute(name: string): string | null;
    hasAttribute(name: string): boolean;
  }
  interface MockIconPlaceholder {
    tagName: string;
    getAttribute(name: string): string | null;
    replaceWith(replacement: MockSvgNode): void;
  }
  const mockNodes: (MockIconPlaceholder | MockSvgNode)[] = [];
  for (const name of expectedIcons) {
    const attrs: Record<string, string> = { 'data-lucide': name };
    const placeholder: MockIconPlaceholder = {
      tagName: 'i',
      getAttribute(attr: string) { return Object.hasOwn(attrs, attr) ? attrs[attr] : null; },
      replaceWith(replacement: MockSvgNode) {
        const idx = mockNodes.indexOf(placeholder);
        if (idx !== -1) mockNodes[idx] = replacement;
      }
    };
    mockNodes.push(placeholder);
  }
  const mockRoot = {
    children: mockNodes,
    querySelectorAll(selector: string) { return selector === '[data-lucide]' ? [...mockNodes] : []; }
  };
  window.lucide.createIcons({ root: mockRoot });
  assert.equal(new Set(mockRoot.children).size, expectedIcons.length, 'createElementNS must return a fresh node per icon.');
  expectedIcons.forEach((name, idx) => {
    const svg = mockRoot.children[idx] as MockSvgNode;
    assert.equal(svg.tagName, 'svg');
    assert.equal(svg.getAttribute('viewBox'), '0 0 24 24');
    assert.equal(svg.getAttribute('width'), '16');
    assert.equal(svg.getAttribute('height'), '16');
    assert.equal(svg.hasAttribute('width'), true);
    assert.equal(svg.hasAttribute('height'), true);
    assert.equal(svg.getAttribute('aria-hidden'), 'true');
    assert.equal(svg.getAttribute('class'), `lucide lucide-${name}`);
    assert(svg.innerHTML.length > 0, `Rendered SVG for ${name} must include icon geometry.`);
  });

  // 3. Modal state coverage: FOMC pre-release, post-release, and past-pending.
  const fomcPreId = id('f');
  const fomcPostId = id('g');
  const pastPendingId = id('h');
  const fomcPreResearch = {
    research: {
      predictedValue: '4.00%', unit: '%', rangeLow: 3.75, rangeHigh: 4.25, confidence: 'high',
      hoursBeforeRelease: 3.4, groundingStatus: 'unverified', goldDirection: 'Neutral (Sideways)',
      evidenceWarning: 'Source support is unavailable. Treat this report as unverified analysis.',
      blocks: [
        { kind: 'heading', text: 'Likely outcome' },
        { kind: 'paragraph', text: 'Policy rate expected to hold at 4.00%.', status: 'checked', why: 'ok' }
      ],
      backgroundSources: [
        { title: 'Federal Reserve Statement', url: 'https://www.federalreserve.gov/newsevents/pressreleases.htm' }
      ],
      check: { checked: 1, unchecked: 0, estimates: 0, total: 1 }
    }
  };
  const fomcPostResearch = {
    research: {
      predictedValue: '4.00%', actualValue: '4.00%', isPostRelease: true, predictionOutcome: 'Accurate',
      groundingStatus: 'grounded', evidenceVersion: 1, goldDirection: 'Neutral (Sideways)',
      blocks: [
        { kind: 'heading', text: 'Post-mortem breakdown' },
        { kind: 'paragraph', text: 'Outcome matched the 4.00% forecast.', citations: [1], status: 'checked', why: 'ok' }
      ],
      sources: [
        { id: 1, agency: 'Federal Reserve', title: 'FOMC Statement', url: 'https://www.federalreserve.gov/monetarypolicy/fomc.htm' }
      ],
      check: { checked: 1, unchecked: 0, estimates: 0, total: 1 }
    }
  };
  const modalSchedule = {
    ...schedule,
    events: [
      ...schedule.events,
      event('f', 'FOMC Press Conference', 60000),
      event('g', 'FOMC Rate Decision', -60000, '4.00%'),
      event('h', 'FOMC Minutes', -30000)
    ]
  };
  const routedResearchIds = new Set<string>();
  fetchResponse = async (url: string) => {
    if (url === '/api/calendar') return { ok: true, async json() { return modalSchedule; } };
    if (url === '/api/accuracy') { const payload = { ...emptyAccuracy, cohorts: [], legacyGroups: [] }; return { ok: true, status: 200, async json() { return payload; }, async text() { return JSON.stringify(payload); } }; }
    if (url.startsWith('/api/event-research?')) {
      const evId = new URL(url, 'http://localhost').searchParams.get('eventId') || '';
      routedResearchIds.add(evId);
      if (evId === fomcPreId) return { ok: true, async json() { return fomcPreResearch; } };
      if (evId === fomcPostId) return { ok: true, async json() { return fomcPostResearch; } };
      return { ok: true, async json() { return { research: null }; } };
    }
    throw new Error(`Unexpected modal coverage request: ${url}`);
  };
  await element('refresh-calendar').handlers.click();
  await settle();

  await window.viewEventAnalysis(fomcPreId);
  assert.match(element('modal-metrics-bar').innerHTML, /4\.00%/);
  assert.match(element('modal-metrics-bar').innerHTML, /Neutral \(Sideways\)/);
  assert.match(element('modal-metrics-bar').innerHTML, /data-lucide="sparkles"/);
  assert.match(element('modal-metrics-bar').innerHTML, /data-lucide="minus"/);
  assert.doesNotMatch(element('modal-analysis-body').innerHTML, /analysis-evidence-note/);
  assert.match(element('modal-analysis-body').innerHTML, /analysis-citation-link[\s\S]*data-lucide="external-link"/);

  await window.viewEventAnalysis(fomcPostId);
  assert.match(element('modal-metrics-bar').className, /is-post-release/);
  assert.match(element('modal-analysis-body').innerHTML, /modal-postmortem-banner[\s\S]*data-lucide="check-circle"/);
  assert.match(element('modal-analysis-body').innerHTML, /analysis-citation-link[\s\S]*data-lucide="external-link"/);
  assert.doesNotMatch(element('modal-analysis-body').innerHTML, /analysis-evidence-note/);

  await window.viewEventAnalysis(pastPendingId);
  assert.match(element('modal-analysis-body').innerHTML, /modal-notice-banner[\s\S]*notice-title[\s\S]*data-lucide="info"/);
  assert.match(element('modal-analysis-body').innerHTML, /modal-notice-banner[\s\S]*data-lucide="zap"/);
  assert(routedResearchIds.has(fomcPreId) && routedResearchIds.has(fomcPostId) && routedResearchIds.has(pastPendingId));

  // 4. Crawl-grounded provenance labels (free local crawl without Google Search quota).
  const crawledId = id('i');
  const crawledResearch = {
    research: {
      predictedValue: '0.2%', unit: '%', confidence: 'high', crawlUsed: true, crawledCount: 2,
      searchUsed: false, searchUnavailable: null, groundingStatus: 'grounded', evidenceVersion: 1,
      model: 'gemini-2.5-flash', goldDirection: 'Neutral (Sideways)',
      blocks: [
        { kind: 'heading', text: 'Quantitative component build-up' },
        { kind: 'paragraph', text: 'Cleveland Fed Inflation Nowcast shows 0.24% headline CPI [1].', citations: [1], status: 'checked', why: 'Supported by the cited crawled primary source.' }
      ],
      sources: [
        { id: 1, agency: 'Federal Reserve Bank of Cleveland', title: 'Cleveland Fed Inflation Nowcasting', url: 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting', evidence: 'crawled source' }
      ],
      check: { checked: 1, unchecked: 0, estimates: 0, total: 1 }
    }
  };
  fetchResponse = async (url: string) => {
    if (url.startsWith('/api/event-research?')) return { ok: true, async json() { return crawledResearch; } };
    throw new Error(`Unexpected crawl check request: ${url}`);
  };
  await window.viewEventAnalysis(crawledId);
  assert.doesNotMatch(element('modal-analysis-body').innerHTML, /analysis-evidence-note|free local crawl/);
  assert.match(element('modal-analysis-body').innerHTML, /Crawled sources · 1/);
  assert.match(element('modal-analysis-body').innerHTML, /<a href="https:\/\/www\.clevelandfed\.org\/indicators-and-data\/inflation-nowcasting"[^>]*class="citation-inline-badge"/);
  assert.match(element('modal-model-name').textContent, /1 crawled source/);

  // 5. In-app source viewer popup (<dialog closedby="any"> + click interception without redirecting).
  assert.match(template, /<dialog id="source-viewer-dialog" class="source-popup-dialog" closedby="any" aria-labelledby="source-popup-title">/);
  assert.doesNotMatch(template, /id="source-viewer-dialog"[^>]*(?:role="dialog"|aria-modal)/);
  assert.match((cssRules.get('dialog.source-popup-dialog:modal') || []).join(';'), /overscroll-behavior\s*:\s*contain/);
  assert.match((cssRules.get('dialog.source-popup-dialog::backdrop') || []).join(';'), /overflow\s*:\s*hidden/);
  assert.match((cssRules.get('dialog.source-popup-dialog::backdrop') || []).join(';'), /overscroll-behavior\s*:\s*contain/);
  const dialogEl = element('source-viewer-dialog');
  let showModalCalls = 0;
  let closeCalls = 0;
  dialogEl.open = false;
  dialogEl.showModal = () => { showModalCalls++; dialogEl.open = true; };
  dialogEl.close = () => { closeCalls++; dialogEl.open = false; dialogEl.handlers.close?.(); };
  const stageEl = element('source-popup-stage');
  const mountedNodes: any[] = [];
  stageEl.appendChild = (node: any) => { mountedNodes.push(node); };

  const fakeLink = {
    dataset: { sourceTitle: 'Cleveland Fed Inflation Nowcasting', sourceAgency: '[1] Federal Reserve Bank of Cleveland' },
    hasAttribute: () => false,
    getAttribute: (name: string) => name === 'href' ? 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting' : null,
    querySelector: () => null,
    textContent: 'Cleveland Fed Inflation Nowcasting'
  };
  let prevented = false;
  const clickEvt = {
    defaultPrevented: false, button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false,
    preventDefault() { prevented = true; this.defaultPrevented = true; },
    target: { closest: (sel: string) => sel === 'a[href]' ? fakeLink : null }
  };
  for (const fn of (documentListeners.click || [])) fn(clickEvt);
  await settle();
  assert.equal(prevented, true, 'Clicking an external source link must prevent default redirect.');
  assert.equal(showModalCalls, 1, 'Clicking a source link must open the native modal <dialog>.');
  assert.equal(element('source-popup-title').textContent, 'Cleveland Fed Inflation Nowcasting');
  assert.equal(element('source-popup-agency').textContent, '[1] Federal Reserve Bank of Cleveland');
  assert.equal(element('source-popup-url').textContent, 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting');
  assert.equal(mountedNodes.length, 1, 'Source popup mounts a preview frame/webview in the stage.');
  dialogEl.close();
  assert.equal(closeCalls, 1);
  assert.equal(stageEl.innerHTML, '', 'Closing the source popup clears the mounted preview stage.');

  // 6. Live AI Research Terminal popup (<dialog closedby="any"> + real-time crawl & AI log streaming).
  assert.match(template, /<dialog id="research-terminal-dialog" class="research-term-dialog" closedby="any" aria-labelledby="research-term-title">/);
  assert.doesNotMatch(template, /id="research-terminal-dialog"[^>]*(?:role="dialog"|aria-modal)/);
  assert.match((cssRules.get('dialog.research-term-dialog:modal') || []).join(';'), /overscroll-behavior\s*:\s*contain/);
  assert.match((cssRules.get('dialog.research-term-dialog::backdrop') || []).join(';'), /overflow\s*:\s*hidden/);
  assert.match((cssRules.get('dialog.research-term-dialog::backdrop') || []).join(';'), /overscroll-behavior\s*:\s*contain/);
  const termDialog = element('research-terminal-dialog');
  let termShowCalls = 0;
  termDialog.open = false;
  termDialog.showModal = () => { termShowCalls++; termDialog.open = true; };
  termDialog.close = () => { termDialog.open = false; termDialog.handlers.close?.(); };

  window.electronAPI = {
    isElectron: true,
    researchEvent() { researchCalls++; return researchResponse.promise; },
    async getEventResearch() { return null; },
    async getAccuracy() { return emptyAccuracy; },
  };
  researchResponse = deferred();
  fetchResponse = async (url: string = '', options: any = {}) => {
    const path = String(url || '');
    if (path === '/api/status') return { ok: true, async json() { return { csrf: 'fixture-token' }; } };
    if (path === '/api/event-research' && options?.method === 'POST') {
      researchCalls++;
      const body = await researchResponse.promise;
      return { ok: true, status: 200, async json() { return body; } };
    }
    if (path.startsWith('/api/event-research?')) {
      return { ok: true, async json() { return { research: null }; } };
    }
    throw new Error(`Unexpected web request: ${path}`);
  };
  const streamEventId = id('c');
  const streamRun = window.analyzeEvent(streamEventId);
  assert.equal(termShowCalls, 1, 'Clicking Analyze must pop open the live AI Research Terminal dialog.');
  assert.match(element('research-term-cmd').innerHTML, /macro-terminal/);
  assert.match(element(`research-cell-${streamEventId}`).innerHTML, /openResearchTerminal/);
  assert.equal(element('research-term-bg').hidden, false);
  assert.equal(element('research-term-view').hidden, true);
  for (const fn of researchLogListeners) {
    fn({ eventId: streamEventId, stage: 'crawl', tag: 'GET', msg: 'Fetching Cleveland Fed', detail: 'https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting' });
    fn({ eventId: streamEventId, type: 'block', stage: 'prompt', tag: 'SYS', title: 'System Prompt (42 chars)', body: 'You are an institutional macro economist.' });
    fn({ eventId: streamEventId, type: 'chunk', streamId: 's1', stage: 'prompt', tag: 'AI', title: 'AI Response · gemini/gemini-2.5-flash', kind: 'response', text: '{"predictedValue": ' });
    fn({ eventId: streamEventId, type: 'chunk', streamId: 's1', stage: 'prompt', tag: 'AI', title: 'AI Response · gemini/gemini-2.5-flash', kind: 'response', text: '"0.2%"}' });
    fn({ eventId: streamEventId, stage: 'prompt', level: 'ok', tag: 'OK', msg: 'Completed gemini/gemini-2.5-flash in 2.1s' });
  }
  assert.match(element('research-term-lines').innerHTML, /Fetching Cleveland Fed/);
  assert.match(element('research-term-lines').innerHTML, /rt-detail-link/);
  assert.match(element('research-term-lines').innerHTML, /System Prompt \(42 chars\)/);
  assert.match(element('research-term-lines').innerHTML, /You are an institutional macro economist\./);
  assert.match(element('research-term-lines').innerHTML, /AI Response · gemini\/gemini-2\.5-flash/);
  assert.match(element('research-term-lines').innerHTML, /0\.2%/);
  researchResponse.resolve({
    research: {
      predictedValue: '0.2%', goldDirection: 'Bullish (Up)', model: 'gemini-2.5-flash',
      crawlUsed: true, crawledCount: 3, groundingStatus: 'grounded',
      blocks: [{ kind: 'paragraph', text: 'Done.' }]
    }
  });
  await streamRun;
  assert.equal(element('research-term-bg').hidden, true);
  assert.equal(element('research-term-view').hidden, false);
  assert.match(element('research-term-summary').textContent, /Forecast: 0\.2%/);
  termDialog.close();

  console.log('PASS: calendar refresh, source attribution, in-flight preservation, saved-analysis exports, stable event selection, save cancellation, binary browser download, export errors, range visual, Gold playbook, accuracy benchmarks, crawl provenance, source popup, live AI terminal and offline icons.');
})().catch(error => { console.error(error); process.exitCode = 1; });
