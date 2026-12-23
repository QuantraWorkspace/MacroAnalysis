import { changeUnit, clamp, monthShift, number } from '../../core/format';
import { state } from '../../core/state';

function historicalAsOf() {
  const latest = (typeof DATA !== 'undefined' && DATA.latest) ? String(DATA.latest).slice(0, 7) : '';
  if (!state.cutoff || !latest || state.cutoff >= latest) return null;
  const year = Number(state.cutoff.slice(0, 4)), month = Number(state.cutoff.slice(5, 7));
  return new Date(Date.UTC(year, month, 0)).toISOString().slice(0, 10);
}

function seriesPoints(s: any) {
  const asOf = historicalAsOf();
  if (asOf && Array.isArray(s?.vintagePoints) && s.vintagePoints.length) {
    return s.vintagePoints.filter((p: any) => String(p[2] || p[0]).slice(0, 10) <= asOf);
  }
  return (s?.points || []).filter((p: any) => p[0].slice(0, 7) <= state.cutoff);
}

function getLatestIndicatorPair(id: any) {
  const s = DATA.series.find((x: any) => x.id === id);
  if (!s) return { curr: null, prev: null };
  const pts = seriesPoints(s);
  if (!pts.length) return { curr: null, prev: null };
  const curr = pts[pts.length - 1][1];
  const prev = pts.length > 1 ? pts[pts.length - 2][1] : null;
  return { curr, prev };
}

