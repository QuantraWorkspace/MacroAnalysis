// @ts-nocheck
// Event-day view: schedule in Phnom Penh and New York time, forecast / previous, how gold and the
// USD moved on past release days of the same event, and what a hot or cold print would do to the
// USD score and gold bias, computed by re-running the app's own scoring code.
import { $ } from '../../core/dom';
import { isResearchTerminalOpen } from '../../components/research-terminal';
import { isSourcePopupOpen } from '../../components/source-popup';
import { escape, number } from '../../core/format';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from '../../data/offline';
import { currencyMark } from './flags';
import { calendarState } from './state';
import { computeMacroCalculations } from '../macro/calculations';
import { computeGoldMonthlyBias } from '../gold/bias';
import { TIMEOUTS_MS } from '../../core/config';
import { apiJson } from '../../data/api';

const KINDS = [
  ['nfp', /non-?farm (employment change|payrolls)/i], ['core_pce', /core pce/i], ['cpi', /\bcpi\b/i],
  ['fomc', /fomc statement|federal funds rate/i], ['gdp', /\bgdp\b/i], ['ism_services', /ism services/i],
  ['ism', /ism manufacturing/i], ['retail', /retail sales/i], ['claims', /unemployment claims|jobless claims/i],
];
// Which scored series a print feeds into (see features/macro/calculations.ts and features/gold/bias.ts).
const SCORED = { nfp: 'jobs', cpi: 'cpi', core_cpi: 'core_cpi', gdp: 'gdp', ism: 'ism', ism_services: 'services', fomc: 'fedfunds' };
const NOT_SCORED = {
  core_pce: 'Core PCE is not an input to the USD score or the gold bias in this app.',
  retail: 'Retail sales are not an input to the USD score or the gold bias in this app.',
  claims: 'Jobless claims are not an input to the USD score or the gold bias (see Market context for the weekly series).',
};

export function eventKind(title) {
  return KINDS.find(([, re]) => re.test(title || ''))?.[0] || null;
}

let reactions = null;
let reactionsNote = '';
let reactionsRequest = null;

async function loadReactions() {
  if (reactions) return reactions;
  if (reactionsRequest) return reactionsRequest;
  reactionsRequest = (async () => {
    try {
      const result = window.electronAPI?.getEventReactions
        ? await withTimeout(window.electronAPI.getEventReactions(), TIMEOUTS_MS.eventReactions, 'Event history timed out.')
        : await withTimeout(apiJson('/api/event-reactions'), TIMEOUTS_MS.eventReactions, 'Event history timed out.');
      if (result?.error || !result?.kinds) throw new Error(result?.error || 'Event history unavailable.');
      reactions = result;
      reactionsNote = result.offline ? offlineText(result.cachedAt, result.offlineReason) : '';
      if (!result.offline) saveLastGood('event-reactions', result);
    } catch (err) {
      const cached = loadLastGood('event-reactions');
      reactions = cached?.data || null;
      reactionsNote = cached ? offlineText(cached.savedAt, err.message) : `Event history unavailable · ${err.message}`;
    } finally { reactionsRequest = null; }
    return reactions;
  })();
  return reactionsRequest;
}

function simulate(seriesId, direction) {
  const s = DATA.series.find(x => x.id === seriesId);
  if (!s || s.points.length < 6) return null;
  const values = s.points.map(p => p[1]);
  const diffs = values.slice(1).map((v, i) => v - values[i]).slice(-24);
  const mean = diffs.reduce((a, b) => a + b, 0) / diffs.length;
  const sd = Math.sqrt(diffs.reduce((a, b) => a + (b - mean) ** 2, 0) / diffs.length) || Math.abs(values.at(-1)) * 0.01 || 0.1;
  const last = s.points[s.points.length - 1];
  const original = last[1];
  const base = { usd: computeMacroCalculations(), gold: computeGoldMonthlyBias() };
  try {
    last[1] = original + direction * sd;
    const usd = computeMacroCalculations();
    const gold = computeGoldMonthlyBias();
    return { shock: direction * sd, unit: s.unit, name: s.name,
      usdDelta: usd.netScore - base.usd.netScore, usdStance: usd.stance, baseStance: base.usd.stance,
      goldDelta: (gold.net ?? 0) - (base.gold.net ?? 0), goldBias: `v1 driver score ${gold.label}`, baseGold: base.gold.label };
  } finally { last[1] = original; }
}

