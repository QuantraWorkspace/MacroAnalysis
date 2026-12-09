// The single live gold bias for the whole app: v2 (chosen by the ship rule in scripts/gold_bias_v2.py).
// v1 (driver score in ./bias.ts) is kept only for comparison in Risk & models and as labelled Accuracy history.
import { runFeed } from '../../data/feed';
import { service } from '../../core/state';
import { computeGoldMonthlyBias } from './bias';
import { apiPost } from '../../data/api';

const V2_RULE_LABEL = {
  TREND_or_RYUSD_LF: 'Trend or falling real yield & dollar',
  MOM_LF: '12-month momentum',
  V2_COMPOSITE_LS: 'Driver composite'
};

let payload: any = null, note: any = null, loading: any = null;
const listeners = new Set<any>();

export function onGoldLive(fn: any) { listeners.add(fn); return () => listeners.delete(fn); }

export async function loadGoldLive(force = false) {
  if (loading && !force) return loading;
  loading = (async () => {
    try {
      const r = await runFeed('gold-bias-v2', force ? ['--refresh'] : [], undefined, {
        cacheKey: 'gold-bias-v2',
        onCached: c => { payload = c.data || null; note = c.note || null; listeners.forEach(fn => { try { fn(); } catch {} }); },
      });
      payload = r.data || null; note = r.note || null;
    } catch (e: any) { payload = null; note = String(e?.message || e); }
    listeners.forEach(fn => { try { fn(); } catch {} });
    return payload;
  })();
  return loading;
}

export function goldLivePayload() { return payload; }

// Same shape the old consumers read (bias, label, pill, desc, strength, net, month), plus model/reason/pos.
export function liveGoldBias() {
  const d = payload;
  if (!d?.available || d.decision?.live !== 'v2') {
    if (d?.available && d.decision?.live === 'v1') return { ...computeGoldMonthlyBias(), model: 'v1' };
    return { model: 'v2', bias: 'unavailable', label: 'UNAVAILABLE', pill: 'bg-neutral', pos: null, strength: null, net: null, month: null,
      desc: d?.reason || note || 'Gold bias v2 is loading.', reason: '', rule: null };
  }
  const rule = d.decision.v2Model, c = d.current?.[rule] || {};
  if (c.pos == null) return { model: 'v2', rule, bias: 'unavailable', label: 'UNAVAILABLE', pill: 'bg-neutral', pos: null, strength: null, net: null,
    month: d.month, desc: 'Not enough point-in-time data for this month.', reason: c.reason || '' };
  const long = c.pos === 1;
  return {
    model: 'v2', rule, ruleLabel: (V2_RULE_LABEL as Record<string, any>)[rule] || rule, pos: c.pos, month: d.month, asOf: c.asOf,
    bias: long ? 'long' : 'cash', label: long ? 'LONG' : 'CASH', pill: long ? 'bg-bullish' : 'bg-neutral',
    strength: null, net: null, reason: c.reason || '',
    desc: long ? 'Long gold for the month (v2 rule triggered).' : 'Stay in cash this month: no long signal (v2 never shorts).',
    stats: d.models?.[rule], decision: d.decision
  };
}

export async function freezeLiveGoldBias() {
  const b = liveGoldBias();
  if (b.model !== 'v2' || b.pos == null) return;
  const body = { model: 'v2', month: b.month };          // the server freezes from its own v2 payload
  try {
    if (window.electronAPI?.freezeGoldBias) await window.electronAPI.freezeGoldBias(body);
    else if (service.connected && service.csrf) {
      await apiPost('/api/gold-bias/freeze', service.csrf, body);
    }
  } catch {}
}
