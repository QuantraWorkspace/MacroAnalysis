import {
  SeriesData,
  MacroPayload,
  EndogenousResult,
  EndogenousIndicatorItem,
  MacroRegimeResult,
  ExogenousPairItem,
  KellyCalculationResult
} from '@/types/macro';

export function clamp(v: number, min = -10, max = 10): number {
  return Math.max(min, Math.min(max, v));
}

export function monthShift(d: string, n: number): string {
  const t = new Date(d + 'T00:00:00Z');
  t.setUTCDate(1);
  t.setUTCMonth(t.getUTCMonth() + n);
  return t.toISOString().slice(0, 10);
}

export interface LatestPairResult {
  curr: number | null;
  prev: number | null;
  date: string | null;
  s: SeriesData | null;
}

export function getLatestIndicatorPair(seriesList: SeriesData[], sid: string, cutoffStr: string): LatestPairResult {
  const s = seriesList.find(x => x.id === sid);
  if (!s || !s.points || !s.points.length) {
    return { curr: null, prev: null, date: null, s: null };
  }
  const pts = s.points.filter(p => p[0].slice(0, 7) <= cutoffStr);
  if (!pts.length) {
    return { curr: null, prev: null, date: null, s };
  }
  const curr = pts[pts.length - 1][1];
  const prev = pts.length > 1 ? pts[pts.length - 2][1] : curr;
  const date = pts[pts.length - 1][0];
  return { curr, prev, date, s };
}

