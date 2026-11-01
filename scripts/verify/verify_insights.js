"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
// Isolated renderer checks: no network requests, provider keys or live ledger writes.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const ui = path.resolve(__dirname, '../../electron/ui');
const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
const DATA = JSON.parse(html.match(/const DATA = (.*?);<\/script>/s)[1]);
const elements = new Map();
function element(id) {
    if (!elements.has(id))
        elements.set(id, { id, style: {}, dataset: {}, value: '1h', checked: false, handlers: {}, classList: { add() { }, remove() { }, toggle() { } },
            addEventListener(type, fn) { this.handlers[type] = fn; }, setAttribute() { }, removeAttribute() { }, querySelectorAll() { return []; }, querySelector() { return null; }, scrollIntoView() { }, appendChild() { }, remove() { } });
    return elements.get(id);
}
const now = Date.now();
let analysisCalls = 0;
const candle = i => ({ time: new Date(now - (300 - i) * 3600000).toISOString(), open: 2000 + i, close: 2001 + i, low: 1999 + i, high: 2002 + i });
const candles = Array.from({ length: 300 }, (_, i) => candle(i));
const market = { timeframe: '1h', stale: false, candles, closedCandles: candles, asOf: candles.at(-1).time, fetchedAt: new Date().toISOString(), provider: 'Fixture feed' };
const analytics = { calendar: { scored: 0, pending: 0, groups: [], events: [] }, indicators: { scored: 1, pending: 1, groups: [{ name: 'CPI <img>', unit: '%', scored: 1, pending: 1, mae: .1, baselineMae: .2, bias: .1 }], events: [] }, technical: { total: 1, events: [{ analyzedAt: new Date().toISOString(), timeframe: '1h', bias: 'bullish', zones: [{ label: 'Support <img>', outcome: 'touched' }], evaluatedBars: 2, coverage: 'observed' }] } };
const window = { addEventListener() { }, electronAPI: { getCalendar: async () => ({ source: 'Fixture calendar', fetchedAt: new Date().toISOString(), events: [{ id: 'a'.repeat(24), title: 'CPI <img>', impact: 'High', timeKnown: true, date: new Date(now + 3600000).toISOString(), consensus: '0.3%' }] }), getWorkspace: async () => ({ preferences: { indicators: ['cpi', 'jobs'], goldTimeframe: '1h', releaseAlertMinutes: 0 }, trades: [], summary: { open: 0, closed: 0, netPnl: 0 } }), getAccuracy: async () => analytics.calendar, getAnalytics: async () => analytics, getGoldMarketData: async () => ({ market }), getForecast: async () => null, analyzeTechnical: async () => { analysisCalls++; throw Error('No automatic analysis allowed'); } } };
const document = { getElementById: element, querySelectorAll() { return []; }, addEventListener() { }, documentElement: { setAttribute() { } }, createElement: element, body: { appendChild() { } } };
vm.runInNewContext(fs.readFileSync(path.join(ui, 'dist/renderer.js'), 'utf8'), { DATA, window, document, localStorage: { getItem() { return 'dark'; }, setItem() { } }, location: { protocol: 'http:' }, Intl, Date, setInterval() { }, setTimeout() { }, clearTimeout() { }, console });
(async () => {
    await new Promise(resolve => setImmediate(resolve));
    for (const name of ['showToast', 'analyzeEvent', 'viewEventAnalysis', 'runPostMortem']) {
        assert.equal(typeof window[name], 'function', `The bundled renderer exposes ${name} for inline UI actions.`);
    }
    assert.match(element('daily-briefing-content').innerHTML, /Macro direction/);
    assert.match(element('daily-briefing-content').innerHTML, /CPI &lt;img&gt;/);
    assert.match(element('daily-briefing-content').innerHTML, /XAU\/USD relative value/);
    assert.match(element('fx-source-status').textContent, /Indicative XAUS gold feed/);
    window.quantraTerminal.switchView('exogenous');
    assert.match(element('exo-pairs-container').innerHTML, /XAU\/USD/);
    assert.doesNotMatch(element('exo-pairs-container').innerHTML, /AUD\/USD|EUR\/USD|USD\/JPY/);
    assert.match(element('exo-pairs-container').innerHTML, /gold-hero-price">2,300\.00/);
    assert.match(element('exo-pairs-container').innerHTML, /USD \/ oz/);
    assert.match(element('source-health-content').innerHTML, /Reference periods/);
    assert.equal(analysisCalls, 0);
    assert.match(element('watchlist-content').innerHTML, /Gold/);
    assert.match(element('scorecard-rows').innerHTML, /USD points/);
    const calculated = window.quantraTerminal.computeMacroCalculations();
    assert(Math.abs(calculated.indicators.reduce((sum, item) => sum + window.quantraTerminal.scoreContribution(calculated, item), 0) - calculated.netScore) < .051);
    assert.equal(window.quantraTerminal.calendarSurprise('0.4%', '0.3%'), '+0.10 pp');
    assert.equal(window.quantraTerminal.calendarSurprise('150K', '0.1M'), '+50.00 K');
    assert.equal(window.quantraTerminal.calendarSurprise('150K', '150'), '—');
    assert.equal(window.quantraTerminal.calendarSurprise('0.4%', '150K'), '—');
    assert.equal(window.quantraTerminal.calendarSurprise('not released', '0.3%'), '—');
    window.quantraTerminal.switchView('workspace');
    await new Promise(resolve => setImmediate(resolve));
    assert.match(element('workspace-content').innerHTML, /Record paper entry/);
    assert.match(element('workspace-content').innerHTML, /No background notification/);
    window.quantraTerminal.switchView('accuracy');
    await new Promise(resolve => setImmediate(resolve));
    assert.match(element('analytics-content').innerHTML, /Persistence MAE/);
    assert.match(element('analytics-content').innerHTML, /Support &lt;img&gt;/);
    assert(!element('analytics-content').innerHTML.includes('Support <img>'));
    assert.equal(analysisCalls, 0);
    window.quantraTerminal.switchView('cockpit');
    assert.match(element('daily-briefing-content').innerHTML, /recently received/);
    for (const view of ['calendar', 'cockpit', 'exogenous', 'observatory', 'technical', 'accuracy', 'workspace']) {
        window.quantraTerminal.switchView(view);
        await new Promise(resolve => setImmediate(resolve));
        assert.equal(window.quantraTerminal.state.view, view, `${view} uses the shared application state.`);
    }
    assert.equal(analysisCalls, 0, 'Navigating every view never starts paid AI analysis.');
    assert(!html.includes('id="ta-auto"'));
    assert(!html.includes('id="ta-live"'));
    console.log('PASS: full app initialization, briefing integration, source labels, accuracy rendering, HTML escaping, navigation and manual-only analysis.');
})().catch(error => { console.error(error); process.exitCode = 1; });
