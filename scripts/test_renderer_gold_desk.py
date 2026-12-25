"""goldDeskHtml (web/features/gold/desk.ts) turns the live gold call and the existing market feeds
into the XAU/USD desk page. Bundled with the project's esbuild and run in Node. Gaps stay unavailable."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ESBUILD = ROOT / 'node_modules' / 'esbuild'
DESK = ROOT / 'web' / 'features' / 'gold' / 'desk.ts'

HARNESS = r"""
const esbuild = require(process.env.ESBUILD);
const src = esbuild.buildSync({
  entryPoints: [process.env.DESK], bundle: true, format: 'cjs', platform: 'node', write: false,
  tsconfig: process.env.TSCONFIG, logLevel: 'silent',
}).outputFiles[0].text;
const mod = { exports: {} };
new Function('module', 'exports', 'require', src)(mod, mod.exports, require);
const { goldDeskHtml, pickGoldQuote } = mod.exports;

const live = {
  model: 'v2', rule: 'TREND_or_RYUSD_LF', ruleLabel: 'Trend or falling real yield & dollar',
  pos: 0, month: '2026-12', label: 'CASH', pill: 'bg-neutral',
  desc: 'Stay in cash this month: no long signal (v2 never shorts).',
  reason: 'Gold below its 10-month average.',
};
const rule = {
  pos: 0, month: '2026-12', asOf: '2026-11', close: 3665.8, sma: 4349.65,
  realChg: 0.19, usdChg: 1.88, trendUp: false, realAndDollarFell: false,
  reason: 'Gold below its 10-month average.',
};
const cross = {
  gold: { available: true, date: '2026-12-18', value: 3685.9, changes: { '1d': -1.304, '1w': -1.544, '1m': -1.497 } },
  assets: [
    { id: 'real10', name: 'US 10y real yield (TIPS)', available: true, date: '2026-12-07', value: 2.89, changes: { '1w': 0.11, '1m': 0.26 }, changeKind: 'abs', goldCorr: 0.036 },
    { id: 'dollar', name: 'Broad USD index (DXY substitute)', available: true, date: '2026-12-04', value: 124.59, changes: { '1w': 0.485, '1m': 2.628 }, changeKind: 'pct', goldCorr: -0.277 },
    { id: 'gvz', name: 'Gold volatility (GVZ)', available: true, date: '2026-12-08', value: 29.64, changes: { '1w': 1.16, '1m': 14.132 }, changeKind: 'pct', goldCorr: -0.75 },
    { id: 'vix', name: 'VIX', available: true, date: '2026-12-08', value: 21.83, changes: { '1w': 14.413, '1m': -14.86 }, changeKind: 'pct', goldCorr: -0.318 },
    { id: 'spx', name: 'S&P 500', available: true, date: '2026-12-08', value: 7257, changes: { '1w': -1.9, '1m': -1.6 }, changeKind: 'pct', goldCorr: 0.52 },
  ],
  ratios: [{ id: 'copper_gold', name: 'Copper / gold ratio (x1000)', available: true, date: '2026-12-18', value: 1.475, changes: { '1w': 2.463, '1m': -2.481 }, percentile: 60, percentileDays: 730, note: 'rising = growth/reflation over safety.' }],
};
const drivers = {
  fairValue: { available: true, date: '2026-12-07', gold: 3784.8, realYield: 2.89, fair: 3819.86, gap: -35.06, gapPct: -0.92, z: -0.05, slope: -119.1, r2: 0.003, n: 490 },
  decomposition: {
    available: true, date: '2026-12-04', goldMove: 0.329,
    drivers: [
      { id: 'real10', name: '10y real yield', series: 'DFII10', beta: 0.361, change: -0.05, contribution: -0.018, unit: 'pp' },
      { id: 'dollar', name: 'Broad USD', series: 'DTWEXBGS', beta: -3.175, change: -0.021, contribution: 0.067, unit: '%' },
      { id: 'vix', name: 'VIX', series: 'VIXCLS', beta: -0.148, change: 3.21, contribution: -0.476, unit: 'pp' },
    ],
    unexplained: 0.738, r2: 0.274, n: 250,
    flows: { available: false, reason: 'ETF flows are not in the model.' },
    note: 'Rolling OLS of daily gold % change on driver changes.',
  },
};
const cot = {
  asOf: '2026-12-16', lookbackYears: 3, high: 90, low: 10,
  markets: [
    { asset: 'XAU', available: true, market: 'Gold', date: '2026-12-16', net: 210000, netPctOi: 28.4, change1w: -4200, percentile: 72, flag: null },
    { asset: 'EUR', available: true, market: 'Euro FX', date: '2026-12-16', net: -12000, netPctOi: -4.1, change1w: 800, percentile: 41, flag: null },
  ],
};
const liquidity = {
  available: true, date: '2026-12-02', value: 5774.2, change4w: -16.5, change13w: 5.5, corrGold: 0.08,
  regime: 'Gold headwinds dominate',
  legs: [
    { id: 'liquidity', label: 'Liquidity', state: 'expanding', input: '+26 $bn over 13w' },
    { id: 'real', label: 'Real rates', state: 'rising', input: '+0.09 pp 1m (DFII10)' },
    { id: 'dollar', label: 'Dollar', state: 'stronger', input: '+2.23% 1m (DTWEXBGS)' },
    { id: 'risk', label: 'Risk appetite', state: 'risk-on', input: 'VIX 17.4, S&P +2.0% 1m' },
  ],
};
const tailwind = {
  ...liquidity, date: '2026-11-18', regime: 'Gold tailwinds dominate',
  legs: [
    { id: 'liquidity', label: 'Liquidity', state: 'expanding', input: '+40 $bn over 13w' },
    { id: 'real', label: 'Real rates', state: 'falling', input: '-0.12 pp 1m (DFII10)' },
    { id: 'dollar', label: 'Dollar', state: 'weaker', input: '-1.10% 1m (DTWEXBGS)' },
    { id: 'risk', label: 'Risk appetite', state: 'risk-off', input: 'VIX 24.0, S&P -3.0% 1m' },
  ],
};
const mixed = {
  ...liquidity, regime: 'Mixed',
  legs: [
    { id: 'liquidity', label: 'Liquidity', state: 'expanding', input: '+10 $bn over 13w' },
    { id: 'real', label: 'Real rates', state: 'rising', input: '+0.04 pp 1m (DFII10)' },
    { id: 'dollar', label: 'Dollar', state: null, input: 'unavailable' },
  ],
};
const noLegs = { available: true, date: '2026-12-02', value: 5774.2, change4w: -16.5, change13w: 5.5, corrGold: 0.08, regime: 'Gold headwinds dominate' };
const cme = {
  available: true, stale: false, quotesAvailable: true, settlementsAvailable: true,
  quoteDelay: '10 minutes', quoteTradeDate: '24 Dec 2026', settlementTradeDate: '12/22/2026',
  liquid: { code: 'GCG7', month: 'FEB 2027', last: 3669.6, settle: 3607.3, volume: 106151, openInterest: 266867, lastTradeDate: '2027-02-24' },
  nearest: { code: 'GCZ6', month: 'DEC 2026' },
  roll: true,
  curve: [
    { code: 'GCZ6', month: 'DEC 2026', last: 3655.9, settle: 3589.1, volume: 31, openInterest: 91, lastTradeDate: '2026-12-29' },
    { code: 'GCG7', month: 'FEB 2027', last: 3669.6, settle: 3607.3, volume: 106151, openInterest: 266867, lastTradeDate: '2027-02-24' },
  ],
  note: 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.',
};

