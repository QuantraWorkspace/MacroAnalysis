// Morning brief scheduler: due at/after 07:00 local, once per day, marked before the build so failures do not repeat.
const assert = require('node:assert/strict');
const path = require('node:path');
const esbuild = require('esbuild');
const out = esbuild.buildSync({ entryPoints: [path.resolve(__dirname, '../../electron/ui/modules/core/schedule.ts')], bundle: true, format: 'cjs', platform: 'node', write: false }).outputFiles[0].text;
const mod = { exports: {} };
new Function('module', 'exports', 'require', out)(mod, mod.exports, require);
const { dueForBrief, briefTick } = mod.exports;
const at = (h, m, d = 2) => new Date(2026, 10, d, h, m);
assert.equal(dueForBrief(at(6, 59), null).due, false);
assert.equal(dueForBrief(at(7, 0), null).due, true);
assert.equal(dueForBrief(at(7, 0), null).today, '2026-11-02');
assert.equal(dueForBrief(at(23, 0), '2026-11-02').due, false);      // already ran today
assert.equal(dueForBrief(at(7, 1, 3), '2026-11-02').due, true);     // next day
const store = new Map(); const storage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
let runs = 0;
(async () => {
  assert.equal(await briefTick({ now: at(6, 30), storage, run: async () => ++runs }), null);
  assert.equal(await briefTick({ now: at(7, 5), storage, run: async () => ++runs }), 1);
  assert.equal(await briefTick({ now: at(9, 0), storage, run: async () => ++runs }), null);
  await assert.rejects(briefTick({ now: at(7, 0, 3), storage, run: async () => { throw new Error('feed down'); } }));
  assert.equal(await briefTick({ now: at(8, 0, 3), storage, run: async () => ++runs }), null);   // failure still counts the day
  assert.equal(runs, 1);
  console.log('PASS: morning brief scheduler (07:00, once per day, failure not retried the same day).');
})().catch(e => { console.error(e); process.exit(1); });
