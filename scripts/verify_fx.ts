// FX pair scores, ranking and CB / pair-flip alerts, with fixtures (no DOM, no network).
const assert = require('node:assert/strict');
const path = require('node:path');
const esbuild = require('esbuild');

function load(file: string) {
  const out = esbuild.buildSync({ entryPoints: [path.resolve(__dirname, '../../web', file)], bundle: true, format: 'cjs', platform: 'node', write: false }).outputFiles[0].text;
  const mod: any = { exports: {} };
  new Function('module', 'exports', 'require', out)(mod, mod.exports, require);
  return mod.exports;
}
const { pairScores, rankPairs, rankCurrencies, daysUntil, PAIRS, boardPairScores, scaleGoldScore } = load('features/fx/pairs.ts');
const { evaluateAlerts, DEFAULT_SETTINGS } = load('features/alerts/rules.ts');

const scores = { USD: { score: 16.6 }, EUR: { score: -1.4 }, JPY: { score: -6.5, partial: true }, GBP: { score: 26.1 },
  AUD: { score: 15.7, partial: true }, CAD: { score: 20.5 }, CHF: { score: null } };
const rows = pairScores(scores);
assert.equal(rows.length, PAIRS.length);
const by = Object.fromEntries(rows.map(r => [r.pair, r]));
assert.equal(by.EURUSD.score, -18);
assert.equal(by.EURUSD.favoured, 'USD');
assert.equal(by.USDJPY.score, 23.1);
assert.equal(by.USDJPY.partial, true);
assert.equal(by.USDCHF.score, null);
assert.match(by.USDCHF.reason, /CHF score unavailable/);
assert.equal(by.GBPJPY.score, 32.6);
assert.equal(rankPairs(rows)[0].pair, 'GBPJPY');
assert.equal(rankPairs(rows).at(-1).score, null);
assert.deepEqual(rankCurrencies(scores).map(r => r.ccy), ['GBP', 'CAD', 'USD', 'AUD', 'EUR', 'JPY']);
assert.equal(daysUntil('2026-11-05', new Date(2026, 9, 31, 23, 0)), 5);

assert.equal(typeof boardPairScores, 'function');
assert.equal(typeof scaleGoldScore, 'function');
assert.equal(scaleGoldScore(-4.2), -42);
assert.equal(scaleGoldScore(null), null);
const board = boardPairScores(scores, { score: 12.4 });
assert.equal(board.length, PAIRS.length + 1);
const xau = board.find(r => r.pair === 'XAUUSD');
assert.equal(xau.base, 'XAU');
assert.equal(xau.quote, 'USD');
assert.equal(xau.score, -4.2);
assert.equal(xau.favoured, 'USD');
assert.equal(boardPairScores(scores, { score: 40 }).find(r => r.pair === 'XAUUSD').favoured, 'XAU');
assert.match(boardPairScores(scores, { score: null }).find(r => r.pair === 'XAUUSD').reason, /XAU score unavailable/);
assert.equal(boardPairScores({ ...scores, USD: { score: null } }, { score: 12.4 }).find(r => r.pair === 'XAUUSD').score, null);
assert.deepEqual(rankCurrencies(scores).map(r => r.ccy), ['GBP', 'CAD', 'USD', 'AUD', 'EUR', 'JPY']);
assert.ok(!PAIRS.includes('XAUUSD'));

const now = new Date(2026, 10, 3, 9, 0);
const banks = [{ bank: 'BoE', currency: 'GBP', nextMeeting: '2026-11-05' }, { bank: 'ECB', currency: 'EUR', nextMeeting: '2026-12-17' }, { bank: 'RBA', currency: 'AUD', nextMeeting: null }];
let r = evaluateAlerts({ now, banks, pairs: [{ pair: 'EURUSD', score: -18 }, { pair: 'USDCHF', score: null }] }, {}, DEFAULT_SETTINGS);
assert.deepEqual(r.alerts.map(a => a.id), ['cb:BoE:2026-11-05']);
assert.equal(r.alerts[0].title, 'BoE decision in 2 days');
assert.deepEqual(r.memory.pairSigns, { EURUSD: -1 });
r = evaluateAlerts({ now, banks: [], pairs: [{ pair: 'EURUSD', score: 3.2 }] }, r.memory, DEFAULT_SETTINGS);
assert.equal(r.alerts.length, 1);
assert.equal(r.alerts[0].type, 'pairFlip');
assert.match(r.alerts[0].body, /EUR favoured · score \+3\.2/);
const off = { ...DEFAULT_SETTINGS, enabled: { ...DEFAULT_SETTINGS.enabled, pairFlip: false, cbMeeting: false } };
r = evaluateAlerts({ now, banks, pairs: [{ pair: 'EURUSD', score: -1 }] }, r.memory, off);
assert.equal(r.alerts.length, 0);
assert.equal(r.memory.pairSigns.EURUSD, -1);
console.log('verify_fx: ok');