function impactNote(kind, title) {
  if (NOT_SCORED[kind]) return `<p>${escape(NOT_SCORED[kind])}</p>`;
  const id = kind === 'cpi' && /core/i.test(title) ? 'core_cpi' : SCORED[kind];
  if (!id) return '<p>No scored input is mapped to this event.</p>';
  const rows = [['Hot', 1], ['Cold', -1]].map(([label, dir]) => {
    const r = simulate(id, dir);
    if (!r) return '';
    const usd = Math.abs(r.usdDelta) < 0.05 ? 'no change' : `${r.usdDelta > 0 ? '+' : ''}${number(r.usdDelta, 1)} pts → ${escape(r.usdStance)}`;
    const gold = Math.abs(r.goldDelta) < 0.05 ? 'no change at the current month-start vintage' : `${r.goldDelta > 0 ? '+' : ''}${number(r.goldDelta, 1)} → ${escape(r.goldBias)}`;
    return `<tr><th scope="row">${label} (${r.shock > 0 ? '+' : ''}${number(r.shock, 2)} ${escape(r.unit || '')})</th><td>${usd}</td><td>${gold}</td></tr>`;
  }).join('');
  return `<p>Re-runs the app's own scoring with the latest ${escape(DATA.series.find(x => x.id === id)?.name || id)} reading moved by one standard deviation of its recent monthly changes. The new print updates the next data point; this approximates its effect.</p>
    <table class="ed-table"><thead><tr><th>Print</th><th>USD score</th><th>Gold v1 driver score</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function pct(v, d = 2) { return v == null ? '—' : `${number(v, d)}%`; }

function reactionTable(k) {
  if (!k || !k.dates) return '<p class="accuracy-note">No past release dates available for this event yet. Released events seen by the calendar are recorded from now on, so this fills in over time.</p>';
  const row = (name, r, hotLabel) => `<tr><th scope="row">${name}</th><td>${r.n}</td><td>${pct(r.avgAbsMove)}</td><td>${pct(r.baselineAvgAbsMove)}</td><td>${r.upShare == null ? '—' : `${number(r.upShare * 100, 0)}%`}</td><td>${r.surpriseN ? `${number(r.surpriseHitRate * 100, 0)}% (n=${r.surpriseN})${r.surpriseN < 20 ? ' · small sample' : ''}` : '—'}</td></tr>`;
  const source = { rule: 'Dates from a schedule rule', observed: 'Dates observed by this app', 'rule+observed': 'Rule dates plus observed releases' }[k.dateSource] || '';
  return `<table class="ed-table"><thead><tr><th></th><th>Days</th><th>Avg |move|</th><th>All-day avg</th><th>Up days</th><th>Moved with surprise</th></tr></thead><tbody>
    ${row('Gold (XAU/USD)', k.gold)}${row('USD (broad index)', k.usd)}</tbody></table>
    <p class="accuracy-note">${escape(source)}${k.rule ? ` · ${escape(k.rule)}` : ''} · last: ${escape((k.lastDates || []).slice(-3).join(', '))}. "Moved with surprise" means USD up / gold down on a hot print (reversed for claims) and needs recorded actual vs forecast.</p>`;
}

function times(iso, timeKnown) {
  if (!timeKnown) return 'Time tentative';
  const d = new Date(iso);
  const f = tz => new Intl.DateTimeFormat('en-US', { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: tz }).format(d);
  return `${f('Asia/Phnom_Penh')} Phnom Penh · ${f('America/New_York')} New York`;
}

export async function openEventDay(eventId) {
  const ev = (calendarState.data?.events || []).find(e => e.id === eventId);
  const modal = $('event-day-modal');
  if (!ev || !modal) return;
  const kind = eventKind(ev.title);
  $('event-day-title').textContent = ev.title;
  const head = `<div class="ed-meta"><span class="impact-badge-${ev.impact === 'High' ? 'high' : 'med'}">${escape(ev.impact || '')}</span> ${currencyMark(ev.currency || 'USD')} · ${escape(times(ev.date, ev.timeKnown))}</div>
    <div class="ed-figures"><div><span>Forecast</span><strong>${escape(ev.consensus || '—')}</strong></div><div><span>Previous</span><strong>${escape(ev.previous || '—')}</strong></div><div><span>Actual</span><strong>${escape(ev.actual || 'Pending')}</strong></div></div>`;
  const body = $('event-day-body');
  body.innerHTML = `${head}<section><h3>If it prints hot or cold</h3>${kind ? impactNote(kind, ev.title) : '<p>This event type is not mapped to a scored input.</p>'}</section><section><h3>Live reaction tape</h3><div id="event-day-tape"><p class="accuracy-note">Loading gold, dollar, and yield moves…</p></div></section><section><h3>Past release-day reactions</h3><div id="event-day-reactions"><p class="accuracy-note">Loading history…</p></div></section>`;
  modal.classList.add('open');
  modal.setAttribute('aria-hidden', 'false');
  $('close-event-day')?.focus();
  const tapeTarget = $('event-day-tape');
  try {
    const tape = await apiJson('/api/release-tape');
    if (tapeTarget) tapeTarget.innerHTML = tapeTable(tape?.events?.[eventId], tape?.note, tape?.warning);
  } catch (err) {
    if (tapeTarget) tapeTarget.innerHTML = `<p class="accuracy-note">Reaction tape unavailable · ${escape(err.message || 'feed error')}</p>`;
  }
  const data = await loadReactions();
  const target = $('event-day-reactions');
  if (!target) return;
  target.innerHTML = `${reactionsNote ? `<p class="offline-banner">${escape(reactionsNote)}</p>` : ''}${kind && data ? reactionTable(data.kinds?.[kind]) : '<p class="accuracy-note">No history for this event type.</p>'}${data?.note ? `<p class="accuracy-note">${escape(data.note)}</p>` : ''}`;
}

function tapeMove(row, window) {
  const pct = row?.[window]?.pct;
  return pct == null ? '—' : `${pct > 0 ? '+' : ''}${number(pct, 2)}%`;
}

function tapeTable(row, note, warning) {
  if (!row) return '<p class="accuracy-note">No post-release candles for this event yet. The tape fills in after the scheduled time.</p>';
  const line = (name, series) => `<tr><th scope="row">${name}</th><td>${tapeMove(series, '1m')}</td><td>${tapeMove(series, '5m')}</td><td>${tapeMove(series, '15m')}</td><td>${tapeMove(series, '60m')}</td></tr>`;
  return `${warning ? `<p class="offline-banner">${escape(warning)}</p>` : ''}<table class="ed-table"><thead><tr><th></th><th>1m</th><th>5m</th><th>15m</th><th>60m</th></tr></thead><tbody>
    ${line('Gold (XAU/USD)', row.gold)}${line('Dollar (DXY)', row.usd)}${line('US 10-year yield', row.yield)}</tbody></table>
    <p class="accuracy-note">${escape(note || 'Indicative post-release moves.')}</p>`;
}

function closeEventDay() {
  const modal = $('event-day-modal');
  if (!modal) return;
  modal.classList.remove('open');
  modal.setAttribute('aria-hidden', 'true');
}

export function nextBigEvent(events, now = Date.now()) {
  return (events || []).filter(e => e.currency === 'USD' && e.impact === 'High' && eventKind(e.title) && Date.parse(e.date) > now)
    .sort((a, b) => Date.parse(a.date) - Date.parse(b.date))[0] || null;
}

export function renderNextEventCard() {
  const root = $('next-event-content');
  if (!root) return;
  const ev = nextBigEvent(calendarState.data?.events);
  if (!ev) {
    root.innerHTML = `<p class="accuracy-note">${calendarState.data?.error ? 'Calendar offline; no cached schedule yet.' : 'No upcoming high-impact US event in the current calendar week.'}</p>`;
    return;
  }
  root.innerHTML = `<div class="ne-row"><div><strong class="ne-title">${escape(ev.title)}</strong><p>${escape(times(ev.date, ev.timeKnown))}</p><p class="accuracy-note">Forecast ${escape(ev.consensus || '—')} · previous ${escape(ev.previous || '—')}</p></div><button type="button" class="btn-primary" data-event-day="${escape(ev.id)}">Event-day view</button></div>`;
}

export function initEventDay() {
  document.addEventListener('click', e => {
    const btn = e.target.closest?.('[data-event-day]');
    if (btn) { e.preventDefault(); openEventDay(btn.dataset.eventDay); }
  });
  $('close-event-day')?.addEventListener('click', closeEventDay);
  $('event-day-modal')?.addEventListener('click', e => { if (e.target.id === 'event-day-modal') closeEventDay(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !isSourcePopupOpen() && !isResearchTerminalOpen()) closeEventDay(); });
}