const full = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity, cme,
  pending: {}, notes: {},
});
const liveChart = goldDeskHtml({
  live, rule, chart: { close: 3712.4, timeframe: '1h', stale: false }, cross, drivers, cot, liquidity, cme,
  pending: {}, notes: {},
});
const missing = goldDeskHtml({
  live, rule: null, chart: null, cross: null, drivers: null, cot: null, liquidity: null,
  pending: { cross: false, drivers: false, cot: false, liquidity: false }, notes: { cross: 'feed down' },
});
const bullish = goldDeskHtml({ live, rule, chart: null, cross, drivers, cot, liquidity: tailwind, cme, pending: {}, notes: {} });
const mixedHtml = goldDeskHtml({ live, rule, chart: null, cross, drivers, cot, liquidity: mixed, cme, pending: {}, notes: {} });
const legsMissing = goldDeskHtml({ live, rule, chart: null, cross, drivers, cot, liquidity: noLegs, cme, pending: {}, notes: {} });
const quoteBackup = pickGoldQuote(null, cross);
const quoteLive = pickGoldQuote({ close: 3712.4, timeframe: '1h', stale: false }, cross);
const staleSpot = {
  ...cross,
  goldFutures: { available: true, date: '2026-12-24', value: 3668.6, changes: { '1d': 1.382, '1w': -1.767, '1m': 2.996 }, source: 'GC=F' },
};
const sameDay = {
  ...cross,
  gold: { ...cross.gold, date: '2026-12-24', value: 3670.1 },
  goldFutures: { available: true, date: '2026-12-24', value: 3668.6, changes: { '1d': 1.382, '1w': -1.767, '1m': 2.996 }, source: 'GC=F' },
};
const futuresHtml = goldDeskHtml({
  live, rule, chart: { close: 3600, timeframe: '1h', stale: true }, cross: staleSpot, drivers, cot, liquidity, cme,
  pending: {}, notes: {},
});
const cmeHtml = goldDeskHtml({ live, rule, chart: null, cross, drivers, cot, liquidity, cme, pending: {}, notes: {} });
const cmeMissing = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity, cme: null,
  pending: { cme: false }, notes: { cme: 'feed down' },
});
const cmeQuotesOnly = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: { ...cme, settlementsAvailable: false, liquid: { ...cme.liquid, settle: null, openInterest: null }, curve: cme.curve.map(r => ({ ...r, settle: null, openInterest: null })) },
  pending: {}, notes: {},
});
const cmeNoRoll = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: { ...cme, roll: false, nearest: { code: 'GCG7', month: 'FEB 2027' } },
  pending: {}, notes: {},
});
const cmeStale = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: { ...cme, stale: true },
  pending: {}, notes: {},
});
const cmeBlankLast = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: { ...cme, liquid: { ...cme.liquid, last: '' }, curve: cme.curve.map(r => ({ ...r, last: '' })) },
  pending: {}, notes: {},
});
const cmeSettlementsOnly = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: {
    available: true, stale: false, quotesAvailable: false, settlementsAvailable: true,
    settlementTradeDate: '12/22/2026',
    liquid: { code: null, month: 'FEB 27', last: null, settle: 3607.3, volume: 106151, openInterest: 266867 },
    nearest: null, roll: null,
    curve: [
      { month: 'DEC 26', monthKey: '2026-12', last: null, settle: 3589.1, volume: 31, openInterest: 91 },
      { month: 'FEB 27', monthKey: '2027-02', last: null, settle: 3607.3, volume: 106151, openInterest: 266867 },
    ],
    note: 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.',
  },
  pending: {}, notes: {},
});
const cmeStaleQuotesMissing = goldDeskHtml({
  live, rule, chart: null, cross, drivers, cot, liquidity,
  cme: {
    available: true, stale: true, quotesAvailable: false, settlementsAvailable: true,
    settlementTradeDate: '12/22/2026',
    liquid: { code: null, month: 'FEB 27', last: null, settle: 3607.3, volume: 106151, openInterest: 266867 },
    nearest: { code: null, month: 'DEC 26' }, roll: true,
    curve: [
      { month: 'DEC 26', monthKey: '2026-12', last: null, settle: 3589.1, volume: 31, openInterest: 91 },
      { month: 'FEB 27', monthKey: '2027-02', last: null, settle: 3607.3, volume: 106151, openInterest: 266867 },
    ],
    note: 'COMEX gold futures. Delayed quotes or daily settlements. Contract rolls are not spot XAU/USD moves.',
  },
  pending: {}, notes: {},
});
const quoteFutures = pickGoldQuote(null, staleSpot);
const quoteSameDay = pickGoldQuote(null, sameDay);
const quoteStaleChart = pickGoldQuote({ close: 3600, timeframe: '1h', stale: true }, staleSpot);
const quoteLiveBeatsFutures = pickGoldQuote({ close: 3712.4, timeframe: '1h', stale: false }, staleSpot);

