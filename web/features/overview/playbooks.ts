import { $ } from '../../core/dom';
import { escape } from '../../core/format';

const PLAYBOOKS = {
  reflation: [
    { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--bullish);"></i> Foreign Exchange (FX)', bias: 'BEARISH USD / LONG CARRY', bClass: 'bg-bullish', text: 'Pro-cyclical high-beta FX outperformance: Long AUD, CAD, and NZD against funding currencies (JPY, CHF). USD softens as global growth outside the US accelerates.' },
    { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bearish);"></i> Fixed Income & Yield Curve', bias: 'BEAR STEEPENER', bClass: 'bg-bearish', text: 'Underweight duration across 10Y/30Y Treasuries. Yields rise aggressively driven by rising real growth expectations and breakeven inflation.' },
    { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bullish);"></i> Equities & Sectors', bias: 'OVERWEIGHT VALUE & CYCLICALS', bClass: 'bg-bullish', text: 'Financials, Industrials, Materials, and Energy lead market alpha. Small-caps (Russell 2000) outperform megacap tech on accelerating economic demand.' },
    { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bullish);"></i> Commodities', bias: 'STRONGLY BULLISH', bClass: 'bg-bullish', text: 'Industrial metals (Copper, Iron Ore) and Crude Oil surge on global supply-demand tightness. Broad commodity index long is prime trade.' }
  ],
  stagflation: [
    { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--bullish);"></i> Foreign Exchange (FX)', bias: 'BULLISH USD / SHORT CARRY', bClass: 'bg-bullish', text: 'Long USD on yield preservation and international cash liquidity. Short low-yielding G10 currencies (JPY, EUR, CHF) squeezed by higher global commodity import bills.' },
    { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bearish);"></i> Fixed Income & Yield Curve', bias: 'BEAR FLATTENER / SHORT BONDS', bClass: 'bg-bearish', text: '2Y yields press higher as central banks maintain restrictive terminal rates. Term premium rises; hold short-duration T-Bills and floating rates.' },
    { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--neutral);"></i> Equities & Sectors', bias: 'DEFENSIVE / QUALITY POSTURE', bClass: 'bg-neutral', text: 'Underweight high-PE growth tech vulnerable to discount rate surges. Overweight Healthcare, Consumer Staples, and cash-rich dividend aristocrats.' },
    { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bullish);"></i> Commodities', bias: 'BULLISH ENERGY & GOLD', bClass: 'bg-bullish', text: 'Crude oil and natural gas benefit from structural supply constraints. Gold outperforms as a premier hedge against currency debasement and real stagflation.' }
  ],
  deflation: [
    { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--neutral);"></i> Foreign Exchange (FX)', bias: 'LONG SAFE HAVENS', bClass: 'bg-neutral', text: 'Buy defensive safe havens: Long JPY (unwinding of global carry trades), Long CHF, and USD cash. Avoid commodity currencies (AUD, CAD, NZD).' },
    { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--bullish);"></i> Fixed Income & Yield Curve', bias: 'BULL STEEPENER / BUY 10Y/30Y', bClass: 'bg-bullish', text: 'Maximum long duration exposure. Benchmark 10Y and 30Y Treasury yields plummet as the market prices rapid emergency policy rate cuts.' },
    { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bearish);"></i> Equities & Sectors', bias: 'UNDERWEIGHT EQUITIES', bClass: 'bg-bearish', text: 'Severe earnings contraction and multiple compression. Rotate capital strictly into defensive utilities or cash equivalents.' },
    { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--bearish);"></i> Commodities', bias: 'STRONGLY BEARISH COMMODITIES', bClass: 'bg-bearish', text: 'Sell Copper, WTI Crude, and Industrial Metals. Disinflationary demand collapse cripples physical commodity consumption.' }
  ],
  goldilocks: [
    { asset: '<i data-lucide="arrow-right-left" style="width: 14px; height: 14px; color: var(--accent-cyan);"></i> Foreign Exchange (FX)', bias: 'SOFT USD / RISK-ON FX', bClass: 'bg-cyan', text: 'Strong global risk sentiment favors high-yielding carry trades and growth currencies (AUD/USD, EUR/USD). Modest USD weakness.' },
    { asset: '<i data-lucide="trending-down" style="width: 14px; height: 14px; color: var(--accent-cyan);"></i> Fixed Income & Yield Curve', bias: 'BULL FLATTENER / STABLE YIELDS', bClass: 'bg-cyan', text: 'Yields stabilize as inflation normalizes. Attractive carry in investment-grade corporate credit and municipal bonds.' },
    { asset: '<i data-lucide="trending-up" style="width: 14px; height: 14px; color: var(--bullish);"></i> Equities & Sectors', bias: 'STRONGLY BULLISH TECH & GROWTH', bClass: 'bg-bullish', text: 'Prime sweet-spot for equities: Nasdaq 100, S&P 500, semiconductor leaders, and growth stocks expand multiples in an ideal non-inflationary boom.' },
    { asset: '<i data-lucide="database" style="width: 14px; height: 14px; color: var(--neutral);"></i> Commodities', bias: 'SELECTIVE / RANGE-BOUND', bClass: 'bg-neutral', text: 'Industrial metals post moderate gains; Gold and energy remain range-bound without urgent inflation or panic hedging demand.' }
  ]
};

const BIAS_ACRONYMS = new Set(['USD', 'FX', '10Y/30Y']);

function biasLabel(bias: any) {
  const words = String(bias).split(' ').map(word => BIAS_ACRONYMS.has(word) ? word : word.toLowerCase());
  if (words[0] && !BIAS_ACRONYMS.has(words[0])) words[0] = words[0].charAt(0).toUpperCase() + words[0].slice(1);
  return words.join(' ');
}

function playbookFor(regimeId: any) {
  return (PLAYBOOKS as Record<string, any>)[regimeId] || PLAYBOOKS.reflation;
}

function renderPlaybooks(regimeId: any) {
  const cards = playbookFor(regimeId);
  $('playbook-cards').innerHTML = cards.map((c: any) => `
    <div class="playbook-card">
      <div class="playbook-card-header">
        <div class="playbook-asset">${c.asset}</div>
        <span class="playbook-bias ${c.bClass}">${escape(c.bias)}</span>
      </div>
      <div class="playbook-text">${escape(c.text)}</div>
    </div>
  `).join('');

  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: $('playbook-cards') }); } catch(e) {}
  }
}

export { biasLabel, playbookFor, renderPlaybooks };
