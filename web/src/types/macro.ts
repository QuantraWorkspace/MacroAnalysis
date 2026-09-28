export interface Point {
  0: string; // date YYYY-MM-DD
  1: number; // transformed value
  2?: string; // cell / reference
  3?: number; // raw value
  4?: string | null; // comparison date
}

export interface SeriesData {
  id: string;
  group: 'Growth' | 'Inflation' | 'Employment' | 'Monetary conditions';
  name: string;
  sheet?: string;
  seriesId?: string;
  provider?: string;
  transform: string;
  unit: string;
  decimals: number;
  url: string;
  note: string;
  points: [string, number, string?, number?, (string | null)?][];
  step: number;
  status?: string;
  frequency?: string;
  rawStart?: string;
  rawEnd?: string;
  gaps?: string[];
  skipped?: number;
}

export interface MacroPayload {
  source: string;
  mode: 'current' | 'archive';
  built: string;
  refreshedAt?: string;
  latest: string;
  earliest: string;
  series: SeriesData[];
  errors?: Record<string, string>;
  fingerprint?: string;
  foreignBenchmarks?: {
    de10y?: { value: number; date: string } | null;
    jp10y?: { value: number; date: string } | null;
    gb10y?: { value: number; date: string } | null;
    au10y?: { value: number; date: string } | null;
    tips10y?: { value: number; date: string } | null;
    ecbRate?: { value: number; date: string } | null;
    bojRate?: { value: number; date: string } | null;
    auRate?: { value: number; date: string } | null;
    fetchedAt?: string;
  };
}

export interface EndogenousIndicatorItem {
  id: string;
  group: 'Growth' | 'Inflation' | 'Employment' | 'Monetary';
  name: string;
  value: number;
  prev: number;
  score: number;
  unit: string;
  state: string;
  comment: string;
}

export interface EndogenousResult {
  cutoff: string;
  netScore: number;
  stance: string;
  stanceDesc: string;
  stanceType: 'bullish' | 'bearish' | 'neutral';
  groupScores: {
    growth: number;
    inflation: number;
    employment: number;
    monetary: number;
  };
  indicators: EndogenousIndicatorItem[];
}

export interface RegimeCoordinates {
  growth: number;
  inflation: number;
}

export interface MacroRegimeResult {
  regimeId: 'reflation' | 'stagflation' | 'deflation' | 'goldilocks';
  regimeName: string;
  regimeCode: string;
  regimeDesc: string;
  badgeType: 'bullish' | 'bearish' | 'neutral' | 'cyan';
  coordinates: RegimeCoordinates;
  prevCoordinates: RegimeCoordinates;
  playbook: {
    fx: string;
    fixedIncome: string;
    equities: string;
    commodities: string;
  };
}

export interface ExogenousDriver {
  name: string;
  foreign: string;
  us: string;
  spread: string;
  favors: 'USD' | 'Foreign' | 'Neutral' | 'Risk Watch';
}

export interface ExogenousPairItem {
  pair: string;
  name: string;
  proxy: string;
  netScore: string;
  numericScore: number;
  bias: string;
  biasType: 'bullish' | 'bearish' | 'neutral';
  drivers: ExogenousDriver[];
  thesis: string;
}

export interface KellyCalculationResult {
  accountBalance: number;
  winRatePct: number;
  rewardToRisk: number;
  stopLossPips: number;
  profile: 'half' | 'quarter' | 'full';
  fullKellyPct: number;
  halfKellyPct: number;
  quarterKellyPct: number;
  recommendedRiskPct: number;
  riskDollars: number;
  recommendedLots: number;
  units: number;
  dollarPerPip: number;
  breakevenWinRatePct: number;
  expectancyR: number;
  maxConcurrentPositions: number;
}
