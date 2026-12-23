// Position sizing, trade ideas and command-bar matching, with fixtures (no DOM, no network).
const assert = require('node:assert/strict');
const path = require('node:path');
const esbuild = require('esbuild');

function load(file: string) {
  const out = esbuild.buildSync({ entryPoints: [path.resolve(__dirname, '../../web', file)], bundle: true, format: 'cjs', platform: 'node', write: false }).outputFiles[0].text;
  const mod: any = { exports: {} };
  new Function('module', 'exports', 'require', out)(mod, mod.exports, require);
  return mod.exports;
}
const { positionSize, tradeIdeas, levels } = load('features/trading/sizing.ts');
const { matches, score } = load('shell/command-bar.ts');

// XAUUSD: $10k, 1% = $100 risk, $10 stop -> 10 oz -> 0.10 lot.
let r = positionSize({ symbol: 'XAUUSD', account: 10000, riskPct: 1, entry: 2000, stop: 1990 });
assert.equal(r.lots, 0.1); assert.equal(r.units, 10); assert.equal(r.perLotAtStopUsd, 1000);
// EURUSD: $100 risk / 0.0050 = 20,000 units = 0.20 lot.
r = positionSize({ symbol: 'EURUSD', account: 10000, riskPct: 1, entry: 1.1, stop: 1.095 });
assert.equal(r.lots, 0.2);
// USDJPY: risk in JPY = 100 * 150 = 15,000 JPY / 0.5 = 30,000 units = 0.30 lot.
r = positionSize({ symbol: 'USDJPY', account: 10000, riskPct: 1, entry: 150, stop: 149.5 });
assert.equal(r.lots, 0.3);
// Crosses need the quote-per-USD rate.
r = positionSize({ symbol: 'XAUUSD', account: 10000, riskPct: 1, entry: 3900, stop: 3860 });
assert.equal(r.lots, 0.02); assert.equal(r.units, 2); // units follow the rounded lots, not the raw 2.5 oz
assert.match(positionSize({ symbol: 'EURJPY', account: 10000, riskPct: 1, entry: 160, stop: 159 }).error, /JPY per USD/);
assert.equal(positionSize({ symbol: 'EURJPY', account: 10000, riskPct: 1, entry: 160, stop: 159, quotePerUsd: 150 }).lots, 0.15);
assert.match(positionSize({ symbol: 'XAUUSD', account: 0, riskPct: 1, entry: 1, stop: 1 }).error, /Enter account/);

assert.deepEqual(levels('long', 100, 2), { entry: 100, stop: 97, target: 106 });
assert.deepEqual(levels('short', 100, 2), { entry: 100, stop: 103, target: 94 });
assert.equal(levels('long', 100, null), null);

const cross = { gold: { value: 3900, meanMove: 40, date: '2026-10-30' }, fx: { EURUSD: { available: true, value: 1.12, meanMove: 0.003, date: '2026-10-23' } } };
const ideas = tradeIdeas({ bias: 'bearish', label: 'WEAK BEARISH', strength: 'weak' },
  [{ pair: 'EURUSD', score: -45, favoured: 'USD' }, { pair: 'USDCHF', score: 10, favoured: 'USD' }, { pair: 'GBPJPY', score: 32.6, favoured: 'GBP' }], cross);
assert.deepEqual(ideas.map(i => [i.symbol, i.direction]), [['XAUUSD', 'short'], ['EURUSD', 'short'], ['GBPJPY', 'long']]);
assert.equal(ideas[0].levels.stop, 3960);
assert.equal(ideas[1].conviction, 'medium');
assert.equal(ideas[2].levels, null);
assert.match(ideas[2].levelNote, /No free daily reference/);
assert.equal(tradeIdeas({ bias: 'choppy' }, [], cross).length, 0);
assert.equal(tradeIdeas({ bias: 'cash' }, [{ pair: 'XAUUSD', score: -42, favoured: 'USD' }], cross).length, 0);

const fs = require('node:fs');
const template = fs.readFileSync(path.resolve(__dirname, '../../web/template.html'), 'utf8');
const trading = template.slice(template.indexOf('id="view-trading"'), template.indexOf('id="view-fx"'));
assert.match(trading, /tr-ideas-content/);
assert.doesNotMatch(trading, /Position size|Trade journal|Honest backtest|data-tabs|Size it/);
const commands = fs.readFileSync(path.resolve(__dirname, '../../web/shell/command-bar.ts'), 'utf8');
assert.doesNotMatch(commands, /Position size calculator|Add journal trade/);
const tradingView = fs.readFileSync(path.resolve(__dirname, '../../web/features/trading/view.ts'), 'utf8');
assert.doesNotMatch(tradingView, /Size it|journalCall|backtestHtml|sizerResult/);

const cmds = [{ group: 'Go to', label: 'Trading idea' }, { group: 'Go to', label: 'Calendar' }, { group: 'Action', label: 'Refresh FX data' }];
assert.equal(matches('trad', cmds)[0].label, 'Trading idea');
assert.match(fs.readFileSync(path.resolve(__dirname, '../../web/template.html'), 'utf8'), /nav-label">Trading idea</);
assert.match(fs.readFileSync(path.resolve(__dirname, '../../web/shell/navigation.ts'), 'utf8'), /label: 'Trading idea'/);
assert.equal(matches('rfx', cmds)[0].label, 'Refresh FX data');
assert.equal(matches('zzz', cmds).length, 0);
assert.ok(score('', 'x') > 0);
console.log('verify_trading: ok');
