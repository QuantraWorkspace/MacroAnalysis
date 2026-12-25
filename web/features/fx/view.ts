// @ts-nocheck
// FX strength scorecards and central bank tracker (scripts/fx_scorecards.py). Free sources only;
// unavailable inputs are shown with their reason, never estimated.
import { $ } from '../../core/dom';
import { errorState } from '../../components/states';
import { escape, formatTimestamp, number, signed } from '../../core/format';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from '../../data/offline';
import { computeMacroCalculations } from '../macro/calculations';
import { boardPairScores, daysUntil, rankCurrencies, rankPairs } from './pairs';
import { liveGoldSupport } from '../gold/bias';
import { TIMEOUTS_MS } from '../../core/config';
import { apiJson } from '../../data/api';

let fx = null;
let note = '';
let request = null;

const FIELD = { gdp: 'Real GDP y/y', cpi: 'CPI y/y', unemployment: 'Unemployment', policy: 'Policy rate', y10: '10y yield', proxy: 'Market proxy' };
const PILLAR = { growth: 'Growth', inflation: 'Inflation', employment: 'Employment', monetary: 'Monetary' };
const STALE_DAYS = { gdp: 270, unemployment: 120 };


function freshness(field, iso) {
  const age = daysUntil(iso, new Date()) * -1;
  const limit = STALE_DAYS[field] || 100;
  if (age <= limit) return { state: 'ok', text: `${iso}` };
  if (age <= limit * 2) return { state: 'warning', text: `${iso} · aging` };
  return { state: 'error', text: `${iso} · stale` };
}

let staleRetryTimer: ReturnType<typeof setTimeout> | null = null;

export async function loadFx(force = false) {
  if (fx && !force) return fx;
  if (request) return request;
  request = (async () => {
    try {
      const result = window.electronAPI?.getFxScorecards
        ? await withTimeout(window.electronAPI.getFxScorecards(force), TIMEOUTS_MS.fxScorecards, 'FX data timed out.')
        : await withTimeout(apiJson(`/api/fx-scorecards${force ? '?refresh=1' : ''}`), TIMEOUTS_MS.fxScorecards, 'FX data timed out.');
      if (result?.building && !result?.currencies) {
        throw new Error(result.error || 'FX scorecards are still building.');
      }
      if (result?.error || !result?.currencies) throw new Error(result?.error || 'FX data unavailable.');
      fx = result;
      note = result.stale || result.refreshing
        ? `Updating free sources… · showing data from ${result.cachedAt || result.builtAt || 'cache'}`
        : '';
      saveLastGood('fx-scorecards', result);
    } catch (err) {
      const cached = loadLastGood('fx-scorecards');
      fx = cached?.data || null;
      note = cached ? offlineText(cached.savedAt, err.message) : `FX data unavailable · ${err.message}`;
    } finally { request = null; }
    return fx;
  })();
  return request;
}

function usdFallback() {
  try {
    const c = computeMacroCalculations();
    if (!c.indicators.length) return null;
    const g = c.actualGrowthAvg, i = c.actualInflAvg, e = c.empAvg, m = c.monAvg;
    const score = Math.round((g * 0.25 + i * 0.35 + e * 0.20 + m * 0.20) * 10 * 10) / 10;
    return { name: 'United States', bank: 'Fed', score, partial: false, pillars: { growth: g, inflation: i, employment: e, monetary: m } };
  } catch { return null; }
}

export function allScores() {
  if (!fx) return null;
  const out = { ...fx.currencies };
  if (out.USD?.score == null) out.USD = usdFallback() || { name: 'United States', score: null };
  return out;
}

export function fxAlertInput() {
  const scores = allScores();
  if (!scores) return {};
  let xau = null;
  try { xau = liveGoldSupport(); } catch { xau = null; }
  return { pairs: boardPairScores(scores, xau).filter(p => p.score != null), banks: (fx.banks || []).map(b => ({ bank: b.bank, currency: b.currency, nextMeeting: b.nextMeeting })) };
}

