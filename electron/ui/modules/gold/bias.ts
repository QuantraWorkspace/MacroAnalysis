// @ts-nocheck
import { clamp, number } from '../core/format';
import { service, state } from '../core/state';
import { getLatestIndicatorPair } from '../macro/calculations';

const GOLD_BIAS_DRIVERS = ['tips', 'usd', 'fedfunds', 'treasury', 'cpi', 'core_cpi', 'm2'];

function scoreGoldDrivers(readings, changes = {}) {
  const hasTips = readings.tips !== null && readings.tips !== undefined;
  const hasUsd = readings.usd !== null && readings.usd !== undefined;
  const specs = [
    { id: 'tips', name: '10Y TIPS real yield', weight: 0.32, level: v => clamp((1.0 - v) * 3.0), change: d => clamp(-d * 8.0) },
    { id: 'usd', name: 'Broad USD index', weight: 0.28, level: v => clamp((120.0 - v) / 4.0), change: d => clamp(-d * 1.8) },
    { id: 'fedfunds', name: 'Fed Funds', weight: 0.12, level: v => clamp((2.25 - v) * 2.2), change: d => clamp(-d * 6.0) },
    { id: 'm2', name: 'M2 growth', weight: 0.12, level: v => clamp((v - 4.5) * 1.6), change: d => clamp(d * 2.0) },
    { id: 'treasury', name: '10-year Treasury', weight: hasTips ? 0.08 : 0.16, level: v => clamp((2.5 - v) * 2.4), change: d => clamp(-d * 5.0) },
    { id: 'cpi', name: 'CPI', weight: (hasTips || hasUsd) ? 0.04 : 0.12, level: v => clamp((v - 2.0) * 1.5), change: d => clamp(d * 3.0) },
    { id: 'core_cpi', name: 'Core CPI', weight: (hasTips || hasUsd) ? 0.04 : 0.12, level: v => clamp((v - 2.0) * 1.5), change: d => clamp(d * 3.0) }
  ];
  const items = specs.filter(s => readings[s.id] !== null && readings[s.id] !== undefined).map(s => {
    const level = s.level(readings[s.id]);
    const delta = changes[s.id];
    const score = delta === null || delta === undefined ? level : (0.45 * level + 0.55 * s.change(delta));
    return { id: s.id, name: s.name, value: readings[s.id], change: delta ?? null, score, weight: s.weight };
  });
  if (!items.length) return { items: [], net: null };
  const weightSum = items.reduce((sum, item) => sum + item.weight, 0);
  const net = items.reduce((sum, item) => sum + item.score * (item.weight / weightSum), 0);
  return { items, net: Math.round(net * 10) / 10 };
}

function classifyGoldBias(net) {
  if (net === null) return { bias: 'unavailable', label: 'UNAVAILABLE', pill: 'bg-neutral', desc: 'Need real yields, USD, rates, inflation, or liquidity readings at this cutoff.' };
  if (net >= 1.5) return { bias: 'bullish', label: 'BULLISH', pill: 'bg-bullish', desc: 'Falling real yields / softer dollar and supportive liquidity favor gold vs USD this month.' };
  if (net <= -1.5) return { bias: 'bearish', label: 'BEARISH', pill: 'bg-bearish', desc: 'Rising real yields / firmer dollar or tighter conditions weigh on gold vs USD this month.' };
  return { bias: 'choppy', label: 'CHOPPY', pill: 'bg-neutral', desc: 'Gold drivers are mixed; expect range-bound / two-way conditions rather than a clean trend.' };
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

function tipsBenchmark() {
  const fb = DATA.foreignBenchmarks && DATA.foreignBenchmarks.tips10y;
  if (!fb || !Number.isFinite(fb.value)) return null;
  return { value: fb.value, date: fb.date || null, status: fb.status || 'benchmark' };
}

function computeGoldMonthlyBias() {
  const targetMonth = currentCalendarMonth();
  const observedReadings = {};
  const changes = {};
  GOLD_BIAS_DRIVERS.forEach(id => {
    const pair = getLatestIndicatorPair(id);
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
    source,
    generatedAt
  };
}

async function freezeGoldBiasSnapshot(bias) {
  if (!bias || bias.bias === 'unavailable' || bias.net === null) return;
  const payload = {
    month: bias.month,
    bias: bias.bias,
    label: bias.label,
    net: bias.net,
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

export { GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, freezeGoldBiasSnapshot, goldBiasReason, tipsBenchmark };
