import { every } from '../../core/timers';
// Alert center: runs the rules on refresh and on a timer, keeps a local history with an unread
// badge, sends native notifications (Electron) outside quiet hours, and stores settings locally.
import { $ } from '../../core/dom';
import { escape } from '../../core/format';
import { calendarState } from '../calendar/state';
import { computeMacroCalculations } from '../macro/calculations';
import { liveGoldBias } from '../gold/live';
import { fxAlertInput } from '../fx/view';
import { DEFAULT_SETTINGS, dedupe, evaluateAlerts, inQuietHours } from './rules';
import { INTERVALS_MS } from '../../core/config';

const KEY = 'macroTerminal.alerts.v1';
const MAX_HISTORY = 200;
const MAX_SEEN = 2000;
const CHECK_MS = INTERVALS_MS.alertCheck;

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    return {
      settings: { ...DEFAULT_SETTINGS, ...(raw.settings || {}), enabled: { ...DEFAULT_SETTINGS.enabled, ...(raw.settings?.enabled || {}) }, quietHours: { ...DEFAULT_SETTINGS.quietHours, ...(raw.settings?.quietHours || {}) } },
      history: Array.isArray(raw.history) ? raw.history : [],
      seen: Array.isArray(raw.seen) ? raw.seen : [],
      memory: raw.memory || {},
    };
  } catch { return { settings: { ...DEFAULT_SETTINGS }, history: [], seen: [], memory: {} }; }
}
let store = load();
const save = () => { try { localStorage.setItem(KEY, JSON.stringify({ ...store, seen: store.seen.slice(-MAX_SEEN) })); } catch {} };

function notifyNative(alert: any) {
  if (!store.settings.native || inQuietHours(new Date(), store.settings.quietHours)) return;
  if (window.electronAPI?.notify) { window.electronAPI.notify({ id: alert.id, title: alert.title, body: alert.body }).catch(() => {}); return; }
  if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    try { new Notification(alert.title, { body: alert.body }); } catch {}
  }
}

function gatherInput() {
  let usd = null, gold = null;
  try { const c = computeMacroCalculations(); usd = { score: c.indicators.length ? c.netScore : null, stance: c.stance }; } catch {}
  try { const g = liveGoldBias(); gold = { bias: g.bias === 'unavailable' ? 'unavailable' : `v2:${g.bias}`, label: `${g.label} (gold bias v2)` }; } catch {}
  return { now: new Date(), events: calendarState.data?.events || [], usd, gold,
    market: DATA.marketContext || [], series: DATA.series || [], ...fxAlertInput() };
}

export function runAlertCheck() {
  const { alerts, memory } = evaluateAlerts(gatherInput(), store.memory, store.settings);
  store.memory = memory;
  const seen = new Set<string>(store.seen);
  const fresh = dedupe(alerts, seen);
  store.seen = [...seen];
  if (fresh.length) {
    store.history = [...fresh.map(a => ({ ...a, read: false })), ...store.history].slice(0, MAX_HISTORY);
    fresh.slice(0, 3).forEach(notifyNative);
  }
  save();
  renderAlerts();
  return fresh;
}

function unread() { return store.history.filter((a: any) => !a.read).length; }

function renderAlerts() {
  const badge = $('alerts-badge');
  if (badge) { const n = unread(); badge.textContent = n > 99 ? '99+' : String(n); badge.hidden = !n; }
  const list = $('alerts-list');
  if (!list) return;
  list.innerHTML = store.history.length
    ? store.history.map((a: any) => `<li class="alert-item" data-type="${escape(a.type)}" data-severity="${escape(a.severity)}" data-read="${a.read ? '1' : '0'}">
        <div class="alert-head"><strong>${escape(a.title)}</strong><time>${escape(new Date(a.at).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }))}</time></div>
        <p>${escape(a.body)}</p></li>`).join('')
    : '<li class="alert-empty">No alerts yet. Checks run on refresh and every 5 minutes while the app is open.</li>';
  const s = store.settings;
  const set = (id: any, v: any) => { const el = $(id); if (el) { if (el.type === 'checkbox') el.checked = v; else el.value = v; } };
  Object.keys(s.enabled).forEach(k => set(`alert-on-${k}`, s.enabled[k]));
  set('alert-z', s.zThreshold); set('alert-pct-high', s.pctHigh); set('alert-pct-low', s.pctLow);
  set('alert-native', s.native); set('alert-quiet', s.quietHours.enabled); set('alert-quiet-start', s.quietHours.start); set('alert-quiet-end', s.quietHours.end);
}

function readSettings() {
  const v = (id: any) => $(id);
  const s = store.settings;
  Object.keys(s.enabled).forEach(k => { if (v(`alert-on-${k}`)) s.enabled[k] = v(`alert-on-${k}`).checked; });
  const num = (id: any, fallback: any, lo: any, hi: any) => { const n = Number(v(id)?.value); return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback; };
  s.zThreshold = num('alert-z', 2, 0.5, 5); s.pctHigh = num('alert-pct-high', 95, 50, 100); s.pctLow = num('alert-pct-low', 5, 0, 50);
  s.native = v('alert-native')?.checked ?? true;
  s.quietHours = { enabled: v('alert-quiet')?.checked ?? false, start: v('alert-quiet-start')?.value || '22:00', end: v('alert-quiet-end')?.value || '07:00' };
  save();
}

function openAlerts(open = true) {
  const panel = $('alerts-panel');
  if (!panel) return;
  panel.hidden = !open;
  $('alerts-btn')?.setAttribute('aria-expanded', String(open));
  if (open) { renderAlerts(); setTimeout(() => { store.history.forEach((a: any) => { a.read = true; }); save(); renderAlerts(); }, 1500); }
}

export function initAlerts() {
  if (!$('alerts-btn')) return;
  $('alerts-btn').addEventListener('click', () => openAlerts($('alerts-panel').hidden));
  $('alerts-close')?.addEventListener('click', () => openAlerts(false));
  $('alerts-clear')?.addEventListener('click', () => { store.history = []; save(); renderAlerts(); });
  $('alerts-check')?.addEventListener('click', () => runAlertCheck());
  $('alerts-settings')?.addEventListener('change', readSettings);
  if (typeof Notification !== 'undefined' && !window.electronAPI && Notification.permission === 'default') {
    $('alerts-native')?.addEventListener('change', () => Notification.requestPermission());
  }
  window.electronAPI?.onAlertClicked?.(() => openAlerts(true));
  renderAlerts();
  setTimeout(runAlertCheck, 4000);
  every(runAlertCheck, CHECK_MS);
}
