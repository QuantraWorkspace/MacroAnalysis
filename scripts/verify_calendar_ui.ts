// Isolated calendar renderer checks; no provider requests, AI calls or ledger writes.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ui = path.resolve(__dirname, '../../electron/ui');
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
let fetchResponse = async () => { throw new Error('Unexpected web request'); };
const research = { research: { predictedValue: '0.2%', actualValue: '9.9%', isPostRelease: true, groundingStatus: 'unverified', blocks: [{kind: 'paragraph', text: 'Fixture research claim.'}] } };
const timers = [];
const timeouts = [];
const createdUrls = [];
const revokedUrls = [];
const windowEvents = {};
const documentEvents = {};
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
    async getWorkspace() { return { preferences: { indicators: ['cpi'], goldTimeframe: '1h', releaseAlertMinutes: 0 }, trades: [], summary: {open: 0, closed: 0, netPnl: 0} }; },
    async getForecast() { return null; },
    async getGoldMarketData() { return {error: 'Fixture market unavailable'}; }
  }
};
const document = {
  visibilityState: 'visible', getElementById: element, querySelectorAll() { return []; },
  addEventListener(type, fn) { documentEvents[type] = fn; },
  documentElement: { setAttribute() {} }, createElement: element, body: { appendChild() {} }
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
  const minute = timers.find(timer => timer.ms === 60000);
  assert(minute, 'A visible calendar refreshes every minute.');
  minute.fn();
  windowEvents.focus();
  assert.equal(calendarCalls, 1, 'Overlapping initialization, timer and focus share one fetch.');
  first.resolve(schedule);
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
  assert.match(element('calendar-rows').innerHTML, />0\.3%<\/a>/, 'An outage preserves received actuals.');
  assert.match(element('calendar-source-status').textContent, /Refresh failed: Fixture outage/);

  calendarResponse = async () => ({...schedule, events: [schedule.events[0], {...schedule.events[1], actual: '0.4%'}, schedule.events[2]]});
  const beforeFocus = calendarCalls;
  windowEvents.focus();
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
  const analysis = window.analyzeEvent(id('b'));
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
  assert.equal(savedResearchCalls, savedBefore + 1, 'Received research is restored from memory; only the unsaved event is queried.');
  const template = fs.readFileSync(path.join(ui, 'template.html'), 'utf8');
  assert.doesNotMatch(template, /id="cal-upcoming-only"\s+checked/);
  assert.match(template, /free source is checked at most every two minutes/);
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
  console.log('PASS: calendar refresh, source attribution, in-flight preservation, saved-analysis exports, stable event selection, save cancellation, binary browser download and export errors.');
})().catch(error => { console.error(error); process.exitCode = 1; });
