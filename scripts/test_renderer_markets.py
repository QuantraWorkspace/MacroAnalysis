"""renderMarkets (electron/ui/features/markets/view.ts) loads its panels side by side: each panel is drawn as soon as
its own feed answers, the analytics panels do not wait for the brief, and only the brief waits for FX (its context
reads the FX scores). One failing panel does not stop the others or leave the status line stuck.
Bundled with the project's esbuild (data/feed, fx/view and analytics stubbed), run in Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ESBUILD = ROOT / 'node_modules' / 'esbuild'

HARNESS = r"""
const esbuild = require(process.env.ESBUILD);
const stubs = {
  '../../data/feed': `export const runFeed = (name, args, input, opts) => globalThis.__feed(name, args, input, opts);`,
  '../fx/view': `export const loadFx = () => globalThis.__gate('fx'); export const allScores = () => null;`,
  './analytics': `export const renderAnalytics = () => globalThis.__gate('analytics').then(() => globalThis.__drawn.push('analytics'));`,
  '../gold/live': `export const liveGoldBias = () => ({ bias: 'unavailable' });`,
  '../macro/calculations': `export const computeMacroCalculations = () => ({ indicators: [] });`,
};
const build = esbuild.build({ entryPoints: [process.env.VIEW], bundle: true, format: 'cjs', platform: 'node', write: false,
  tsconfig: process.env.TSCONFIG, logLevel: 'silent',
  plugins: [{ name: 'stubs', setup(b) {
    b.onResolve({ filter: /.*/ }, a => (stubs[a.path] ? { path: a.path, namespace: 'stub' } : undefined));
    b.onLoad({ filter: /.*/, namespace: 'stub' }, a => ({ contents: stubs[a.path], loader: 'js' }));
  } }] });

const html = {};
globalThis.__drawn = [];
globalThis.document = { getElementById: id => ({ set innerHTML(v) { html[id] = v; if (id !== 'mk-status') globalThis.__drawn.push(id); }, get innerHTML() { return html[id]; } }) };
const gates = {};
const gate = name => (gates[name] ??= (() => { let open; const p = new Promise(r => { open = r; }); return { p, open }; })());
globalThis.__gate = name => gate(name).p;
const open = name => gate(name).open();
const replies = {
  'cross-asset': { assets: [] }, surprises: null,
  news: {
    feeds: [{ id: 'fed', name: 'Federal Reserve', ok: true }],
    items: [{
      title: 'Fed signals steady rates as gold rallies',
      summary: 'Policymakers noted resilient growth.',
      source: 'Federal Reserve',
      impact: 'high',
      assets: ['XAU', 'USD'],
      aiImpact: 'Gold supported on softer yields',
      aiImpactTags: { goldBias: 'Bullish', usdBias: 'Bearish', horizon: 'intraday', confidence: 'high', affectedAssets: ['XAU', 'USD'] },
    }],
  },
  brief: { date: '2026-12-05', lines: ['x'], mode: 'rules', check: null },
};
globalThis.__feed = async (name) => {
  await gate(name).p;
  if (name === 'surprises') throw new Error('surprises exploded');
  return { data: replies[name], note: '' };
};
const tick = () => new Promise(r => setTimeout(r, 0));
const mod = { exports: {} };
const out = {};
(async () => {
  const src = (await build).outputFiles[0].text;
  new Function('module', 'exports', 'require', src)(mod, mod.exports, require);
  const done = mod.exports.renderMarkets(false);
  open('news'); await tick(); await tick();
  out.afterNews = [...__drawn];                    // news drawn while cross, FX, brief and analytics are still pending
  open('analytics'); await tick(); await tick();
  out.afterAnalytics = [...__drawn];               // analytics finished before the brief even started
  open('brief'); await tick(); await tick();
  out.briefBeforeFx = __drawn.includes('mk-brief-content');
  open('fx'); await tick(); await tick();
  out.briefAfterFx = __drawn.includes('mk-brief-content');
  open('cross-asset'); open('surprises');
  await done;
  out.final = [...__drawn];
  out.status = html['mk-status'];
  out.newsHtml = html['mk-news-content'] || '';
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
"""


def run_harness(tmp_path):
    node = shutil.which('node')
    if not node or not ESBUILD.exists():
        pytest.skip('Node.js or node_modules/esbuild unavailable')
    script = tmp_path / 'harness.cjs'
    script.write_text(HARNESS)
    env = dict(ESBUILD=str(ESBUILD), VIEW=str(ROOT / 'electron' / 'ui' / 'features' / 'markets' / 'view.ts'),
               TSCONFIG=str(ROOT / 'tsconfig.renderer.json'), PATH=str(Path(node).parent))
    done = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_markets_panels_load_side_by_side(tmp_path):
    out = run_harness(tmp_path)
    assert out['afterNews'] == ['mk-news-content']
    assert out['afterAnalytics'] == ['mk-news-content', 'analytics']
    assert not out['briefBeforeFx'] and out['briefAfterFx']                 # brief context needs the FX scores
    assert {'mk-cross-content', 'mk-surprise-content'} <= set(out['final'])   # a failed feed still gets its panel drawn
    assert out['status'] == ''                                              # status cleared even though one panel failed
    assert 'news-tag-pill' in out['newsHtml']
    assert 'data-tone="bullish"' in out['newsHtml']
    assert 'data-tone="bearish"' in out['newsHtml']
    assert 'data-news-filter="xau"' in out['newsHtml']
    assert 'news-feeds-details' in out['newsHtml']
