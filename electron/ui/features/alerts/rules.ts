// Pure alert rules: no DOM, no storage. Tested by scripts/verify_alerts.ts.
import { daysUntil } from '../fx/pairs';

export type AlertType = 'release' | 'usdScore' | 'goldBias' | 'market' | 'overdue' | 'cbMeeting' | 'pairFlip';

export interface Alert { id: string; type: AlertType; title: string; body: string; severity: 'info' | 'warning'; at: string; }

export interface AlertSettings {
  enabled: Record<AlertType, boolean>;
  zThreshold: number;
  pctHigh: number;
  pctLow: number;
  releaseWindowHours: number;
  cbMeetingDays: number;
  native: boolean;
  quietHours: { enabled: boolean; start: string; end: string };
}

export const DEFAULT_SETTINGS: AlertSettings = {
  enabled: { release: true, usdScore: true, goldBias: true, market: true, overdue: true, cbMeeting: true, pairFlip: true },
  zThreshold: 2, pctHigh: 95, pctLow: 5, releaseWindowHours: 6, cbMeetingDays: 2, native: true,
  quietHours: { enabled: false, start: '22:00', end: '07:00' },
};

export interface AlertInput {
  now: Date;
  events?: any[];
  usd?: { score: number | null; stance: string | null } | null;
  gold?: { bias: string | null; label?: string | null } | null;
  market?: any[];
  series?: any[];
  pairs?: { pair: string; score: number | null }[];
  banks?: { bank: string; currency: string; nextMeeting: string | null }[];
}

export interface AlertMemory { usdStance?: string | null; usdSign?: number | null; goldBias?: string | null; pairSigns?: Record<string, number>; }

function minutes(hhmm: string) {
  const [h, m] = String(hhmm || '0:0').split(':').map(Number);
  return ((h || 0) * 60 + (m || 0)) % 1440;
}

// Quiet hours suppress native notifications only; alerts are still logged in the alert center.
export function inQuietHours(now: Date, quiet: AlertSettings['quietHours']) {
  if (!quiet?.enabled) return false;
  const t = now.getHours() * 60 + now.getMinutes();
  const start = minutes(quiet.start), end = minutes(quiet.end);
  return start <= end ? t >= start && t < end : t >= start || t < end;
}

const sign = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? null : v > 0 ? 1 : v < 0 ? -1 : 0);