function computeMacroCalculations() {
  const list = [];

  // 1. Growth Group
  const ism = getLatestIndicatorPair('ism');
  if (ism.curr !== null) {
    const score = clamp((ism.curr - 50.0) / 1.5);
    list.push({
      id: 'ism', group: 'Growth', name: 'Manufacturing PMI',
      val: ism.curr, score, unit: 'index',
      state: ism.curr >= 50 ? 'Expansion' : 'Contraction',
      comment: `ISM Manufacturing at ${number(ism.curr, 1)} (50-mark is baseline breakeven).`
    });
  }

  const services = getLatestIndicatorPair('services');
  if (services.curr !== null) {
    const score = clamp((services.curr - 50.0) / 1.5);
    list.push({
      id: 'services', group: 'Growth', name: 'Services PMI',
      val: services.curr, score, unit: 'index',
      state: services.curr >= 50 ? 'Expansion' : 'Contraction',
      comment: `Services PMI at ${number(services.curr, 1)} represents over 70% of US GDP.`
    });
  }

  const gdp = getLatestIndicatorPair('gdp');
  if (gdp.curr !== null) {
    const score = clamp((gdp.curr - 2.0) * 2.0);
    list.push({
      id: 'gdp', group: 'Growth', name: 'Real GDP Growth',
      val: gdp.curr, score, unit: '% annualized',
      state: gdp.curr >= 2.0 ? 'Above Potential' : 'Below Potential',
      comment: `Headline US GDP annualized at ${number(gdp.curr, 1)}%. Trend potential is ~1.8-2.0%.`
    });
  }

  const sentiment = getLatestIndicatorPair('sentiment');
  if (sentiment.curr !== null) {
    const score = clamp((sentiment.curr - 65.0) / 4.0);
    list.push({
      id: 'sentiment', group: 'Growth', name: 'Consumer Sentiment',
      val: sentiment.curr, score, unit: 'index',
      state: sentiment.curr >= 65 ? 'Optimistic' : 'Subdued',
      comment: `Univ of Michigan Consumer Sentiment index at ${number(sentiment.curr, 1)}.`
    });
  }

  const permits = getLatestIndicatorPair('permits');
  if (permits.curr !== null) {
    const score = clamp((permits.curr - 1450.0) / 40.0);
    list.push({
      id: 'permits', group: 'Growth', name: 'Building Permits',
      val: permits.curr, score, unit: 'k units',
      state: permits.curr >= 1450 ? 'Healthy Housing' : 'Cooling Construction',
      comment: `Housing permits annualized at ${number(permits.curr, 0)}k units. Premier leading cycle indicator.`
    });
  }

  // 2. Inflation Group
  const cpi = getLatestIndicatorPair('cpi');
  if (cpi.curr !== null) {
    const score = clamp((cpi.curr - 2.0) * 3.0);
    list.push({
      id: 'cpi', group: 'Inflation', name: 'Headline CPI',
      val: cpi.curr, score, unit: '% YoY',
      state: cpi.curr >= 3.0 ? 'Elevated Inflation' : cpi.curr >= 2.0 ? 'Near Target' : 'Sub-target',
      comment: `Headline consumer prices running at ${number(cpi.curr, 2)}% YoY (Fed target is 2.0%).`
    });
  }

  const core_cpi = getLatestIndicatorPair('core_cpi');
  if (core_cpi.curr !== null) {
    const score = clamp((core_cpi.curr - 2.0) * 3.0);
    list.push({
      id: 'core_cpi', group: 'Inflation', name: 'Core CPI (ex-Food/Energy)',
      val: core_cpi.curr, score, unit: '% YoY',
      state: core_cpi.curr >= 3.0 ? 'Sticky Core' : 'Contained Core',
      comment: `Core CPI at ${number(core_cpi.curr, 2)}% YoY. Core price pressures determine monetary stance.`
    });
  }

  const ppi = getLatestIndicatorPair('ppi');
  if (ppi.curr !== null) {
    const score = clamp((ppi.curr - 2.0) * 1.8);
    list.push({
      id: 'ppi', group: 'Inflation', name: 'Producer Prices (PPI)',
      val: ppi.curr, score, unit: '% YoY',
      state: ppi.curr >= 5.0 ? 'Severe Pipeline Costs' : 'Moderate Pipeline',
      comment: `Finished Goods PPI at ${number(ppi.curr, 2)}% YoY. Upstream pricing feeds consumer prices.`
    });
  }

  const core_ppi = getLatestIndicatorPair('core_ppi');
  if (core_ppi.curr !== null) {
    const score = clamp((core_ppi.curr - 2.0) * 2.5);
    list.push({
      id: 'core_ppi', group: 'Inflation', name: 'Core PPI',
      val: core_ppi.curr, score, unit: '% YoY',
      state: core_ppi.curr >= 3.5 ? 'Pipeline Sticky' : 'Normal',
      comment: `Core Producer Prices at ${number(core_ppi.curr, 2)}% YoY.`
    });
  }

  // 3. Employment Group
  const jobs = getLatestIndicatorPair('jobs');
  if (jobs.curr !== null) {
    const score = clamp((jobs.curr - 110.0) / 15.0);
    list.push({
      id: 'jobs', group: 'Employment', name: 'Monthly Payroll Change',
      val: jobs.curr, score, unit: 'k jobs',
      state: jobs.curr >= 150 ? 'Robust Hiring' : jobs.curr >= 100 ? 'Steady Labor' : 'Cooling Labor',
      comment: `Monthly addition of ${jobs.curr >= 0 ? '+' : ''}${number(jobs.curr, 0)}k jobs (breakeven is ~100k-120k).`
    });
  }

  // 4. Monetary Group
  const m2 = getLatestIndicatorPair('m2');
  if (m2.curr !== null) {
    const score = clamp((m2.curr - 4.5) * 1.6);
    list.push({
      id: 'm2', group: 'Monetary', name: 'M2 Money Supply',
      val: m2.curr, score, unit: '% YoY',
      state: m2.curr >= 6.0 ? 'Expansionary Liquidity' : 'Neutral Liquidity',
      comment: `M2 money supply growing at ${number(m2.curr, 2)}% YoY.`
    });
  }

  const ff = getLatestIndicatorPair('fedfunds');
  if (ff.curr !== null) {
    const score = clamp((ff.curr - 2.25) * 2.2);
    list.push({
      id: 'fedfunds', group: 'Monetary', name: 'Effective Fed Funds',
      val: ff.curr, score, unit: '%',
      state: ff.curr >= 3.0 ? 'Restrictive Policy' : 'Neutral Policy',
      comment: `Fed policy rate at ${number(ff.curr, 2)}%. Anchor of global borrowing hurdle.`
    });
  }

  const t10 = getLatestIndicatorPair('treasury');
  if (t10.curr !== null) {
    const score = clamp((t10.curr - 2.5) * 2.4);
    list.push({
      id: 'treasury', group: 'Monetary', name: '10Y Treasury Yield',
      val: t10.curr, score, unit: '%',
      state: t10.curr >= 4.0 ? 'High Yield Term Premium' : 'Moderate Yield',
      comment: `10Y benchmark yield at ${number(t10.curr, 2)}%. Core anchor of international capital flows.`
    });
  }

  const fedassets = getLatestIndicatorPair('fedassets');
  if (fedassets.curr !== null) {
    const score = clamp((7.5 - fedassets.curr) * 2.5);
    list.push({
      id: 'fedassets', group: 'Monetary', name: 'Federal Reserve Balance Sheet',
      val: fedassets.curr, score, unit: '$ trillion',
      state: fedassets.curr < 7.5 ? 'Active QT Runoff' : 'Expanded Assets',
      comment: `Total Fed assets at $${number(fedassets.curr, 2)}T. QT balance sheet runoff drains liquidity.`
    });
  }

  // Group aggregations
  const gScores = list.filter(x => x.group === 'Growth').map(x => x.score);
  const iScores = list.filter(x => x.group === 'Inflation').map(x => x.score);
  const eScores = list.filter(x => x.group === 'Employment').map(x => x.score);
  const mScores = list.filter(x => x.group === 'Monetary').map(x => x.score);

  const actualGrowthAvg = gScores.length ? gScores.reduce((a, b) => a + b, 0) / gScores.length : 0;
  const actualInflAvg = iScores.length ? iScores.reduce((a, b) => a + b, 0) / iScores.length : 0;
  const actualEmpAvg = eScores.length ? eScores.reduce((a, b) => a + b, 0) / eScores.length : 0;
  const actualMonAvg = mScores.length ? mScores.reduce((a, b) => a + b, 0) / mScores.length : 0;

  // Use simulated growth/inflation if simulator active
  const growthAvg = state.simActive ? state.simGrowth : actualGrowthAvg;
  const inflAvg = state.simActive ? state.simInfl : actualInflAvg;
  const empAvg = actualEmpAvg;
  const monAvg = actualMonAvg;

  const netScore = (growthAvg * 0.25 + inflAvg * 0.35 + empAvg * 0.20 + monAvg * 0.20) * 10.0;

  let stance = 'NEUTRAL / BALANCED';
  let stanceDesc = 'Macro factors are in equilibrium; range-bound conditions predominate.';
  let stancePill = 'bg-neutral';
  let cardClass = 'neutral';

  if (netScore >= 45) {
    stance = 'AGGRESSIVELY HAWKISH';
    stanceDesc = 'High inflation, restrictive policy and resilient labor provide maximum USD tailwind.';
    stancePill = 'bg-bullish';
    cardClass = 'bullish';
  } else if (netScore >= 15) {
    stance = 'MODERATELY HAWKISH';
    stanceDesc = 'Persistent price pressures and high yields maintain an attractive USD carry advantage.';
    stancePill = 'bg-bullish';
    cardClass = 'bullish';
  } else if (netScore <= -45) {
    stance = 'AGGRESSIVELY DOVISH';
    stanceDesc = 'Severe growth contraction and disinflation necessitate rapid rate cuts; bearish USD.';
    stancePill = 'bg-bearish';
    cardClass = 'bearish';
  } else if (netScore <= -15) {
    stance = 'MODERATELY DOVISH';
    stanceDesc = 'Cooling economic momentum and receding inflation point to policy easing.';
    stancePill = 'bg-bearish';
    cardClass = 'bearish';
  }

  // Macro Regime Classification
  let regimeId = 'reflation';
  let regimeName = 'Reflation / Boom';
  let regimeDesc = 'Both economic growth momentum and inflation pressures are expanding concurrently.';
  let regimePill = 'bg-bullish';

  if (growthAvg >= 0 && inflAvg >= 0) {
    regimeId = 'reflation';
    regimeName = 'Q1: Reflation / Expansion';
    regimeDesc = 'Synchronized acceleration: manufacturing & services expanding alongside active pricing power.';
    regimePill = 'bg-bullish';
  } else if (growthAvg < 0 && inflAvg >= 0) {
    regimeId = 'stagflation';
    regimeName = 'Q2: Stagflation / Late-Cycle';
    regimeDesc = 'Growth is decelerating below potential while upstream input costs and inflation remain sticky.';
    regimePill = 'bg-bearish';
  } else if (growthAvg < 0 && inflAvg < 0) {
    regimeId = 'deflation';
    regimeName = 'Q3: Deflation / Contraction';
    regimeDesc = 'Contractionary pressures: both economic activity and price growth are declining.';
    regimePill = 'bg-purple';
  } else {
    regimeId = 'goldilocks';
    regimeName = 'Q4: Goldilocks / Disinflation';
    regimeDesc = 'Growth continues expanding while inflation normalizes back toward central bank target.';
    regimePill = 'bg-cyan';
  }

  return {
    netScore: Math.round(netScore * 10) / 10,
    stance,
    stanceDesc,
    stancePill,
    cardClass,
    growthAvg: Math.round(growthAvg * 10) / 10,
    inflAvg: Math.round(inflAvg * 10) / 10,
    actualGrowthAvg: Math.round(actualGrowthAvg * 10) / 10,
    actualInflAvg: Math.round(actualInflAvg * 10) / 10,
    empAvg: Math.round(empAvg * 10) / 10,
    monAvg: Math.round(monAvg * 10) / 10,
    regimeId,
    regimeName,
    regimeDesc,
    regimePill,
    indicators: list
  };
}