export function computeEndogenousScore(seriesList: SeriesData[], cutoffStr: string): EndogenousResult {
  const indicators: EndogenousIndicatorItem[] = [];

  // 1. Growth Group
  const ism = getLatestIndicatorPair(seriesList, 'ism', cutoffStr);
  if (ism.curr !== null) {
    const mom = ism.curr - (ism.prev ?? ism.curr);
    const score = clamp((ism.curr - 50.0) * 1.5 + (mom >= 0 ? 1.0 : -1.0));
    indicators.push({
      id: 'ism', group: 'Growth', name: 'Manufacturing PMI',
      value: ism.curr, prev: ism.prev ?? ism.curr, score: Math.round(score * 10) / 10, unit: 'index',
      state: ism.curr >= 50 ? 'Expansion (>50)' : 'Contraction (<50)',
      comment: `Survey level at ${ism.curr.toFixed(1)} (${mom >= 0 ? '+' : ''}${mom.toFixed(1)} MoM). ${ism.curr >= 50 ? 'Positive industrial demand.' : 'Manufacturing drag.'}`
    });
  }

  const srv = getLatestIndicatorPair(seriesList, 'services', cutoffStr);
  if (srv.curr !== null) {
    const mom = srv.curr - (srv.prev ?? srv.curr);
    const score = clamp((srv.curr - 50.0) * 1.5 + (mom >= 0 ? 1.0 : -1.0));
    indicators.push({
      id: 'services', group: 'Growth', name: 'Services PMI',
      value: srv.curr, prev: srv.prev ?? srv.curr, score: Math.round(score * 10) / 10, unit: 'index',
      state: srv.curr >= 50 ? 'Expanding Services' : 'Contraction (<50)',
      comment: `Services PMI at ${srv.curr.toFixed(1)} (${mom >= 0 ? '+' : ''}${mom.toFixed(1)} MoM). Services represent >70% of US economic activity.`
    });
  }

  const sent = getLatestIndicatorPair(seriesList, 'sentiment', cutoffStr);
  if (sent.curr !== null) {
    const score = clamp((sent.curr - 75.0) / 2.5);
    indicators.push({
      id: 'sentiment', group: 'Growth', name: 'Consumer Sentiment',
      value: sent.curr, prev: sent.prev ?? sent.curr, score: Math.round(score * 10) / 10, unit: 'index',
      state: sent.curr < 65 ? 'Depressed Outlook' : sent.curr < 80 ? 'Moderate' : 'Optimistic',
      comment: `UMCSI at ${sent.curr.toFixed(1)}. Subdued confidence reflects consumer sensitivity to higher price levels.`
    });
  }

  const perm = getLatestIndicatorPair(seriesList, 'permits', cutoffStr);
  if (perm.curr !== null) {
    const score = clamp((perm.curr - 1500.0) / 45.0);
    indicators.push({
      id: 'permits', group: 'Growth', name: 'Building Permits',
      value: perm.curr, prev: perm.prev ?? perm.curr, score: Math.round(score * 10) / 10, unit: 'k units',
      state: perm.curr >= 1500 ? 'Healthy Construction' : 'Housing Moderation',
      comment: `Building permits at ${perm.curr.toFixed(0)}k annualized. Leading long-cycle residential indicator.`
    });
  }

  const gdp = getLatestIndicatorPair(seriesList, 'gdp', cutoffStr);
  if (gdp.curr !== null) {
    const score = clamp((gdp.curr - 2.0) * 3.0);
    indicators.push({
      id: 'gdp', group: 'Growth', name: 'Real GDP Growth',
      value: gdp.curr, prev: gdp.prev ?? gdp.curr, score: Math.round(score * 10) / 10, unit: '% ann.',
      state: gdp.curr >= 2.5 ? 'Above Potential' : gdp.curr >= 1.5 ? 'Trend Growth' : 'Sub-trend',
      comment: `Real GDP expanding at ${gdp.curr.toFixed(1)}% annualized vs 2.0% historical benchmark potential.`
    });
  }

  // 2. Inflation Group
  const cpi = getLatestIndicatorPair(seriesList, 'cpi', cutoffStr);
  if (cpi.curr !== null) {
    const score = clamp((cpi.curr - 2.0) * 2.5);
    indicators.push({
      id: 'cpi', group: 'Inflation', name: 'Headline CPI',
      value: cpi.curr, prev: cpi.prev ?? cpi.curr, score: Math.round(score * 10) / 10, unit: '% YoY',
      state: cpi.curr >= 3.5 ? 'Elevated' : cpi.curr >= 2.5 ? 'Sticky' : 'Target Zone',
      comment: `Consumer price inflation at ${cpi.curr.toFixed(2)}% YoY vs 2.0% central bank target.`
    });
  }

  const coreCpi = getLatestIndicatorPair(seriesList, 'core_cpi', cutoffStr);
  if (coreCpi.curr !== null) {
    const score = clamp((coreCpi.curr - 2.0) * 3.0);
    indicators.push({
      id: 'core_cpi', group: 'Inflation', name: 'Core CPI (ex-Food/Energy)',
      value: coreCpi.curr, prev: coreCpi.prev ?? coreCpi.curr, score: Math.round(score * 10) / 10, unit: '% YoY',
      state: coreCpi.curr >= 3.0 ? 'Sticky Core' : 'Contained Core',
      comment: `Core CPI at ${coreCpi.curr.toFixed(2)}% YoY. Benchmark underlying measure for interest rate expectations.`
    });
  }

  const ppi = getLatestIndicatorPair(seriesList, 'ppi', cutoffStr);
  if (ppi.curr !== null) {
    const score = clamp((ppi.curr - 2.0) * 1.8);
    indicators.push({
      id: 'ppi', group: 'Inflation', name: 'Producer Prices (PPI)',
      value: ppi.curr, prev: ppi.prev ?? ppi.curr, score: Math.round(score * 10) / 10, unit: '% YoY',
      state: ppi.curr >= 5.0 ? 'High Pipeline Costs' : 'Moderate Pipeline',
      comment: `Finished Goods PPI at ${ppi.curr.toFixed(2)}% YoY. Upstream price pressure feeding consumer goods.`
    });
  }

  const corePpi = getLatestIndicatorPair(seriesList, 'core_ppi', cutoffStr);
  if (corePpi.curr !== null) {
    const score = clamp((corePpi.curr - 2.0) * 2.5);
    indicators.push({
      id: 'core_ppi', group: 'Inflation', name: 'Core PPI',
      value: corePpi.curr, prev: corePpi.prev ?? corePpi.curr, score: Math.round(score * 10) / 10, unit: '% YoY',
      state: corePpi.curr >= 3.5 ? 'Pipeline Sticky' : 'Normal',
      comment: `Core Producer Prices at ${corePpi.curr.toFixed(2)}% YoY.`
    });
  }

  // 3. Employment Group
  const jobs = getLatestIndicatorPair(seriesList, 'jobs', cutoffStr);
  if (jobs.curr !== null) {
    const score = clamp((jobs.curr - 110.0) / 15.0);
    indicators.push({
      id: 'jobs', group: 'Employment', name: 'Monthly Payroll Change',
      value: jobs.curr, prev: jobs.prev ?? jobs.curr, score: Math.round(score * 10) / 10, unit: 'k jobs',
      state: jobs.curr >= 150 ? 'Strong Hiring' : jobs.curr >= 100 ? 'Steady Labor' : 'Cooling Labor',
      comment: `Monthly addition of ${jobs.curr >= 0 ? '+' : ''}${jobs.curr.toFixed(0)}k jobs (labor replacement hurdle is ~100k-120k).`
    });
  }

  // 4. Monetary Conditions Group
  const m2 = getLatestIndicatorPair(seriesList, 'm2', cutoffStr);
  if (m2.curr !== null) {
    const score = clamp((m2.curr - 4.5) * 1.6);
    indicators.push({
      id: 'm2', group: 'Monetary', name: 'M2 Money Supply',
      value: m2.curr, prev: m2.prev ?? m2.curr, score: Math.round(score * 10) / 10, unit: '% YoY',
      state: m2.curr >= 6.0 ? 'Expansionary Liquidity' : 'Neutral Liquidity',
      comment: `M2 money supply growing at ${m2.curr.toFixed(2)}% YoY.`
    });
  }

  const ff = getLatestIndicatorPair(seriesList, 'fedfunds', cutoffStr);
  if (ff.curr !== null) {
    const score = clamp((ff.curr - 2.25) * 2.2);
    indicators.push({
      id: 'fedfunds', group: 'Monetary', name: 'Effective Fed Funds',
      value: ff.curr, prev: ff.prev ?? ff.curr, score: Math.round(score * 10) / 10, unit: '%',
      state: ff.curr >= 3.0 ? 'Restrictive Setting' : 'Neutral Policy',
      comment: `Benchmark Fed policy rate at ${ff.curr.toFixed(2)}%. Central hurdle for global dollar borrowing.`
    });
  }

  const t10 = getLatestIndicatorPair(seriesList, 'treasury', cutoffStr);
  if (t10.curr !== null) {
    const score = clamp((t10.curr - 2.5) * 2.4);
    indicators.push({
      id: 'treasury', group: 'Monetary', name: '10Y Treasury Yield',
      value: t10.curr, prev: t10.prev ?? t10.curr, score: Math.round(score * 10) / 10, unit: '%',
      state: t10.curr >= 4.0 ? 'High Yield Premium' : 'Moderate Yield',
      comment: `Benchmark 10Y yield at ${t10.curr.toFixed(2)}%. Critical driver of cross-border FX carry flows.`
    });
  }

  const fedassets = getLatestIndicatorPair(seriesList, 'fedassets', cutoffStr);
  if (fedassets.curr !== null) {
    const score = clamp((7.5 - fedassets.curr) * 2.5);
    indicators.push({
      id: 'fedassets', group: 'Monetary', name: 'Federal Reserve Balance Sheet',
      value: fedassets.curr, prev: fedassets.prev ?? fedassets.curr, score: Math.round(score * 10) / 10, unit: '$ trillion',
      state: fedassets.curr < 7.5 ? 'Active QT Runoff' : 'Expanded Assets',
      comment: `Fed total assets at $${fedassets.curr.toFixed(2)}T. Balance sheet runoff tightens systemic liquidity.`
    });
  }

  // Group averages
  const gScores = indicators.filter(x => x.group === 'Growth').map(x => x.score);
  const iScores = indicators.filter(x => x.group === 'Inflation').map(x => x.score);
  const eScores = indicators.filter(x => x.group === 'Employment').map(x => x.score);
  const mScores = indicators.filter(x => x.group === 'Monetary').map(x => x.score);

  const growthAvg = gScores.length ? gScores.reduce((a, b) => a + b, 0) / gScores.length : 0;
  const inflAvg = iScores.length ? iScores.reduce((a, b) => a + b, 0) / iScores.length : 0;
  const empAvg = eScores.length ? eScores.reduce((a, b) => a + b, 0) / eScores.length : 0;
  const monAvg = mScores.length ? mScores.reduce((a, b) => a + b, 0) / mScores.length : 0;

  const netScore = (growthAvg * 0.25 + inflAvg * 0.35 + empAvg * 0.20 + monAvg * 0.20) * 10.0;

  let stance = 'NEUTRAL / BALANCED';
  let stanceDesc = 'Macro drivers are evenly balanced; range-bound trading conditions predominate.';
  let stanceType: 'bullish' | 'bearish' | 'neutral' = 'neutral';

  if (netScore >= 45) {
    stance = 'AGGRESSIVELY HAWKISH';
    stanceDesc = 'High inflation, restrictive policy, and resilient labor provide maximum USD tailwind.';
    stanceType = 'bullish';
  } else if (netScore >= 15) {
    stance = 'MODERATELY HAWKISH';
    stanceDesc = 'Persistent price pressures and high yields maintain an attractive USD carry advantage.';
    stanceType = 'bullish';
  } else if (netScore <= -45) {
    stance = 'AGGRESSIVELY DOVISH';
    stanceDesc = 'Severe growth contraction and disinflation necessitate rapid rate cuts; bearish USD.';
    stanceType = 'bearish';
  } else if (netScore <= -15) {
    stance = 'MODERATELY DOVISH';
    stanceDesc = 'Cooling economic momentum and receding inflation point to policy easing.';
    stanceType = 'bearish';
  }

  return {
    cutoff: cutoffStr,
    netScore: Math.round(netScore * 10) / 10,
    stance,
    stanceDesc,
    stanceType,
    groupScores: {
      growth: Math.round(growthAvg * 10) / 10,
      inflation: Math.round(inflAvg * 10) / 10,
      employment: Math.round(empAvg * 10) / 10,
      monetary: Math.round(monAvg * 10) / 10
    },
    indicators
  };
}