function scoreCell(v) {
  if (v == null) return '<td class="fx-num" data-dir="0">n/a</td>';
  return `<td class="fx-num" data-dir="${Math.sign(v)}">${signed(v, 1)}</td>`;
}

// Visible source label on every reading (provider, plus 'interim' for stop-gap sources).
function sourceTag(provider, interim = false) {
  return provider ? `<span class="src-tag"${interim ? ' data-interim' : ''}>${escape(String(provider).replace(/\s*\(interim\)/i, ""))}${interim ? ' · interim' : ''}</span>` : '';
}

function inputsHtml(c) {
  return `<div class="fx-inputs">${Object.entries(FIELD).filter(([k]) => k !== 'proxy').map(([k, label]) => {
    const i = c.inputs?.[k];
    if (!i?.available) return `<span class="fx-chip" data-state="error" title="${escape(i?.reason || 'Unavailable')}">${label}: unavailable</span>`;
    const f = freshness(k, i.date);
    const val = k === 'unemployment' && i.change12m != null ? `${number(i.value, 1)}% (${signed(i.change12m, 1)}pp 12m)` : `${number(i.value, 2)}%`;
    const interim = /interim|forexfactory/i.test(`${i.provider} ${i.source || ''}`);
    return `<a class="fx-chip" data-state="${interim ? 'interim' : f.state}" href="${escape(i.url)}" target="_blank" rel="noopener noreferrer" title="${escape(`${i.provider} · ${i.series}${i.note ? ` · ${i.note}` : ''}`)}">${label} ${val} · ${escape(f.text)}${i.offline ? ' · cached' : ''}${sourceTag(i.provider, interim)}</a>`;
  }).join('')}</div>`;
}

function strengthHtml(scores) {
  const ranked = Object.entries(scores).sort((a, b) => (b[1].score ?? -999) - (a[1].score ?? -999));
  const missing = ranked.flatMap(([ccy, c]) => Object.entries(c.inputs || {}).filter(([, i]) => !i.available).map(([k, i]) => `<li><strong>${ccy} ${FIELD[k]}</strong>: ${escape(i.reason)}</li>`));
  return `<p class="mc-intro">Every currency, including USD, uses the same five inputs, pillars and weights (growth 25%, inflation 35%, employment 20%, monetary 20%). Scale −100 (dovish/weak) to +100 (hawkish/strong). The Overview USD scorecard stays on its 14-indicator formula.</p>
  <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>#</th><th>Currency</th><th>Score</th>${Object.values(PILLAR).map(p => `<th>${p}</th>`).join('')}</tr></thead><tbody>
  ${ranked.map(([ccy, c], i) => `<tr><td>${c.score == null ? '—' : i + 1}</td><td><strong>${ccy}</strong><small>${escape(c.name || '')}${c.partial && c.score != null ? ` · partial (no ${escape((c.missingPillars || []).join(', '))})` : ''}</small></td>
    ${c.score == null ? '<td class="fx-num">n/a</td>' : `<td class="fx-num fx-score" data-dir="${Math.sign(c.score)}">${signed(c.score, 1)}</td>`}
    ${Object.keys(PILLAR).map(p => scoreCell(c.pillars?.[p])).join('')}</tr>`).join('')}
  </tbody></table></div>
  <details class="fx-notes"><summary>Inputs and latest dates</summary>
    ${ranked.map(([ccy, c]) => `<p class="mc-meta"><strong>${escape(ccy)}</strong></p>${inputsHtml(c)}`).join('')}
  </details>
  <details class="fx-notes"><summary>Method and adaptations</summary><ul>${(fx.adaptations || []).map(a => `<li>${escape(a)}</li>`).join('')}</ul></details>
  ${missing.length ? `<details class="fx-notes" open><summary>Unavailable inputs (${missing.length})</summary><ul>${missing.join('')}</ul></details>` : ''}`;
}

