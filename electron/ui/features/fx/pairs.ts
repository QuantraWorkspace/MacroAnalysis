// Pure FX helpers: pair scores and currency ranking. Tested by scripts/verify_fx.ts.
export const PAIRS = ['EURUSD', 'USDJPY', 'GBPUSD', 'AUDUSD', 'USDCAD', 'USDCHF', 'EURJPY', 'GBPJPY', 'AUDJPY', 'EURGBP'];

export interface PairScore { pair: string; base: string; quote: string; score: number | null; favoured: string | null; partial: boolean; reason?: string; }

// Pair score = base currency score minus quote currency score (both on the -100..+100 scale).
export function pairScores(scores: Record<string, { score: number | null; partial?: boolean }>, pairs = PAIRS): PairScore[] {
  return pairs.map(pair => {
    const base = pair.slice(0, 3), quote = pair.slice(3);
    const b = scores[base], q = scores[quote];
    if (b?.score == null || q?.score == null) {
      const missing = [b?.score == null ? base : null, q?.score == null ? quote : null].filter(Boolean).join(' and ');
      return { pair, base, quote, score: null, favoured: null, partial: true, reason: `${missing} score unavailable` };
    }
    const score = Math.round((b.score - q.score) * 10) / 10;
    return { pair, base, quote, score, favoured: score > 0 ? base : score < 0 ? quote : null, partial: Boolean(b.partial || q.partial) };
  });
}

export function rankPairs(rows: PairScore[]) {
  return [...rows].sort((a, b) => (b.score == null ? -1 : Math.abs(b.score)) - (a.score == null ? -1 : Math.abs(a.score)));
}

export function rankCurrencies(scores: Record<string, { score: number | null }>) {
  return Object.entries(scores).filter(([, v]) => v?.score != null).sort((a, b) => (b[1].score as number) - (a[1].score as number)).map(([ccy, v]) => ({ ccy, score: v.score }));
}

export function daysUntil(isoDate: string, now: Date) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const target = Date.UTC(y, m - 1, d);
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((target - today) / 86400000);
}