const out = {
  fullHasPrice: full.includes('3,685.90'),
  fullHasMoves: full.includes('-1.30%') && full.includes('-1.54%') && full.includes('-1.50%'),
  fullHasCall: full.includes('CASH') && full.includes('Trend or falling real yield'),
  fullHasRule: full.includes('10-month') && full.includes('3,665.80') && full.includes('4,349.65') && full.includes('+0.19') && full.includes('+1.88'),
  fullRuleNotTriggered: full.includes('Not triggered'),
  fullHasFair: full.includes('3,819.86') && full.includes('-35.06') && full.includes('Fit is weak'),
  fullHasRatio: full.includes('Copper / gold') && full.includes('1.475') && full.includes('60'),
  fullHasAssets: full.includes('real yield') && full.includes('Broad USD') && full.includes('GVZ') && full.includes('VIX'),
  fullOmitsSpx: !full.includes('S&amp;P 500') && !full.includes('S&P 500'),
  fullHasCot: full.includes('210,000') && full.includes('72'),
  fullOmitsEurCot: !full.includes('Euro FX') && !full.includes('-12,000'),
  fullHasLiq: full.includes('5,774') && full.includes('0.08') && full.includes('Gold headwinds dominate'),
  fullHasDecomp: full.includes('0.33%') && full.includes('Unexplained'),
  fullOmitsV1Drivers: !full.includes('US drivers') && !full.includes('Consumer prices'),
  fullHasMacroDirection: full.includes('Macro direction') && full.includes('Bearish'),
  fullKeepsCashWithDirection: full.includes('CASH') && full.includes('Bearish'),
  fullHasMacroLegs: full.includes('Liquidity') && full.includes('expanding') && full.includes('Real rates') && full.includes('rising') && full.includes('Dollar') && full.includes('stronger') && full.includes('+0.09 pp') && full.includes('+2.23%'),
  fullMacroIgnoresRisk: full.includes('Bearish') && !full.includes('Bullish'),
  fullMacroAsOf: full.includes('2026-12-02'),
  bullishDirection: bullish.includes('Macro direction') && bullish.includes('Bullish') && bullish.includes('falling') && bullish.includes('weaker') && bullish.includes('CASH'),
  mixedDirection: mixedHtml.includes('Macro direction') && mixedHtml.includes('Mixed') && !mixedHtml.includes('Bearish') && !mixedHtml.includes('Bullish'),
  missingDirection: missing.includes('Macro direction unavailable'),
  missingDirectionInvented: missing.includes('Bearish') || missing.includes('Bullish'),
  legsMissingDirection: legsMissing.includes('Macro direction unavailable') && !legsMissing.includes('Bearish'),
  livePrefersChart: liveChart.includes('3,712.40') && !liveChart.includes('3,685.90'),
  liveStillHasMoves: liveChart.includes('-1.30%'),
  missingPrice: missing.includes('Waiting for gold feed') || missing.includes('unavailable'),
  missingFair: missing.includes('Fair value unavailable'),
  missingInvented: missing.includes('3,819.86') || missing.includes('5,774'),
  quoteBackup: quoteBackup && quoteBackup.value === 3685.9 && quoteBackup.source === 'daily',
  quoteLive: quoteLive && quoteLive.value === 3712.4 && quoteLive.source === 'live',
  quoteFuturesWhenSpotStale: quoteFutures && quoteFutures.value === 3668.6 && quoteFutures.source === 'futures' && String(quoteFutures.label || '').includes('COMEX'),
  quoteSameDayPrefersSpot: quoteSameDay && quoteSameDay.value === 3670.1 && quoteSameDay.source === 'daily',
  quoteStaleChartUsesFutures: quoteStaleChart && quoteStaleChart.value === 3668.6 && quoteStaleChart.source === 'futures',
  quoteLiveBeatsFutures: quoteLiveBeatsFutures && quoteLiveBeatsFutures.value === 3712.4 && quoteLiveBeatsFutures.source === 'live',
  futuresHtmlPrice: futuresHtml.includes('3,668.60') && futuresHtml.includes('COMEX') && !futuresHtml.includes('3,685.90') && !futuresHtml.includes('3,600.00'),
  futuresHtmlMoves: futuresHtml.includes('+1.38%') && futuresHtml.includes('-1.77%') && futuresHtml.includes('+3.00%') && !futuresHtml.includes('-1.30%'),
  fullHasCme: full.includes('COMEX gold futures') && full.includes('GCG7') && full.includes('3,669.60') && full.includes('266,867') && full.includes('Roll · nearest GCZ6'),
  fullCmeKeepsHero: full.includes('3,685.90'),
  fullCmeCurve: full.includes('DEC 2026') && full.includes('FEB 2027') && full.includes('2027-02-24'),
  cmeMissingUnavailable: cmeMissing.includes('COMEX gold futures unavailable') && !cmeMissing.includes('GCG7'),
  cmeQuotesOnlyNoOi: cmeQuotesOnly.includes('3,669.60') && cmeQuotesOnly.includes('Settlement</span><strong>unavailable') && cmeQuotesOnly.includes('Open interest</span><strong>unavailable'),
  cmeNoRoll: cmeNoRoll.includes('No roll') && !cmeNoRoll.includes('Roll · nearest'),
  cmeStaleSnapshot: cmeStale.includes('stale snapshot') && !full.includes('stale snapshot'),
  cmeBlankLastUnavailable: cmeBlankLast.includes('Delayed last</span><strong>unavailable') && !cmeBlankLast.includes('Delayed last</span><strong>0.00'),
  cmeBlankLastInvented: cmeBlankLast.includes('Delayed last</span><strong>0.00') || cmeBlankLast.includes('>0.00<'),
  missingCmeInvented: missing.includes('GCG7') || missing.includes('266,867'),
  cmeSettlementsOnlyLastUnavailable: cmeSettlementsOnly.includes('Delayed last</span><strong>unavailable'),
  cmeSettlementsOnlyShowsSettle: cmeSettlementsOnly.includes('3,607.30') && cmeSettlementsOnly.includes('266,867'),
  cmeSettlementsOnlyRollUnavailable: cmeSettlementsOnly.includes('Roll</span><strong>unavailable'),
  cmeSettlementsOnlyNoFalseRoll: !cmeSettlementsOnly.includes('Roll · nearest DEC') && !cmeSettlementsOnly.includes('Front month is liquid'),
  cmeSettlementsOnlyKeepsHero: cmeSettlementsOnly.includes('3,685.90'),
  cmeStaleQuotesMissingRollUnavailable: cmeStaleQuotesMissing.includes('Roll</span><strong>unavailable'),
  cmeStaleQuotesMissingNoFalseRoll: !cmeStaleQuotesMissing.includes('Roll · nearest DEC') && !cmeStaleQuotesMissing.includes('Front month is liquid'),
};
console.log(JSON.stringify(out));
"""


def run_harness(tmp_path):
    node = shutil.which('node')
    if not node or not ESBUILD.exists():
        pytest.skip('Node.js or node_modules/esbuild unavailable')
    if not DESK.exists():
        pytest.fail(f'missing {DESK}')
    script = tmp_path / 'harness.cjs'
    script.write_text(HARNESS)
    env = dict(ESBUILD=str(ESBUILD), DESK=str(DESK), TSCONFIG=str(ROOT / 'tsconfig.renderer.json'),
               PATH=str(Path(node).parent))
    done = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode == 0, done.stderr or done.stdout
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_gold_desk_page_uses_live_feeds_and_hides_gaps(tmp_path):
    out = run_harness(tmp_path)
    for key, value in out.items():
        if key in ('missingInvented', 'missingDirectionInvented', 'missingCmeInvented', 'cmeBlankLastInvented'):
            assert value is False, out
        else:
            assert value is True, f'{key} failed: {out}'