export function computeMacroRegime(seriesList: SeriesData[], cutoffStr: string): MacroRegimeResult {
  const current = computeEndogenousScore(seriesList, cutoffStr);
  const gx = current.groupScores.growth;
  const iy = current.groupScores.inflation;

  // Approximate 3M previous coordinates
  const prevCutoff = monthShift(cutoffStr + '-01', -3).slice(0, 7);
  const prevEndo = computeEndogenousScore(seriesList, prevCutoff);
  const prevGx = prevEndo.groupScores.growth;
  const prevIy = prevEndo.groupScores.inflation;

  let regimeId: 'reflation' | 'stagflation' | 'deflation' | 'goldilocks';
  let regimeName: string;
  let regimeCode: string;
  let regimeDesc: string;
  let badgeType: 'bullish' | 'bearish' | 'neutral' | 'cyan';

  if (gx >= 0 && iy >= 0) {
    regimeId = 'reflation';
    regimeCode = 'Q1: REFLATION';
    regimeName = 'Reflation / Economic Expansion';
    regimeDesc = 'Synchronized acceleration: manufacturing & services expanding alongside active pricing power.';
    badgeType = 'bullish';
  } else if (gx < 0 && iy >= 0) {
    regimeId = 'stagflation';
    regimeCode = 'Q2: STAGFLATION';
    regimeName = 'Stagflation / Late-Cycle Inflation';
    regimeDesc = 'Growth is decelerating below potential while upstream input costs and inflation remain sticky.';
    badgeType = 'bearish';
  } else if (gx < 0 && iy < 0) {
    regimeId = 'deflation';
    regimeCode = 'Q3: DEFLATION';
    regimeName = 'Deflation / Contraction';
    regimeDesc = 'Contractionary pressures: both economic activity and price growth are declining below trend.';
    badgeType = 'bearish';
  } else {
    regimeId = 'goldilocks';
    regimeCode = 'Q4: GOLDILOCKS';
    regimeName = 'Goldilocks / Disinflationary Growth';
    regimeDesc = 'Growth continues expanding while inflation normalizes back toward central bank target.';
    badgeType = 'cyan';
  }

  const playbooks = {
    reflation: {
      fx: 'Pro-cyclical high-beta FX outperformance: Long AUD, CAD, and NZD against funding currencies (JPY, CHF). USD softens as global growth outside the US accelerates.',
      fixedIncome: 'Underweight duration across 10Y/30Y Treasuries. Yields rise aggressively driven by rising real growth expectations and breakeven inflation.',
      equities: 'Financials, Industrials, Materials, and Energy lead market alpha. Small-caps (Russell 2000) outperform megacap tech on accelerating economic demand.',
      commodities: 'Industrial metals (Copper, Iron Ore) and Crude Oil surge on global supply-demand tightness. Broad commodity index long is prime trade.'
    },
    stagflation: {
      fx: 'Long USD on yield preservation and international cash liquidity. Short low-yielding G10 currencies (JPY, EUR, CHF) squeezed by higher global commodity import bills.',
      fixedIncome: '2Y yields press higher as central banks maintain restrictive terminal rates. Term premium rises; hold short-duration T-Bills and floating rates.',
      equities: 'Underweight high-PE growth tech vulnerable to discount rate surges. Overweight Healthcare, Consumer Staples, and cash-rich dividend aristocrats.',
      commodities: 'Crude oil and natural gas benefit from structural supply constraints. Gold outperforms as a premier hedge against currency debasement and real stagflation.'
    },
    deflation: {
      fx: 'Buy defensive safe havens: Long JPY (unwinding of global carry trades), Long CHF, and USD cash. Avoid commodity currencies (AUD, CAD, NZD).',
      fixedIncome: 'Maximum long duration exposure. Benchmark 10Y and 30Y Treasury yields plummet as the market prices rapid emergency policy rate cuts.',
      equities: 'Severe earnings contraction multiple compression. Rotate capital strictly into defensive utilities or cash equivalents.',
      commodities: 'Sell Copper, WTI Crude, and Industrial Metals. Disinflationary demand collapse cripples physical commodity consumption.'
    },
    goldilocks: {
      fx: 'Strong global risk sentiment favors high-yielding carry trades and growth currencies (AUD/USD, EUR/USD). Modest USD weakness.',
      fixedIncome: 'Yields stabilize as inflation normalizes. Attractive carry in investment-grade corporate credit and municipal bonds.',
      equities: 'Prime sweet-spot for equities: Nasdaq 100, S&P 500, semiconductor leaders, and growth stocks expand multiples in an ideal non-inflationary boom.',
      commodities: 'Industrial metals post moderate gains; Gold and energy remain range-bound without urgent inflation or panic hedging demand.'
    }
  };

  return {
    regimeId,
    regimeName,
    regimeCode,
    regimeDesc,
    badgeType,
    coordinates: { growth: gx, inflation: iy },
    prevCoordinates: { growth: prevGx, inflation: prevIy },
    playbook: playbooks[regimeId]
  };
}

