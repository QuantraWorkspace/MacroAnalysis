// @ts-nocheck
// Overview hero: a large gold-call card, status tiles (next event countdown, data health, biggest mover)
// and a KPI grid where every key number carries a sparkline and a change arrow. Missing data reads "unavailable".
import { calendarState } from '../calendar/state';
import { nextBigEvent } from '../calendar/event-day';
import { $ } from '../../core/dom';
import { escape, number } from '../../core/format';
import { sourceHealth } from '../../core/sources';
import { changeArrow, sparkline } from '../../components/sparkline';
import { liveGoldBias } from '../gold/live';

const SPARK_POINTS = 24;
// Key numbers on the overview, by DATA series id (order = grid order).
const HERO_KPIS = ['cpi', 'core_cpi', 'jobs', 'fedfunds', 'treasury', 'tips', 'usd', 'ism'];

function countdown(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return 'now';
  const m = Math.floor(ms / 60000), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), mm = m % 60;
  return d ? `${d}d ${h}h` : h ? `${h}h ${mm}m` : `${mm}m`;
}

const values = s => (s?.points || []).map(p => p[1]).filter(Number.isFinite);
const seriesList = () => (typeof DATA !== 'undefined' && DATA.series) || [];

// Largest latest move, measured in standard deviations of that series' own recent changes.
function biggestMover(series) {
  let best = null;
  for (const s of series || []) {
    const vals = values(s);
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

function tile(label, body, state = '', tip = '') {
  return `<div class="home-tile"${state ? ` data-state="${state}"` : ''}${tip ? ` title="${escape(tip)}"` : ''}><span class="home-tile-label">${escape(label)}</span>${body}</div>`;
}

function goldCard() {
  const g = liveGoldBias();
  if (g.pos == null) return `<article class="hero-gold" data-call="na"><span class="home-tile-label">Gold call · v2 model</span>
    <strong class="hero-gold-call is-unavailable">unavailable</strong><p class="hero-gold-desc">${escape(g.desc || '')}</p></article>`;
  const st = g.stats?.strategy || {}, bh = g.stats?.buyHold || {}, dfl = g.stats?.deflated || {};
  const stat = (v, label, fmt, tip) => `<div title="${escape(tip)}"><dt>${label}</dt><dd class="num${Number.isFinite(v) ? '' : ' is-unavailable'}">${Number.isFinite(v) ? fmt(v) : 'unavailable'}</dd></div>`;
  const stats = [
    stat(st.sharpeAnn, 'OOS Sharpe', v => number(v, 2), `Out-of-sample annualised Sharpe${Number.isFinite(bh.sharpeAnn) ? ` · buy-and-hold ${number(bh.sharpeAnn, 2)}` : ''}`),
    stat(st.maxDrawdownPct, 'Max drawdown', v => `${number(v, 1)}%`, `Worst peak-to-trough${Number.isFinite(bh.maxDrawdownPct) ? ` · buy-and-hold ${number(bh.maxDrawdownPct, 1)}%` : ''}`),
    stat(dfl.probability, 'Deflated Sharpe', v => number(v, 2), `Probability the Sharpe is real after ${dfl.trials ?? '?'} trials; 0.95 is the usual bar`),
  ].join('');
  return `<article class="hero-gold" data-call="${escape(g.bias)}" title="${escape(g.reason || g.desc || '')}">
    <span class="home-tile-label">Gold call · ${escape(g.month || '')}</span>
    <strong class="hero-gold-call">${escape(g.label)}</strong>
    <p class="hero-gold-rule">${escape(g.ruleLabel || 'v2 model')}</p>
    <p class="hero-gold-desc">${escape(g.desc || '')}</p>
    ${stats ? `<dl class="hero-gold-stats">${stats}</dl>` : ''}
    <button type="button" class="btn-secondary btn-sm" onclick="quantraTerminal.switchView('exogenous')">Open gold view</button>
  </article>`;
}

function kpiTile(id) {
  const s = seriesList().find(x => x.id === id);
  const vals = values(s);
  if (!s || vals.length < 2) return tile(s?.name || id, '<strong class="kpi-hero-value is-unavailable">unavailable</strong>', 'na');
  const last = vals.at(-1), delta = last - vals.at(-2), dp = s.decimals ?? 1;
  const date = s.points.at(-1)[0];
  return tile(s.name, `<div class="kpi-hero-row"><strong class="kpi-hero-value num">${number(last, dp)}<small>${escape(s.unit.startsWith('%') ? '%' : '')}</small></strong>${sparkline(vals.slice(-SPARK_POINTS), { label: `${s.name} trend`, width: 88, height: 30 })}</div>
    <span class="home-tile-meta">${changeArrow(delta, (delta > 0 ? '+' : '') + number(delta, dp))} <span class="muted">${escape(date.slice(0, 7))}</span></span>`,
    '', `${s.name} · ${s.unit} · latest ${date} · ${s.provider || ''}`);
}

export function renderHomeStrip() {
  const root = $('home-strip');
  if (!root) return;
  const ev = nextBigEvent(calendarState.data?.events);
  const event = ev
    ? tile('Next big event', `<strong class="home-tile-value num">${countdown(Date.parse(ev.date) - Date.now())}</strong><span class="home-tile-meta">${escape(ev.title)}</span>`, '', `${ev.title} · forecast ${ev.consensus || 'unavailable'} · previous ${ev.previous || 'unavailable'}`)
    : tile('Next big event', `<strong class="home-tile-value is-unavailable">unavailable</strong><span class="home-tile-meta">${calendarState.data ? 'No high-impact US event this week' : 'Calendar loading'}</span>`, 'na');
  const series = seriesList();
  const flaggedList = series.filter(s => sourceHealth(s).state === 'warning');
  const health = tile('Data health', `<strong class="home-tile-value num">${series.length - flaggedList.length}<small>/${series.length}</small></strong><span class="home-tile-meta">${flaggedList.length ? `${flaggedList.length} need attention` : 'All sources current'}</span>`,
    flaggedList.length ? 'warn' : 'good', flaggedList.length ? `Needs attention: ${flaggedList.map(s => `${s.name} (${sourceHealth(s).label})`).join(', ')}` : 'All sources current');
  const mv = biggestMover(series);
  const mover = mv
    ? tile('Biggest mover', `<div class="home-tile-row"><strong class="home-tile-value mover-name">${escape(mv.s.name)}</strong>${sparkline(mv.vals, { label: `${mv.s.name} trend` })}</div><span class="home-tile-meta">${changeArrow(mv.last, (mv.last > 0 ? '+' : '') + number(mv.last, mv.s.decimals ?? 1))} · ${number(mv.z, 1)}σ move</span>`,
      '', `${mv.s.name}: latest change ${number(mv.last, mv.s.decimals ?? 1)} ${mv.s.unit}, ${number(mv.z, 1)} standard deviations of its last ${SPARK_POINTS} changes`)
    : tile('Biggest mover', '<strong class="home-tile-value is-unavailable">unavailable</strong>', 'na');
  root.innerHTML = `${goldCard()}<div class="hero-side"><div class="hero-status">${event}${health}${mover}</div><div class="hero-kpis">${HERO_KPIS.map(kpiTile).join('')}</div></div>`;
}

export function initHomeStrip() {
  renderHomeStrip();
  setInterval(renderHomeStrip, 30000);
}
