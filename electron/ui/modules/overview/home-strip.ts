// @ts-nocheck
// Home overview strip: today's gold call, next big event with a live countdown, data health and the biggest mover.
import { calendarState } from '../calendar/state';
import { nextBigEvent } from '../calendar/event-day';
import { $ } from '../core/dom';
import { escape, number } from '../core/format';
import { sourceHealth } from '../core/sources';
import { changeArrow, sparkline } from '../core/sparkline';
import { liveGoldBias } from '../gold/live';

const SPARK_POINTS = 24;

function countdown(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return 'now';
  const m = Math.floor(ms / 60000), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), mm = m % 60;
  return d ? `${d}d ${h}h` : h ? `${h}h ${mm}m` : `${mm}m`;
}

// Largest latest move, measured in standard deviations of that series' own recent changes.
export function biggestMover(series) {
  let best = null;
  for (const s of series || []) {
    const vals = (s.points || []).map(p => p[1]).filter(Number.isFinite);
    if (vals.length < 6) continue;
    const diffs = vals.slice(1).map((v, i) => v - vals[i]).slice(-SPARK_POINTS);
    const mean = diffs.reduce((a, b) => a + b, 0) / diffs.length;
    const sd = Math.sqrt(diffs.reduce((a, b) => a + (b - mean) ** 2, 0) / diffs.length);
    const last = diffs.at(-1);
    if (!sd) continue;
    const z = Math.abs(last) / sd;
    if (!best || z > best.z) best = { s, z, last, vals: vals.slice(-SPARK_POINTS) };
  }
  return best;
}

function tile(label, body, state = '') {
  return `<div class="home-tile"${state ? ` data-state="${state}"` : ''}><span class="home-tile-label">${escape(label)}</span>${body}</div>`;
}

export function renderHomeStrip() {
  const root = $('home-strip');
  if (!root) return;
  const g = liveGoldBias();
  const gold = g.pos == null
    ? tile('Gold call', `<strong class="home-tile-value is-unavailable">unavailable</strong><span class="home-tile-meta">${escape(g.desc || '')}</span>`, 'na')
    : tile('Gold call · ' + escape(g.month || ''), `<strong class="home-tile-value"><span class="badge ${g.pill}">${escape(g.label)}</span></strong><span class="home-tile-meta">${escape(g.ruleLabel || 'v2 model')}</span>`);
  const ev = nextBigEvent(calendarState.data?.events);
  const event = ev
    ? tile('Next big event', `<strong class="home-tile-value num">${countdown(Date.parse(ev.date) - Date.now())}</strong><span class="home-tile-meta">${escape(ev.title)}</span>`)
    : tile('Next big event', `<strong class="home-tile-value is-unavailable">unavailable</strong><span class="home-tile-meta">${calendarState.data ? 'No high-impact US event this week' : 'Calendar loading'}</span>`, 'na');
  const series = (typeof DATA !== 'undefined' && DATA.series) || [];
  const flagged = series.filter(s => sourceHealth(s).state === 'warning').length;
  const health = tile('Data health', `<strong class="home-tile-value num">${series.length - flagged}<small>/${series.length}</small></strong><span class="home-tile-meta">${flagged ? `${flagged} need attention` : 'All sources current'}</span>`, flagged ? 'warn' : 'good');
  const mv = biggestMover(series);
  const mover = mv
    ? tile('Biggest mover', `<div class="home-tile-row"><strong class="home-tile-value">${escape(mv.s.name)}</strong>${sparkline(mv.vals, { label: `${mv.s.name} trend` })}</div><span class="home-tile-meta">${changeArrow(mv.last, number(mv.last, mv.s.decimals ?? 1))} · ${number(mv.z, 1)}σ</span>`)
    : tile('Biggest mover', '<strong class="home-tile-value is-unavailable">unavailable</strong>', 'na');
  root.innerHTML = gold + event + health + mover;
}

export function initHomeStrip() {
  renderHomeStrip();
  setInterval(renderHomeStrip, 30000);
}