export function evaluateAlerts(input: AlertInput, memory: AlertMemory, settings: AlertSettings = DEFAULT_SETTINGS) {
  const at = input.now.toISOString();
  const alerts: Alert[] = [];
  const on = settings.enabled;
  if (on.release) {
    const windowMs = settings.releaseWindowHours * 3600000;
    for (const ev of input.events || []) {
      const actual = String(ev.actual ?? '').trim();
      const when = Date.parse(ev.date);
      if (ev.currency !== 'USD' || ev.impact !== 'High' || !actual || !Number.isFinite(when)) continue;
      if (when > input.now.getTime() || input.now.getTime() - when > windowMs) continue;
      const parts = [`Actual ${actual}`];
      if (String(ev.consensus || '').trim()) parts.push(`forecast ${ev.consensus}`);
      if (String(ev.previous || '').trim()) parts.push(`previous ${ev.previous}`);
      alerts.push({ id: `release:${ev.id}`, type: 'release', severity: 'info', at,
        title: `${ev.title} released`, body: parts.join(' · ') });
    }
  }
  const next: AlertMemory = { ...memory };
  if (input.usd && input.usd.score != null) {
    const s = sign(input.usd.score);
    if (on.usdScore && memory.usdStance && memory.usdStance !== input.usd.stance) {
      const flipped = memory.usdSign != null && s != null && s !== memory.usdSign && s !== 0 && memory.usdSign !== 0;
      alerts.push({ id: `usd:${memory.usdStance}->${input.usd.stance}:${at.slice(0, 10)}`, type: 'usdScore', severity: flipped ? 'warning' : 'info', at,
        title: flipped ? 'USD score changed sign' : 'USD stance changed',
        body: `${memory.usdStance} → ${input.usd.stance} · score ${input.usd.score.toFixed(1)} / 100` });
    }
    next.usdStance = input.usd.stance;
    next.usdSign = s;
  }
  if (input.gold && input.gold.bias && input.gold.bias !== 'unavailable') {
    // Flips are only compared within one model: the v1 -> v2 switch itself is not a market signal.
    const model = (b: any) => (String(b).startsWith('v2:') ? 'v2' : 'v1');
    if (on.goldBias && memory.goldBias && memory.goldBias !== input.gold.bias && model(memory.goldBias) === model(input.gold.bias)) {
      const plain = (b: any) => (model(b) === 'v2' ? String(b).slice(3).toUpperCase() : String(b));
      alerts.push({ id: `gold:${memory.goldBias}->${input.gold.bias}:${at.slice(0, 10)}`, type: 'goldBias', severity: 'warning', at,
        title: model(input.gold.bias) === 'v2' ? 'Gold bias v2 changed' : 'Gold bias changed', body: `${plain(memory.goldBias)} → ${input.gold.label || plain(input.gold.bias)}` });
    }
    next.goldBias = input.gold.bias;
  }
  if (on.market) {
    for (const m of input.market || []) {
      if (m.status === 'refresh_failed' || m.value == null) continue;
      const reasons = [];
      if (m.zscore != null && Math.abs(m.zscore) >= settings.zThreshold) reasons.push(`z ${m.zscore > 0 ? '+' : ''}${m.zscore}`);
      if (m.percentile != null && m.percentile >= settings.pctHigh) reasons.push(`${m.percentile}th percentile`);
      if (m.percentile != null && m.percentile <= settings.pctLow) reasons.push(`${m.percentile}th percentile`);
      if (!reasons.length) continue;
      alerts.push({ id: `market:${m.id}:${m.date}`, type: 'market', severity: 'warning', at,
        title: `${m.name} at an extreme`, body: `${m.value} on ${m.date} · ${reasons.join(' · ')} (${m.lookback || '5y'} lookback)` });
    }
  }
  if (on.overdue) {
    for (const s of input.series || []) {
      if (s.release?.state !== 'overdue') continue;
      alerts.push({ id: `overdue:${s.id}:${s.release.nextReference}`, type: 'overdue', severity: 'warning', at,
        title: s.release.manual ? `${s.name}: manual update overdue` : `${s.name}: new release expected`,
        body: `${s.release.nextReference.slice(0, 7)} data expected around ${s.release.expectedRelease}${s.release.manual ? ' · update data/ism_verified.json from the official report' : ' · run Refresh'}` });
    }
  }
  if (on.cbMeeting) {
    for (const b of input.banks || []) {
      if (!b.nextMeeting) continue;
      const days = daysUntil(b.nextMeeting, input.now);
      if (days < 0 || days > (settings.cbMeetingDays ?? 2)) continue;
      alerts.push({ id: `cb:${b.bank}:${b.nextMeeting}`, type: 'cbMeeting', severity: 'info', at,
        title: `${b.bank} decision ${days === 0 ? 'today' : days === 1 ? 'tomorrow' : `in ${days} days`}`,
        body: `${b.bank} (${b.currency}) policy decision on ${b.nextMeeting} · from the official calendar` });
    }
  }
  if (input.pairs) {
    const signs: Record<string, number> = { ...(memory.pairSigns || {}) };
    for (const p of input.pairs) {
      const s = sign(p.score);
      if (s == null || s === 0) continue;
      const before = memory.pairSigns?.[p.pair];
      if (on.pairFlip && before != null && before !== s) {
        alerts.push({ id: `pair:${p.pair}:${s}:${at.slice(0, 10)}`, type: 'pairFlip', severity: 'warning', at,
          title: `${p.pair} macro score flipped`, body: `Now ${s > 0 ? p.pair.slice(0, 3) : p.pair.slice(3)} favoured · score ${p.score! > 0 ? '+' : ''}${p.score!.toFixed(1)}` });
      }
      signs[p.pair] = s;
    }
    next.pairSigns = signs;
  }
  return { alerts, memory: next };
}

// Drop alerts already raised (by id) so the same alert never repeats.
export function dedupe(alerts: Alert[], seen: Set<string>) {
  const fresh: Alert[] = [];
  for (const a of alerts) {
    if (seen.has(a.id)) continue;
    seen.add(a.id);
    fresh.push(a);
  }
  return fresh;
}