function pairsHtml(scores) {
  let xau = null;
  try { xau = liveGoldSupport(); } catch { xau = { score: null }; }
  const rows = rankPairs(boardPairScores(scores, xau));
  const ranked = rankCurrencies(scores);
  const top = ranked[0], bottom = ranked[ranked.length - 1];
  const max = Math.max(1, ...rows.map(r => Math.abs(r.score || 0)));
  const xauNote = xau?.score == null ? 'XAU score unavailable until gold drivers load.' : `XAU ${signed(xau.score, 1)} from real yield, rates, and liquidity. The dollar stays on the USD score.`;
  return `${top && bottom && top !== bottom ? `<div class="fx-hero"><span>Strongest vs weakest</span><strong>${top.ccy} ${signed(top.score, 1)}</strong><em>vs</em><strong>${bottom.ccy} ${signed(bottom.score, 1)}</strong><small>Spread ${number(top.score - bottom.score, 1)} · macro divergence, not a price forecast</small></div>` : ''}
  <p class="mc-intro">Pair score = base score − quote score. Positive favours the base. Ranked by size of the gap. ${escape(xauNote)}</p>
  <div class="fx-pairs">${rows.map(r => r.score == null
    ? `<div class="fx-pair" data-state="error"><strong>${r.pair}</strong><span>${escape(r.reason)}</span></div>`
    : `<div class="fx-pair"><strong>${r.pair}</strong><div class="fx-bar"><i data-dir="${Math.sign(r.score)}" style="width:${(Math.abs(r.score) / max * 50).toFixed(1)}%"></i></div><span class="fx-num" data-dir="${Math.sign(r.score)}">${signed(r.score, 1)}</span><small>${r.favoured ? `${r.favoured} favoured` : 'balanced'}${r.partial ? ' · partial inputs' : ''}${r.pair === 'XAUUSD' ? ' · gold drivers' : ''}</small></div>`).join('')}</div>`;
}

function cbHtml() {
  const now = new Date();
  return `<p class="mc-intro">Policy rates from official sources (Fed, ECB, BoE, BoC, SNB, BIS for BoJ and RBA). Market proxy = 2y yield or 3m interbank rate minus policy rate; it is a <strong>proxy</strong> for expectations, not a futures-implied probability. Statement tone is not scored.</p>
  <div class="fx-table-wrap"><table class="fx-table fx-cb-table"><thead><tr><th>Bank</th><th>Policy rate</th><th>Last change</th><th>Trend (12m)</th><th>Next meeting</th><th>Market proxy</th></tr></thead><tbody>
  ${(fx.banks || []).map(b => {
    const p = b.policy || {};
    const next = b.nextMeeting ? daysUntil(b.nextMeeting, now) : null;
    const meet = b.nextMeeting
      ? `<a href="${escape(b.meetings?.url || '#')}" target="_blank" rel="noopener noreferrer">${escape(b.nextMeeting)}</a><small>${next === 0 ? 'today' : `in ${next} day${next === 1 ? '' : 's'}`}${b.meetings?.offline ? ' · cached calendar' : ''}</small>`
      : `<span class="fx-chip" data-state="error" title="${escape(b.meetings?.reason || '')}">unavailable</span><small>${escape(b.meetings?.reason || 'No upcoming date parsed.')}</small>`;
    const proxy = b.proxy?.available
      ? `<span class="fx-rate">${number(b.proxy.value, 2)}%</span>${sourceTag(b.proxy.provider)}<small>${escape(b.proxy.label || b.proxy.series)} · ${escape(b.proxy.date)}</small><small>${escape(b.proxyRead?.read || '')}${b.proxyRead?.gap != null ? ` (${signed(b.proxyRead.gap, 2)} pp)` : ''}</small>`
      : `<span class="fx-chip" data-state="error">unavailable</span><small>${escape(b.proxy?.reason || '')}</small>`;
    return `<tr${next != null && next <= 2 ? ' class="fx-soon"' : ''}><td><strong>${escape(b.bank)}</strong><small>${escape(b.currency)}</small></td>
      <td>${p.available ? `<a class="fx-rate" href="${escape(p.url)}" target="_blank" rel="noopener noreferrer">${number(p.value, 2)}%</a><small>${escape(p.label || p.series)} · ${escape(p.provider)} · ${escape(p.date)}</small>${p.note ? `<small class="fx-warn">${escape(p.note)}</small>` : ''}` : `<span class="fx-chip" data-state="error">unavailable</span><small>${escape(p.reason || '')}</small>`}</td>
      <td>${b.lastChange ? `<span data-dir="${Math.sign(b.lastChange.change)}">${signed(b.lastChange.change * 100, 0)} bp</span><small>${escape(b.lastChange.date)} · from ${number(b.lastChange.previous, 2)}%</small>` : `<small>${escape(b.changeReason || 'No change in the downloaded history.')}</small>`}</td>
      <td>${b.trend ? escape(b.trend) : '<small>not inferred</small>'}</td><td>${meet}</td><td>${proxy}</td></tr>`;
  }).join('')}</tbody></table></div>
  <p class="mc-meta">${escape(fx.toneRule || '')}</p>`;
}

