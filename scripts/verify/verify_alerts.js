"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
// Alert rules, thresholds, quiet hours and dedupe, with fixtures (no DOM, no network).
const assert = require('node:assert/strict');
const path = require('node:path');
const esbuild = require('esbuild');
const bundle = esbuild.buildSync({
    entryPoints: [path.resolve(__dirname, '../../electron/ui/modules/alerts/rules.ts')],
    bundle: true, format: 'cjs', platform: 'node', write: false,
}).outputFiles[0].text;
const mod = { exports: {} };
new Function('module', 'exports', 'require', bundle)(mod, mod.exports, require);
const { DEFAULT_SETTINGS, evaluateAlerts, dedupe, inQuietHours } = mod.exports;
const now = new Date('2026-11-06T14:00:00Z');
const events = [
    { id: 'nfp1', title: 'Non-Farm Employment Change', currency: 'USD', impact: 'High', date: '2026-11-06T13:30:00Z', actual: '180K', consensus: '150K', previous: '120K' },
    { id: 'old', title: 'CPI m/m', currency: 'USD', impact: 'High', date: '2026-11-01T13:30:00Z', actual: '0.3%', consensus: '0.3%' },
    { id: 'eur', title: 'German CPI', currency: 'EUR', impact: 'High', date: '2026-11-06T13:00:00Z', actual: '2%' },
    { id: 'future', title: 'ISM Services PMI', currency: 'USD', impact: 'High', date: '2026-11-06T15:00:00Z', actual: '' },
];
const market = [
    { id: 'claims', name: 'Initial jobless claims', value: 194, date: '2026-10-24', zscore: -1.84, percentile: 1.5, lookback: '5y' },
    { id: 'hy', name: 'HY spread', value: 3.2, date: '2026-10-29', zscore: 0.5, percentile: 60 },
    { id: 'nfci', name: 'NFCI', status: 'refresh_failed', value: null },
];
const series = [
    { id: 'ism', name: 'Manufacturing PMI', release: { state: 'overdue', manual: true, nextReference: '2026-09-01', expectedRelease: '2026-10-02' } },
    { id: 'cpi', name: 'CPI', release: { state: 'current', nextReference: '2026-10-01', expectedRelease: '2026-11-15' } },
];
// First run: records USD / gold state without alerting on it.
let r = evaluateAlerts({ now, events, market, series, usd: { score: 16.6, stance: 'MODERATELY HAWKISH' }, gold: { bias: 'bearish', label: 'WEAK BEARISH' } }, {}, DEFAULT_SETTINGS);
const ids = r.alerts.map(a => a.id).sort();
assert.deepEqual(ids, ['market:claims:2026-10-24', 'overdue:ism:2026-09-01', 'release:nfp1']);
const release = r.alerts.find(a => a.type === 'release');
assert.equal(release.body, 'Actual 180K · forecast 150K · previous 120K');
assert.match(r.alerts.find(a => a.type === 'overdue').title, /manual update overdue/);
assert.deepEqual(r.memory, { usdStance: 'MODERATELY HAWKISH', usdSign: 1, goldBias: 'bearish' });
// Sign flip and gold bias change alert against stored memory.
const r2 = evaluateAlerts({ now, usd: { score: -18, stance: 'MODERATELY DOVISH' }, gold: { bias: 'bullish', label: 'BULLISH' } }, r.memory, DEFAULT_SETTINGS);
assert.equal(r2.alerts.length, 2);
assert.equal(r2.alerts[0].title, 'USD score changed sign');
assert.equal(r2.alerts[0].severity, 'warning');
assert.equal(r2.alerts[1].body, 'bearish → BULLISH');
// Thresholds and toggles.
const strict = { ...DEFAULT_SETTINGS, zThreshold: 1.5, pctLow: 1, enabled: { ...DEFAULT_SETTINGS.enabled, overdue: false, release: false } };
const r3 = evaluateAlerts({ now, events, market, series }, {}, strict);
assert.deepEqual(r3.alerts.map(a => a.id), ['market:claims:2026-10-24']);
assert.match(r3.alerts[0].body, /z -1.84/);
// Dedupe: the same alert never repeats.
const seen = new Set();
assert.equal(dedupe(r.alerts, seen).length, 3);
assert.equal(dedupe(evaluateAlerts({ now, events, market, series }, {}, DEFAULT_SETTINGS).alerts, seen).length, 0);
// Quiet hours, including windows that cross midnight.
const at = (h, m = 0) => { const d = new Date(2026, 10, 6, h, m); return d; };
const quiet = { enabled: true, start: '22:00', end: '07:00' };
assert.equal(inQuietHours(at(23), quiet), true);
assert.equal(inQuietHours(at(6, 59), quiet), true);
assert.equal(inQuietHours(at(7), quiet), false);
assert.equal(inQuietHours(at(12), { enabled: true, start: '12:00', end: '13:00' }), true);
assert.equal(inQuietHours(at(23), { ...quiet, enabled: false }), false);
console.log('PASS: alert rules, sign/stance changes, thresholds, toggles, dedupe and quiet hours.');
