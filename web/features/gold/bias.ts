// @ts-nocheck
import { shiftYearMonth } from '../../core/format';
import { clamp, number } from '../../core/format';
import { service, state } from '../../core/state';

const GOLD_BIAS_DRIVERS = ['tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2'];
import MODEL from '../../../data/gold_bias_model.json';
import { apiPost } from '../../data/api';

// Weights, anchors, thresholds and boosts are shared with scripts/gold_bias.py.
const DIRECTION_THRESHOLD = MODEL.thresholds.direction;
const STRENGTH_MEDIUM = MODEL.thresholds.strengthMedium;
const STRENGTH_STRONG = MODEL.thresholds.strengthStrong;
const FREEZE_MIN_STRENGTH = MODEL.thresholds.freezeMinStrength;
const BPS_PER_PERCENT = 100;

function strengthRank(strength) {
  return { weak: 1, medium: 2, strong: 3 }[strength] || 0;
}

function shouldFreezeBias(bias) {
  if (!bias || !['bullish', 'bearish'].includes(bias.bias) || bias.net === null) return false;
  return strengthRank(bias.strength) >= strengthRank(FREEZE_MIN_STRENGTH);
}

function scoreGoldDrivers(readings, changes = {}) {
  const hasTips = readings.tips !== null && readings.tips !== undefined;
  const hasUsd = readings.usd !== null && readings.usd !== undefined;
  const weightOf = d => ('weightWithTipsOrUsd' in d && (hasTips || hasUsd)) ? d.weightWithTipsOrUsd
    : ('weightWithoutTips' in d && !hasTips) ? d.weightWithoutTips : d.weight;
  const specs = MODEL.drivers.map(d => ({ id: d.id, name: d.name, weight: weightOf(d),
    level: v => clamp(d.levelDir * (v - d.anchor) * d.levelScale), change: x => clamp(d.changeDir * x * d.changeScale) }));
  const { blend, confirmation: confirm } = MODEL;
  const items = specs.filter(s => s.weight > 0 && readings[s.id] !== null && readings[s.id] !== undefined).map(s => {
    const level = s.level(readings[s.id]);
    const delta = changes[s.id];
    const score = delta === null || delta === undefined ? level : (blend.level * level + blend.change * s.change(delta));
    return { id: s.id, name: s.name, value: readings[s.id], change: delta ?? null, score, weight: s.weight };
  });
  if (!items.length) return { items: [], net: null };
  const weightSum = items.reduce((sum, item) => sum + item.weight, 0);
  let net = items.reduce((sum, item) => sum + item.score * (item.weight / weightSum), 0);

  const tipsItem = items.find(i => i.id === 'tips' && i.change !== null && i.change !== undefined);
  const aux = items.filter(i => confirm.auxIds.includes(i.id));
  if (tipsItem && aux.length) {
    const band = confirm.signBand;
    const tipsSign = tipsItem.score > band ? 1 : tipsItem.score < -band ? -1 : 0;
    const auxNet = aux.reduce((sum, i) => sum + i.score * i.weight, 0);
    const auxSign = auxNet > band ? 1 : auxNet < -band ? -1 : 0;
    if (tipsSign && auxSign && tipsSign === auxSign) net *= confirm.agreeBoost;
    else if (tipsSign && auxSign && tipsSign !== auxSign) net *= confirm.disagreeDamp;
  }
  return { items, net: Math.round(net * 10) / 10 };
}

function strengthFor(net) {
  if (net === null || Math.abs(net) < DIRECTION_THRESHOLD) return null;
  const magnitude = Math.abs(net);
  if (magnitude >= STRENGTH_STRONG) return 'strong';
  if (magnitude >= STRENGTH_MEDIUM) return 'medium';
  return 'weak';
}

function classifyGoldBias(net) {
  if (net === null) {
    return { bias: 'unavailable', label: 'UNAVAILABLE', strength: null, pill: 'bg-neutral', desc: 'Need real yields, USD, rates, inflation, or liquidity readings at this cutoff.' };
  }
  const strength = strengthFor(net);
  if (net >= DIRECTION_THRESHOLD) {
    const prefix = strength === 'weak' ? 'WEAK ' : strength === 'strong' ? 'STRONG ' : '';
    return { bias: 'bullish', label: `${prefix}BULLISH`, strength, pill: 'bg-bullish', desc: 'Falling real yields / softer rates and a softer dollar favor gold vs USD this month.' };
  }
  if (net <= -DIRECTION_THRESHOLD) {
    const prefix = strength === 'weak' ? 'WEAK ' : strength === 'strong' ? 'STRONG ' : '';
    return { bias: 'bearish', label: `${prefix}BEARISH`, strength, pill: 'bg-bearish', desc: 'Rising real yields / firmer rates or a firmer dollar weigh on gold vs USD this month.' };
  }
  return { bias: 'choppy', label: 'CHOPPY', strength: null, pill: 'bg-neutral', desc: 'Driver changes are mixed or small; no medium-conviction monthly tilt.' };
}

function goldBiasReason(items) {
  if (!items.length) return 'No scored drivers available.';
  const ranked = [...items].sort((a, b) => Math.abs(b.score) - Math.abs(a.score)).slice(0, 2);
  return ranked.map(item => {
    const tilt = item.score > 0.5 ? 'supports gold' : item.score < -0.5 ? 'pressures gold' : 'is near neutral';
    const move = item.change === null || item.change === undefined ? '' : ` · Δ ${item.change >= 0 ? '+' : ''}${number(item.change, 2)}`;
    return `${item.name} ${tilt} (${item.score >= 0 ? '+' : ''}${number(item.score, 1)}${move})`;
  }).join('; ') + '.';
}

function currentCalendarMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function shiftMonth(month, delta) {
  return shiftYearMonth(month, delta);
}

function vintageCutoff(month) {
  return shiftMonth(month, -1);
}

function pairAtVintage(id, vintage) {
  const s = DATA.series.find(x => x.id === id);
  if (!s) return { curr: null, prev: null };
  const vintagePts = Array.isArray(s.vintagePoints) ? s.vintagePoints.filter((p: any) => String(p[2] || p[0]).slice(0, 7) <= vintage) : [];
  const pts = vintagePts.length ? vintagePts : s.points.filter((p: any) => p[0].slice(0, 7) <= vintage);
  if (!pts.length) return { curr: null, prev: null };
  return { curr: pts[pts.length - 1][1], prev: pts.length > 1 ? pts[pts.length - 2][1] : null };
}

function tipsBenchmark() {
  const fb = DATA.foreignBenchmarks && DATA.foreignBenchmarks.tips10y;
  if (!fb || !Number.isFinite(fb.value)) return null;
  return { value: fb.value, date: fb.date || null, status: fb.status || 'benchmark' };
}

// Pair-board gold score: same driver model, with the dollar left out so XAUUSD can subtract the USD score once.
function goldSupportScore(readings, changes = {}) {
  const scored = scoreGoldDrivers({ ...readings, usd: null }, { ...changes, usd: null });
  const items = (scored.items || []).filter(item => item.id !== 'usd');
  return {
    items,
    net: scored.net,
    score: scored.net == null ? null : Math.round(scored.net * 100) / 10,
    partial: !items.some(item => item.id === 'tips'),
  };
}

function liveGoldSupport() {
  const vintage = vintageCutoff(currentCalendarMonth());
  const readings = {};
  const changes = {};
  GOLD_BIAS_DRIVERS.forEach(id => {
    const pair = pairAtVintage(id, vintage);
    readings[id] = pair.curr;
    changes[id] = pair.curr !== null && pair.prev !== null ? pair.curr - pair.prev : null;
  });
  if (readings.tips === null) {
    const tip = tipsBenchmark();
    if (tip) readings.tips = tip.value;
  }
  if (readings.fedfunds !== null) readings.fedfunds = readings.fedfunds + state.exoSpreadShift / BPS_PER_PERCENT;
  return { ...goldSupportScore(readings, changes), vintage };
}

function computeGoldMonthlyBias() {
  const targetMonth = currentCalendarMonth();
  const vintage = vintageCutoff(targetMonth);
  const observedReadings = {};
  const changes = {};
  GOLD_BIAS_DRIVERS.forEach(id => {
    const pair = pairAtVintage(id, vintage);
    observedReadings[id] = pair.curr;
    changes[id] = pair.curr !== null && pair.prev !== null ? pair.curr - pair.prev : null;
  });
  if (observedReadings.tips === null) {
    const tip = tipsBenchmark();
    if (tip) observedReadings.tips = tip.value;
  }
  if (observedReadings.fedfunds !== null) {
    observedReadings.fedfunds = observedReadings.fedfunds + state.exoSpreadShift / BPS_PER_PERCENT;
  }

  const forecast = service.forecast;
  let readings = observedReadings;
  let source = 'observed';
  let generatedAt = null;
  if (forecast && Array.isArray(forecast.predictions)) {
    const byId = Object.fromEntries(forecast.predictions.map(p => [p.id, p]));
    const predictedReadings = {};
    let used = 0;
    GOLD_BIAS_DRIVERS.forEach(id => {
      const p = byId[id];
      if (!p || typeof p.estimate !== 'number') {
        predictedReadings[id] = observedReadings[id];
        return;
      }
      predictedReadings[id] = id === 'fedfunds' ? p.estimate + state.exoSpreadShift / BPS_PER_PERCENT : p.estimate;
      used += 1;
    });
    if (used) {
      readings = predictedReadings;
      source = 'forecast';
      generatedAt = forecast.generatedAt;
    }
  }

  const scores = scoreGoldDrivers(readings, changes);
  const bias = classifyGoldBias(scores.net);
  return {
    ...bias,
    ...scores,
    month: targetMonth,
    vintage,
    source,
    generatedAt,
    freezeEligible: shouldFreezeBias({ ...bias, ...scores })
  };
}

async function freezeGoldBiasSnapshot(bias) {
  if (!shouldFreezeBias(bias)) return;
  const payload = {
    month: bias.month,
    bias: bias.bias,
    label: bias.label,
    net: bias.net,
    strength: bias.strength,
    vintage: bias.vintage,
    source: bias.source,
    frozenAt: new Date().toISOString(),
    items: bias.items.map(item => ({ id: item.id, name: item.name, value: item.value, change: item.change, score: item.score }))
  };
  try {
    if (window.electronAPI?.freezeGoldBias) {
      await window.electronAPI.freezeGoldBias(payload);
    } else if (service.connected && service.csrf) {
      await apiPost('/api/gold-bias/freeze', service.csrf, payload);
    }
  } catch (e) {}
}

export { scoreGoldDrivers, goldSupportScore, liveGoldSupport, GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, tipsBenchmark, };