export async function renderFx(force = false) {
  const status = $('fx-view-status');
  if (status) status.textContent = force ? 'Refreshing free sources…' : (fx ? '' : 'Loading free sources…');
  await loadFx(force);
  const scores = allScores();
  if (status) status.innerHTML = fx ? `Built ${escape(formatTimestamp(fx.builtAt))}${note ? ` · ${escape(note)}` : ''}` : escape(note);
  const set = (id, html) => { const el = $(id); if (el) el.innerHTML = html; };
  if (!fx || !scores) {
    ['fx-strength-content', 'fx-pairs-content', 'fx-cb-content'].forEach(id => set(id, errorState(note || 'FX data unavailable.', '#fx-refresh')));
    // Cold start: backend is building — retry once without wiping the loading state forever.
    if (!staleRetryTimer && /building|timed out/i.test(note || '')) {
      staleRetryTimer = setTimeout(() => { staleRetryTimer = null; void renderFx(true); }, 20000);
    }
    return;
  }
  set('fx-strength-content', strengthHtml(scores));
  set('fx-pairs-content', pairsHtml(scores));
  set('fx-cb-content', cbHtml());
  renderExoFx(scores);
  if ((fx.stale || fx.refreshing) && !staleRetryTimer) {
    staleRetryTimer = setTimeout(() => {
      staleRetryTimer = null;
      fx = null;
      void renderFx(false);
    }, 25000);
  }
}

// Compact USD-vs-majors strip on the XAU/USD view.
function renderExoFx(scores) {
  const el = $('exo-fx-strength');
  if (!el) return;
  const ranked = rankCurrencies(scores);
  const pos = ranked.findIndex(r => r.ccy === 'USD');
  el.innerHTML = pos < 0 ? '' : `<span>USD macro rank vs majors: <strong>${pos + 1} of ${ranked.length}</strong></span>
    ${ranked.map(r => `<span class="fx-chip" data-state="${r.ccy === 'USD' ? 'ok' : ''}">${r.ccy} ${signed(r.score, 0)}</span>`).join('')}
    <button type="button" class="btn-secondary" data-goto-fx>Open FX strength</button>`;
}

export function initFx(goto) {
  $('fx-refresh')?.addEventListener('click', () => void renderFx(true));
  document.addEventListener('click', e => { if (e.target.closest?.('[data-goto-fx]')) goto(); });
  setTimeout(() => void loadFx().then(() => { const s = allScores(); if (s) renderExoFx(s); }), 2500);
}
