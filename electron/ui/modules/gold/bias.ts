// @ts-nocheck
import { clamp, number } from '../core/format';
import { service, state } from '../core/state';

const GOLD_BIAS_DRIVERS = ['tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2'];
const DIRECTION_THRESHOLD = 2.0;
const STRENGTH_MEDIUM = 2.8;
const STRENGTH_STRONG = 4.0;
const FREEZE_MIN_STRENGTH = 'medium';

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
  const specs = [
    { id: 'tips', name: '10Y TIPS real yield', weight: 0.40, level: v => clamp((0.5 - v) * 1.2), change: d => clamp(-d * 10.0) },
    { id: 'fedfunds', name: 'Fed Funds', weight: 0.25, level: v => clamp((2.25 - v) * 0.8), change: d => clamp(-d * 8.0) },
    { id: 'treasury', name: '10-year Treasury', weight: hasTips ? 0.15 : 0.22, level: v => clamp((2.5 - v) * 0.8), change: d => clamp(-d * 5.0) },
    { id: 'usd', name: 'Broad USD index', weight: 0.12, level: v => clamp((120.0 - v) / 8.0), change: d => clamp(-d * 1.5) },
    { id: 'm2', name: 'M2 growth', weight: 0.08, level: v => clamp((v - 4.5) * 0.8), change: d => clamp(d * 1.5) },
    { id: 'cpi', name: 'CPI', weight: (hasTips || hasUsd) ? 0 : 0.08, level: v => clamp((v - 2.0) * 0.8), change: d => clamp(d * 1.5) },
    { id: 'core_cpi', name: 'Core CPI', weight: (hasTips || hasUsd) ? 0 : 0.08, level: v => clamp((v - 2.0) * 0.8), change: d => clamp(d * 1.5) }
  ];
  const items = specs.filter(s => s.weight > 0 && readings[s.id] !== null && readings[s.id] !== undefined).map(s => {
    const level = s.level(readings[s.id]);
    const delta = changes[s.id];
    const score = delta === null || delta === undefined ? level : (0.20 * level + 0.80 * s.change(delta));
    return { id: s.id, name: s.name, value: readings[s.id], change: delta ?? null, score, weight: s.weight };
  });
  if (!items.length) return { items: [], net: null };
  const weightSum = items.reduce((sum, item) => sum + item.weight, 0);
  let net = items.reduce((sum, item) => sum + item.score * (item.weight / weightSum), 0);

  const tipsItem = items.find(i => i.id === 'tips' && i.change !== null && i.change !== undefined);
  const aux = items.filter(i => ['fedfunds', 'treasury', 'usd'].includes(i.id));
  if (tipsItem && aux.length) {
    const tipsSign = tipsItem.score > 0.15 ? 1 : tipsItem.score < -0.15 ? -1 : 0;
    const auxNet = aux.reduce((sum, i) => sum + i.score * i.weight, 0);
    const auxSign = auxNet > 0.15 ? 1 : auxNet < -0.15 ? -1 : 0;
    if (tipsSign && auxSign && tipsSign === auxSign) net *= 1.15;
    else if (tipsSign && auxSign && tipsSign !== auxSign) net *= 0.70;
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
  const year = Number(month.slice(0, 4));
  const mon = Number(month.slice(5, 7));
  const index = year * 12 + mon - 1 + delta;
  const y = Math.floor(index / 12);
  const m = (index % 12) + 1;
  return `${y}-${String(m).padStart(2, '0')}`;
}

function vintageCutoff(month) {
  return shiftMonth(month, -1);
}

function pairAtVintage(id, vintage) {
  const s = DATA.series.find(x => x.id === id);
  if (!s) return { curr: null, prev: null };
  const pts = s.points.filter(p => p[0].slice(0, 7) <= vintage);
  if (!pts.length) return { curr: null, prev: null };
  return { curr: pts[pts.length - 1][1], prev: pts.length > 1 ? pts[pts.length - 2][1] : null };
}

function tipsBenchmark() {
  const fb = DATA.foreignBenchmarks && DATA.foreignBenchmarks.tips10y;
  if (!fb || !Number.isFinite(fb.value)) return null;
  return { value: fb.value, date: fb.date || null, status: fb.status || 'benchmark' };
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
    observedReadings.fedfunds = observedReadings.fedfunds + state.exoSpreadShift / 100;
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
      predictedReadings[id] = id === 'fedfunds' ? p.estimate + state.exoSpreadShift / 100 : p.estimate;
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
      await fetch('/api/gold-bias/freeze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Macro-Token': service.csrf },
        body: JSON.stringify(payload)
      });
    }
  } catch (e) {}
}

export { GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, freezeGoldBiasSnapshot, goldBiasReason, tipsBenchmark, vintageCutoff, shouldFreezeBias };