export function computeExogenousPairs(
  seriesList: SeriesData[],
  cutoffStr: string,
  foreign?: MacroPayload['foreignBenchmarks']
): ExogenousPairItem[] {
  const t10 = getLatestIndicatorPair(seriesList, 'treasury', cutoffStr).curr || 4.68;
  const ff = getLatestIndicatorPair(seriesList, 'fedfunds', cutoffStr).curr || 3.63;
  const gdp = getLatestIndicatorPair(seriesList, 'gdp', cutoffStr).curr || 1.5;

  // Live Foreign Yields & Rates (sourced directly from FRED, falling back to benchmark defaults)
  const au10y = foreign?.au10y?.value ?? 4.22;
  const auCash = foreign?.auRate?.value ?? 4.10;
  const de10y = foreign?.de10y?.value ?? 2.45;
  const ecbRate = foreign?.ecbRate?.value ?? 3.00;
  const jp10y = foreign?.jp10y?.value ?? 1.05;
  const bojRate = foreign?.bojRate?.value ?? 0.25;
  const gb10y = foreign?.gb10y?.value ?? 4.15;
  const tips10y = foreign?.tips10y?.value ?? Math.max(1.8, t10 - 2.4);

  // Spreads
  const au10ySpread = (au10y - t10) * 100;
  const auCashSpread = (auCash - ff) * 100;
  const ecbSpread = (ecbRate - ff) * 100;
  const bundSpread = (de10y - t10) * 100;
  const jpy10ySpread = (t10 - jp10y) * 100;
  const jpyPolicySpread = (ff - bojRate) * 100;
  const giltSpread = (gb10y - t10) * 100;
  const boeSpread = (4.75 - ff) * 100;

  return [
    {
      pair: 'AUD/USD',
      name: 'Australian Dollar vs US Dollar',
      proxy: 'Global Cyclical Growth & Commodity Terms of Trade Proxy',
      bias: 'BEARISH AUD/USD',
      biasType: 'bearish',
      netScore: '-58 / 100',
      numericScore: -58,
      drivers: [
        { name: '10Y Sovereign Yield Spread', foreign: `AU 10Y: ${au10y.toFixed(2)}%`, us: `US 10Y: ${t10.toFixed(2)}%`, spread: `${au10ySpread >= 0 ? '+' : ''}${au10ySpread.toFixed(0)} bps`, favors: au10ySpread > 30 ? 'Foreign' : 'USD' },
        { name: 'Relative GDP Growth', foreign: 'AU: 1.10%', us: `US: ${gdp.toFixed(1)}%`, spread: `${(1.10 - gdp).toFixed(1)}%`, favors: 'USD' },
        { name: 'Terms of Trade (Iron Ore/Coal)', foreign: 'China Demand Cooling', us: 'Energy Autonomy', spread: 'Negative Shock', favors: 'USD' },
        { name: 'Central Bank Cash Setting', foreign: `RBA Cash: ${auCash.toFixed(2)}%`, us: `Fed Funds: ${ff.toFixed(2)}%`, spread: `${auCashSpread >= 0 ? '+' : ''}${auCashSpread.toFixed(0)} bps`, favors: 'USD' }
      ],
      thesis: `The US maintains a ${au10ySpread < 0 ? `+${Math.abs(au10ySpread).toFixed(0)} bps bond yield advantage` : `narrow ${au10ySpread.toFixed(0)} bps spread`}. Combined with slowing Chinese industrial demand for Australian iron ore and coal exports, relative fundamental pressure remains firmly to the downside for AUD/USD.`
    },
    {
      pair: 'EUR/USD',
      name: 'Euro vs US Dollar',
      proxy: 'Central Bank Policy Divergence & Energy Cost Burden',
      bias: 'BEARISH EUR/USD',
      biasType: 'bearish',
      netScore: '-64 / 100',
      numericScore: -64,
      drivers: [
        { name: 'Central Bank Policy Rate Spread', foreign: `ECB: ${ecbRate.toFixed(2)}%`, us: `Fed: ${ff.toFixed(2)}%`, spread: `${ecbSpread.toFixed(0)} bps`, favors: 'USD' },
        { name: '10Y Benchmark Spread (Bunds)', foreign: `Bund: ${de10y.toFixed(2)}%`, us: `US 10Y: ${t10.toFixed(2)}%`, spread: `${bundSpread.toFixed(0)} bps`, favors: 'USD' },
        { name: 'Economic Growth Spread', foreign: 'Eurozone: 0.40%', us: `US: ${gdp.toFixed(1)}%`, spread: `${(0.40 - gdp).toFixed(1)}%`, favors: 'USD' },
        { name: 'Manufacturing Sector Health', foreign: 'Germany PMI: <45', us: 'US ISM: >50', spread: 'Transatlantic Divergence', favors: 'USD' }
      ],
      thesis: `A wide ${Math.abs(ecbSpread).toFixed(0)} bps policy rate divergence (ECB ${ecbRate.toFixed(2)}% vs Fed ${ff.toFixed(2)}%) combined with persistent European deindustrialization makes EUR/USD structurally vulnerable against the USD.`
    },
    {
      pair: 'USD/JPY',
      name: 'US Dollar vs Japanese Yen',
      proxy: 'Unhedged Yield Differential & Macro Carry Trade Engine',
      bias: 'BULLISH USD/JPY',
      biasType: 'bullish',
      netScore: '+72 / 100',
      numericScore: 72,
      drivers: [
        { name: '10Y Yield Spread', foreign: `JGB 10Y: ${jp10y.toFixed(2)}%`, us: `US 10Y: ${t10.toFixed(2)}%`, spread: `+${jpy10ySpread.toFixed(0)} bps`, favors: 'USD' },
        { name: 'Policy Rate Differential', foreign: `BOJ: ${bojRate.toFixed(2)}%`, us: `Fed: ${ff.toFixed(2)}%`, spread: `+${jpyPolicySpread.toFixed(0)} bps`, favors: 'USD' },
        { name: 'Real Carry Incentive', foreign: 'Short JPY Carry', us: 'High Real Dollar Return', spread: 'Positive Roll Yield', favors: 'USD' },
        { name: 'Intervention Risk', foreign: 'MoF Jawboning Alert', us: 'Treasury Passivity', spread: 'Tail Risk Only', favors: 'Risk Watch' }
      ],
      thesis: `With a staggering +${jpy10ySpread.toFixed(0)} bps yield spread over JGBs, the carry trade continues to favor the USD against the Yen. The principal tail risk remains direct Ministry of Finance (MoF) currency market intervention.`
    },
    {
      pair: 'GBP/USD',
      name: 'British Pound vs US Dollar',
      proxy: 'Front-End Carry Premium vs UK Structural Growth Inertia',
      bias: 'BEARISH GBP/USD',
      biasType: 'bearish',
      netScore: '-28 / 100',
      numericScore: -28,
      drivers: [
        { name: 'Central Bank Policy Rate Spread', foreign: 'BoE: 4.75%', us: `Fed: ${ff.toFixed(2)}%`, spread: `${boeSpread >= 0 ? '+' : ''}${boeSpread.toFixed(0)} bps`, favors: 'Foreign' },
        { name: '10Y Sovereign Yield Spread (Gilts)', foreign: `Gilt 10Y: ${gb10y.toFixed(2)}%`, us: `US 10Y: ${t10.toFixed(2)}%`, spread: `${giltSpread >= 0 ? '+' : ''}${giltSpread.toFixed(0)} bps`, favors: giltSpread > 0 ? 'Foreign' : 'USD' },
        { name: 'Relative GDP Growth', foreign: 'UK GDP: 0.70%', us: `US: ${gdp.toFixed(1)}%`, spread: `${(0.70 - gdp).toFixed(1)}%`, favors: 'USD' },
        { name: 'Fiscal Headroom & Debt', foreign: 'UK Debt ~100% GDP', us: 'Global Reserve Monopoly', spread: 'UK Budget Friction', favors: 'USD' }
      ],
      thesis: `Although the Bank of England maintains front-end yield support, UK economic stagnation (0.7% vs ${gdp.toFixed(1)}% US) and UK debt headwinds sustain ongoing macroeconomic pressure on GBP/USD.`
    },
    {
      pair: 'XAU/USD',
      name: 'Gold vs US Dollar',
      proxy: 'Real Yield Opportunity Cost vs Sovereign Debasement Hedge',
      bias: 'BULLISH XAU/USD',
      biasType: 'bullish',
      netScore: '+48 / 100',
      numericScore: 48,
      drivers: [
        { name: 'US 10Y Real Yield (TIPS)', foreign: 'Zero Nominal Yield', us: `US TIPS: +${tips10y.toFixed(2)}%`, spread: 'Real Rate Friction', favors: 'USD' },
        { name: 'Central Bank Gold Accumulation', foreign: 'Record Buying (>1,000t/yr)', us: 'De-Dollarization Shift', spread: 'Structural Official Bid', favors: 'Foreign' },
        { name: 'US Fiscal Deficit & Debt Stock', foreign: 'Inelastic Hard Asset', us: 'US Debt > $35T (120% GDP)', spread: 'Debasement Hedge', favors: 'Foreign' },
        { name: 'Geopolitical & Stagflation Hedge', foreign: 'Safe-Haven War Hedge', us: 'Concentrated Fiat Risk', spread: 'Asymmetric Upside', favors: 'Foreign' }
      ],
      thesis: `Despite elevated US 10Y real TIPS yields (+${tips10y.toFixed(2)}%) generating opportunity carrying costs, central bank reserve diversification away from the dollar and persistent $1.8T+ annual US fiscal deficits provide structural support for Gold.`
    }
  ];
}

