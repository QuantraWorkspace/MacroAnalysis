// Pure position sizing and trade-idea helpers. Tested by scripts/verify_trading.ts.
import { CONTRACTS, IDEAS } from '../../core/config';

export interface SizeInput { symbol: string; account: number; riskPct: number; entry: number; stop: number; quotePerUsd?: number | null; }

// Lots so that hitting the stop loses riskPct of the account (account in USD).
export function positionSize(i: SizeInput) {
  const symbol = i.symbol.toUpperCase();
  const dist = Math.abs(i.entry - i.stop);
  if (!(i.account > 0) || !(i.riskPct > 0) || !(dist > 0)) return { error: 'Enter account, risk % and a stop different from entry.' };
  const contract = symbol === 'XAUUSD' ? CONTRACTS.XAUUSD : CONTRACTS.FX;
  const riskUsd = i.account * i.riskPct / 100;
  const quote = symbol.slice(3);
  const base = symbol.slice(0, 3);
  let quotePerUsd: number | null = null;
  if (quote === 'USD') quotePerUsd = 1;
  else if (base === 'USD') quotePerUsd = i.entry;            // USDJPY etc: entry is quote per USD
  else if (i.quotePerUsd && i.quotePerUsd > 0) quotePerUsd = i.quotePerUsd;
  if (!quotePerUsd) return { error: `${quote} per USD rate needed for a cross pair.` };
  const riskQuote = riskUsd * quotePerUsd;
  const units = riskQuote / dist;
  const lots = units / contract;
  const roundedLots = Math.floor(lots * 100 + 1e-9) / 100; /* round down to 0.01 lot; epsilon absorbs float error */
  return { lots: roundedLots, units: Math.round(roundedLots * contract * 1e6) / 1e6 /* units actually traded at the rounded size */, riskUsd: Math.round(riskUsd * 100) / 100, contract, perLotAtStopUsd: Math.round(dist * contract / quotePerUsd * 100) / 100 };
}

export function levels(direction: 'long' | 'short', entry: number, meanMove: number | null) {
  if (!meanMove || !Number.isFinite(entry)) return null;
  const s = direction === 'long' ? -1 : 1;
  return { entry, stop: entry + s * IDEAS.stopMoves * meanMove, target: entry - s * IDEAS.targetMoves * meanMove };
}

// Ideas: gold from the monthly bias, FX pairs from |pair score| >= minPairScore.
export function tradeIdeas(gold: any, pairs: any, cross: any) {
  const ideas = [];
  if (gold && (gold.bias === 'long' || ['bullish', 'bearish'].includes(gold.bias))) {
    const dir = gold.bias === 'bearish' ? 'short' : 'long';
    ideas.push({ symbol: 'XAUUSD', direction: dir, basis: gold.model === 'v2' ? `Gold bias v2 LONG · ${gold.reason || gold.ruleLabel || ''}` : `Gold monthly bias ${gold.label}`, conviction: gold.strength || (gold.model === 'v2' ? 'rule' : 'weak'),
      levels: levels(dir, cross?.gold?.value, cross?.gold?.meanMove), asOf: cross?.gold?.date || null });
  }
  for (const p of pairs || []) {
    if (p.pair === 'XAUUSD' || p.score == null || Math.abs(p.score) < IDEAS.minPairScore) continue;
    const dir = p.score > 0 ? 'long' : 'short';
    const ref = cross?.fx?.[p.pair];
    ideas.push({ symbol: p.pair, direction: dir, basis: `Macro gap ${p.score > 0 ? '+' : ''}${p.score.toFixed(1)} (${p.favoured} stronger)`,
      conviction: Math.abs(p.score) >= 2 * IDEAS.minPairScore ? 'medium' : 'weak',
      levels: ref?.available ? levels(dir, ref.value, ref.meanMove) : null, asOf: ref?.date || null,
      levelNote: ref?.available ? 'Fed H.10 reference rate (lagged); re-anchor to live price.' : 'No free daily reference rate for this pair.' });
  }
  return ideas;
}