const scoreWeights={Growth:.25,Inflation:.35,Employment:.20,Monetary:.20};

const scoreRules={ism:'(PMI − 50) ÷ 1.5',services:'(PMI − 50) ÷ 1.5',gdp:'(GDP annualized % − 2) × 2',sentiment:'(Index − 65) ÷ 4',permits:'(Permits in thousands − 1,450) ÷ 40',cpi:'(YoY % − 2) × 3',core_cpi:'(YoY % − 2) × 3',ppi:'(YoY % − 2) × 1.8',core_ppi:'(YoY % − 2) × 2.5',jobs:'(Payroll change in thousands − 110) ÷ 15',m2:'(YoY % − 4.5) × 1.6',fedfunds:'(Rate % − 2.25) × 2.2',treasury:'(Yield % − 2.5) × 2.4',fedassets:'(7.5 − Assets in trillions) × 2.5'};

function scoreContribution(calc: any,item: any) {
  return item.score * (scoreWeights as Record<string, any>)[item.group] * 10 / calc.indicators.filter((i: any)=>i.group===item.group).length;
}

function summary(s: any) {
  const points = seriesPoints(s);
  const last = points.at(-1);
  if (!last) return { points, last: null, percentile: null, delta: null, history: [] };
  const prev = points.at(-2);
  const delta = prev && monthShift(prev[0], s.step).slice(0, 7) === last[0].slice(0, 7) ? last[1] - prev[1] : null;
  const historyStart = state.history === 'all' ? null : monthShift(last[0], -120).slice(0, 7);
  const history = historyStart === null ? points : points.filter((p: any) => p[0].slice(0, 7) > historyStart);
  const percentile = (100 * history.filter((p: any) => p[1] <= last[1]).length) / history.length;
  return { points, last, delta, percentile, history };
}

const deltaLabel = (s: any, d: any) => d === null ? 'No prior reading' : `${Math.abs(d) < 1e-8 ? '→' : d > 0 ? '↑' : '↓'} ${number(Math.abs(d), s.decimals)} ${changeUnit(s)}`;

export { computeMacroCalculations, deltaLabel, getLatestIndicatorPair, historicalAsOf, scoreContribution, scoreRules, scoreWeights, seriesPoints, summary };
