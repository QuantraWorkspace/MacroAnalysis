// Isolated calendar renderer checks; no provider requests, AI calls or ledger writes.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { stripTypeScriptTypes } = require('node:module');
const ui = path.resolve(__dirname, '../electron/ui');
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
    scrollIntoView() {}, appendChild() {}, remove() {}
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
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const first = deferred();
let calendarCalls = 0;
let calendarResponse = () => first.promise;
let researchResponse;
let researchCalls = 0;
let savedResearchCalls = 0;
const research = { research: { predictedValue: '0.2%', actualValue: '9.9%', isPostRelease: true, groundingStatus: 'unverified', blocks: [{kind: 'paragraph', text: 'Fixture research claim.'}] } };
const timers = [];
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
vm.runInNewContext(stripTypeScriptTypes(fs.readFileSync(path.join(ui, 'app.ts'), 'utf8')), {
  DATA, window, document, Intl, Date: Clock, console,
  localStorage: { getItem() { return 'dark'; }, setItem() {} }, location: {protocol: 'http:'},
  setInterval(fn, ms) { timers.push({fn, ms}); }, setTimeout() {}, clearTimeout() {}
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
  console.log('PASS: calendar refresh deduplication, visible polling, focus, delayed values, outage retention, source attribution, released rows, honest manual refresh, research labeling and in-flight preservation.');
})().catch(error => { console.error(error); process.exitCode = 1; });