export function computeKellySizing(
  balance: number,
  winRatePct: number,
  r: number,
  stopLossPips = 50,
  profile: 'half' | 'quarter' | 'full' = 'half'
): KellyCalculationResult {
  const w = Math.max(0.01, Math.min(0.99, winRatePct / 100));
  const fullKelly = w - ((1.0 - w) / Math.max(0.1, r));
  const halfKelly = fullKelly * 0.5;
  const quarterKelly = fullKelly * 0.25;

  const chosenFraction = profile === 'full' ? fullKelly : profile === 'quarter' ? quarterKelly : halfKelly;
  const safeFraction = Math.max(0, chosenFraction);

  const riskDollars = balance * safeFraction;
  const breakevenW = 1.0 / (1.0 + r);
  const ev = (w * r) - (1.0 - w);

  // Standard Lot ($10 per pip for 1.0 standard lot)
  const dollarPerPip = riskDollars / Math.max(1, stopLossPips);
  const recommendedLots = dollarPerPip / 10.0;
  const units = recommendedLots * 100000;
  const maxTrades = safeFraction > 0.005 ? Math.min(25, Math.floor(1.0 / safeFraction)) : 1;

  return {
    accountBalance: balance,
    winRatePct,
    rewardToRisk: r,
    stopLossPips,
    profile,
    fullKellyPct: Math.round(fullKelly * 1000) / 10,
    halfKellyPct: Math.round(halfKelly * 1000) / 10,
    quarterKellyPct: Math.round(quarterKelly * 1000) / 10,
    recommendedRiskPct: Math.round(safeFraction * 1000) / 10,
    riskDollars: Math.round(riskDollars),
    recommendedLots: Math.round(recommendedLots * 10) / 10,
    units: Math.round(units),
    dollarPerPip: Math.round(dollarPerPip * 10) / 10,
    breakevenWinRatePct: Math.round(breakevenW * 1000) / 10,
    expectancyR: Math.round(ev * 100) / 100,
    maxConcurrentPositions: maxTrades
  };
}
