"""runFeed (electron/ui/data/feed.ts): a plain read reuses a result younger than FEED_FRESH_MS instead of starting the
Python script again, shows an older saved copy at once while it refreshes, and shares identical requests in flight.
Flagged calls (--refresh, --ai, --write, ...) and force always run. Bundled with the project's esbuild, run in Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ESBUILD = ROOT / 'node_modules' / 'esbuild'

HARNESS = r"""
const esbuild = require(process.env.ESBUILD);
const src = esbuild.buildSync({ entryPoints: [process.env.FEED], bundle: true, format: 'cjs', platform: 'node', write: false,
  tsconfig: process.env.TSCONFIG, logLevel: 'silent' }).outputFiles[0].text;
const store = new Map();
globalThis.localStorage = { getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) };
const calls = [];
let reply = (name, args) => ({ value: `${name}:${args.join(',')}:${calls.length}` });
globalThis.window = { electronAPI: { runFeed: async (name, args, input) => { calls.push([name, args]); await new Promise(r => setTimeout(r, 5)); return reply(name, args); } } };
const mod = { exports: {} };
new Function('module', 'exports', 'require', src)(mod, mod.exports, require);
const { runFeed } = mod.exports;
const KEY = 'macroTerminal.lastGood.';
const seed = (key, ageMs, data) => store.set(KEY + key, JSON.stringify({ savedAt: new Date(Date.now() - ageMs).toISOString(), data }));
const out = {};
(async () => {
  seed('fresh', 60e3, { value: 'cached' });
  out.freshRead = (await runFeed('fresh', [], undefined, { cacheKey: 'fresh' })).data.value;
  out.freshCalls = calls.length;

  out.forced = (await runFeed('fresh', [], undefined, { cacheKey: 'fresh', force: true })).data.value;
  seed('fresh', 60e3, { value: 'cached' });
  out.flagged = (await runFeed('fresh', ['--ai'], undefined, { cacheKey: 'fresh' })).data.value;

  calls.length = 0;
  seed('stale', 60 * 60e3, { value: 'old' });
  const painted = [];
  const r = await runFeed('stale', [], undefined, { cacheKey: 'stale', onCached: c => painted.push([c.data.value, c.note]) });
  out.stalePainted = painted;
  out.staleFinal = r.data.value;
  out.staleSaved = JSON.parse(store.get(KEY + 'stale')).data.value;

  calls.length = 0;
  const [a, b] = await Promise.all([runFeed('dup', [], undefined, { cacheKey: 'dup' }), runFeed('dup', [], undefined, { cacheKey: 'dup' })]);
  out.dedupCalls = calls.length;
  out.dedupSame = a.data.value === b.data.value;

  calls.length = 0;
  await Promise.all([runFeed('nokey', ['add'], { x: 1 }), runFeed('nokey', ['add'], { x: 1 })]);
  out.uncachedCalls = calls.length;            // calls without a cacheKey (writes) are never merged or reused

  reply = () => { throw new Error('down'); };
  seed('fail', 60 * 60e3, { value: 'last-good' });
  const f = await runFeed('fail', [], undefined, { cacheKey: 'fail' });
  out.failData = f.data.value;
  out.failNote = f.note;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
"""


def run_harness(tmp_path):
    node = shutil.which('node')
    if not node or not ESBUILD.exists():
        pytest.skip('Node.js or node_modules/esbuild unavailable')
    script = tmp_path / 'harness.cjs'
    script.write_text(HARNESS)
    env = dict(ESBUILD=str(ESBUILD), FEED=str(ROOT / 'electron' / 'ui' / 'data' / 'feed.ts'), TSCONFIG=str(ROOT / 'tsconfig.renderer.json'))
    done = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60, env={**env, 'PATH': str(Path(node).parent)})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_run_feed_reuse_paint_and_dedupe(tmp_path):
    out = run_harness(tmp_path)
    assert out['freshRead'] == 'cached' and out['freshCalls'] == 0          # fresh plain read: no Python process
    assert out['forced'].startswith('fresh:')                              # force runs the script
    assert out['flagged'].startswith('fresh:--ai')                         # a flag is an action, never served from cache
    assert [p[0] for p in out['stalePainted']] == ['old']                  # older copy painted first...
    assert 'Updating' in out['stalePainted'][0][1]
    assert out['staleFinal'].startswith('stale:') and out['staleSaved'] == out['staleFinal']   # ...then the fresh result
    assert out['dedupCalls'] == 1 and out['dedupSame']                     # identical reads in flight share one process
    assert out['uncachedCalls'] == 2
    assert out['failData'] == 'last-good' and 'Offline' in out['failNote']
