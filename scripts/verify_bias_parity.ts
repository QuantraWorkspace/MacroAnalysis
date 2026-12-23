// Gold-bias parity: the renderer (gold/bias.ts) and Python (gold_bias.py) score the same
// fixtures identically from the shared data/gold_bias_model.json. No network.
const assert = require('node:assert/strict');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const esbuild = require('esbuild');

const root = path.resolve(__dirname, '../..');
const out = esbuild.buildSync({ entryPoints: [path.join(root, 'web/features/gold/bias.ts')], bundle: true, format: 'cjs', platform: 'node', write: false }).outputFiles[0].text;
const mod: any = { exports: {} };
new Function('module', 'exports', 'require', out)(mod, mod.exports, require);
const { scoreGoldDrivers, goldSupportScore } = mod.exports;

const fixtures = [
  { readings: { tips: 1.9, fedfunds: 4.33, treasury: 4.3, usd: 126, m2: 3.9, cpi: 2.9, core_cpi: 3.1 }, changes: { tips: -0.15, fedfunds: -0.25, treasury: -0.2, usd: -1.2, m2: 0.2 } },
  { readings: { tips: 1.2, fedfunds: 5.3, treasury: 4.8, usd: 118, m2: 1.0 }, changes: { tips: 0.3, fedfunds: 0, treasury: -0.1, usd: 2.5 } },
  { readings: { tips: null, usd: null, fedfunds: 2.0, treasury: 3.0, m2: 6, cpi: 3.5, core_cpi: 3.2 }, changes: { cpi: 0.4 } },
  { readings: { tips: 0.4 }, changes: {} },
  { readings: {}, changes: {} },
];
const py = JSON.parse(execFileSync('python3', ['-c', [
  'import json,sys', 'from gold_bias import score_drivers',
  'fx=json.load(sys.stdin)', 'print(json.dumps([score_drivers(f["readings"], f["changes"]) for f in fx]))'].join('\n')],
  { cwd: path.join(root, 'scripts'), input: JSON.stringify(fixtures) }).toString());

fixtures.forEach((f, i) => {
  const ts = scoreGoldDrivers(f.readings, f.changes);
  const p = py[i];
  assert.deepEqual(ts.items.map(x => [x.id, x.weight]), p.items.map(x => [x.id, x.weight]), `fixture ${i} drivers/weights`);
  ts.items.forEach((x, k) => assert.ok(Math.abs(x.score - p.items[k].score) < 0.001, `fixture ${i} ${x.id} score`));
  // Python rounds item scores to 3 dp before netting; allow one rounding step on the 1-dp net.
  if (p.net === null) assert.equal(ts.net, null);
  else assert.ok(Math.abs(ts.net - p.net) <= 0.1 + 1e-9, `fixture ${i} net ${ts.net} vs ${p.net}`);
});
assert.equal(typeof goldSupportScore, 'function');
const support = goldSupportScore(fixtures[0].readings, fixtures[0].changes);
assert.ok(support.items.every(item => item.id !== 'usd'));
assert.ok(support.items.some(item => item.id === 'tips'));
assert.equal(support.score, Math.round(support.net * 100) / 10);
assert.equal(support.partial, false);
assert.equal(goldSupportScore({}, {}).score, null);
assert.equal(goldSupportScore({ fedfunds: 4.3 }, {}).partial, true);
console.log('verify_bias_parity: ok');
