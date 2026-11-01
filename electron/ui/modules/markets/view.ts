// @ts-nocheck
// Markets & news view: cross-asset context, surprise index, headlines and the morning brief.
import { $ } from '../core/dom';
import { runFeed } from '../core/feed';
import { escape, formatTimestamp, number, signed } from '../core/format';
import { liveGoldBias } from '../gold/live';
import { computeMacroCalculations } from '../macro/calculations';
import { allScores, loadFx } from '../fx/view';
import { pairScores, rankPairs } from '../fx/pairs';
import { renderAnalytics } from './analytics';
import { SCHEDULE } from '../core/config';

export const marketState = { cross: null, surprises: null, news: null, brief: null };
const set = (id, html) => { const el = $(id); if (el) el.innerHTML = html; };
const notice = (note) => note ? `<p class="mc-meta">${escape(note)}</p>` : '';
const unavailable = (why) => `<span class="fx-chip" data-state="error" title="${escape(why || '')}">unavailable</span>`;

function corrText(c) {
  if (c == null) return '—';
  const a = Math.abs(c);
  return `${signed(c, 2)} <small>${a >= 0.5 ? 'strong' : a >= 0.25 ? 'moderate' : 'weak'}</small>`;
}

function crossHtml(d, note) {
  if (!d) return `<p class="accuracy-note">${escape(note || 'Cross-asset data unavailable.')}</p>`;
  const g = d.gold || {};
  const row = a => a.available ? `<tr><td><strong>${escape(a.name)}</strong><small><a href="${escape(a.url)}" target="_blank" rel="noopener noreferrer">${escape(a.provider || 'FRED')} ${escape(a.series)}</a>${a.note ? ` · ${escape(a.note)}` : ''}</small></td>
      <td class="fx-num">${number(a.value, a.value > 1000 ? 0 : 2)}<small>${escape(a.date)}</small></td>
      ${['1d', '1w', '1m'].map(k => `<td class="fx-num" data-dir="${Math.sign(a.changes?.[k] || 0)}">${a.changes?.[k] == null ? '—' : `${signed(a.changes[k], 2)}${a.changeKind === 'abs' ? ' pp' : '%'}`}</td>`).join('')}
      <td class="fx-num">${a.corrNote ? `<small>${escape(a.corrNote)}</small>` : corrText(a.goldCorr)}</td></tr>`
    : `<tr><td><strong>${escape(a.name)}</strong></td><td colspan="5">${unavailable(a.reason)} <small>${escape(a.reason || '')}</small></td></tr>`;
  return `${notice(note)}<p class="mc-intro">Free daily closes from FRED and Yahoo (copper). Gold correlation = ${d.corrDays}-day correlation of daily returns with XAU/USD (XAUS). Descriptive only.</p>
    <div class="fx-hero"><span>Gold (XAU/USD)</span>${g.available ? `<strong>${number(g.value, 2)}</strong><small>${escape(g.date)} · 1d ${signed(g.changes?.['1d'], 2)}% · 1w ${signed(g.changes?.['1w'], 2)}% · 1m ${signed(g.changes?.['1m'], 2)}%</small>` : unavailable(g.reason)}</div>
    ${(d.ratios || []).map(r => `<div class="fx-hero"><span>${escape(r.name)}</span>${r.available ? `<strong>${number(r.value, 3)}</strong><small>${escape(r.date)} · 1w ${signed(r.changes?.['1w'], 2)}% · 1m ${signed(r.changes?.['1m'], 2)}% · ${r.percentile}th percentile of ${Math.round(r.percentileDays / 365)}y · ${escape(r.note || '')}</small>` : unavailable(r.reason)}</div>`).join('')}
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Asset</th><th>Last</th><th>1d</th><th>1w</th><th>1m</th><th>Corr. to gold</th></tr></thead><tbody>${(d.assets || []).map(row).join('')}</tbody></table></div>
    <p class="mc-meta">Built ${escape(formatTimestamp(d.builtAt))}. DXY itself is licensed (ICE); the broad dollar index is shown instead.</p>`;
}

function surprisesHtml(d, note) {
  if (!d) return `<p class="accuracy-note">${escape(note || 'Surprise index unavailable.')}</p>`;
  const ccys = Object.entries(d.currencies || {});
  return `${notice(note)}<p class="mc-intro">Actual vs forecast from ForexFactory releases, normalised per event and signed so positive = stronger than expected. Index ±100 = every release a maximal beat/miss.</p>
    ${ccys.length ? `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Currency</th><th>Decay index</th>${d.windows.map(w => `<th>${w}-day index</th>`).join('')}<th>Latest releases</th></tr></thead><tbody>
    ${ccys.map(([c, v]) => `<tr><td><strong>${escape(c)}</strong></td><td class="fx-num" data-dir="${Math.sign(v.decay?.index || 0)}">${v.decay?.index == null ? '—' : signed(v.decay.index, 1)}<small>${v.decay?.n ?? 0} weighted</small></td>${d.windows.map(w => { const x = v[`${w}d`]; return `<td class="fx-num" data-dir="${Math.sign(x.index || 0)}">${x.index == null ? '—' : signed(x.index, 1)}<small>${x.n} releases</small></td>`; }).join('')}
      <td>${(v.latest || []).slice(0, 4).map(r => `<span class="fx-chip" data-state="${r.z > 0 ? 'ok' : r.z < 0 ? 'error' : ''}" title="${escape(r.date)}">${escape(r.title)} ${escape(r.actual)} vs ${escape(r.consensus)}</span>`).join(' ')}</td></tr>`).join('')}
    </tbody></table></div>` : '<p class="accuracy-note">No released events with a forecast recorded yet.</p>'}
    <p class="mc-meta">${escape(d.releases)} releases since ${escape(d.historySince || '—')}. ${escape(d.note || '')}</p>`;
}

function newsHtml(d, note) {
  if (!d) return `<p class="accuracy-note">${escape(note || 'Headlines unavailable.')}</p>`;
  const feeds = (d.feeds || []).map(f => `<span class="fx-chip" data-state="${f.ok ? 'ok' : 'error'}" title="${escape(f.error || f.url)}">${escape(f.name)}${f.ok ? '' : ' · unavailable'}</span>`).join(' ');
  return `${notice(note)}<div class="exo-fx-strength">${feeds}<button type="button" class="btn-secondary" data-news-ai>Add AI impact notes</button></div>
    ${d.aiNote ? `<p class="mc-meta">${escape(d.aiNote)}</p>` : ''}
    <ul class="news-list">${(d.items || []).map(i => `<li data-impact="${escape(i.impact)}"><span class="news-impact">${escape(i.impact)}</span>
      <a href="${escape(i.link)}" target="_blank" rel="noopener noreferrer">${escape(i.title)}</a>
      <small>${escape(i.source)} · ${escape(i.published ? formatTimestamp(i.published) : 'no date')} · ${(i.assets || []).map(escape).join(', ') || 'untagged'}</small>
      ${i.aiImpact ? `<small class="fx-warn">AI: ${escape(i.aiImpact)}</small>` : ''}</li>`).join('')}</ul>
    <p class="mc-meta">Tags and impact use transparent keyword rules (scripts/config.py NEWS_*); they are not sentiment analysis.</p>`;
}

function briefHtml(d, note) {
  if (!d) return `<p class="accuracy-note">${escape(note || 'Morning brief unavailable.')}</p>`;
  const body = d.mode === 'ai' && d.text
    ? `<div class="brief-text">${escape(d.text).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/^\s*[*-]\s+/gm, '• ').replace(/\n/g, '<br>')}</div>`
    : `<ul>${(d.lines || []).map(l => `<li>${escape(l)}</li>`).join('')}</ul>`;
  return `${notice(note)}<p class="mc-meta">${escape(d.date)} · ${d.mode === 'ai' ? 'Gemini summary of the facts below' : 'Rule-based brief'}${d.note ? ` · ${escape(d.note)}` : ''} · cached for the day</p>${body}
    <p class="fx-warn">${escape(d.disclaimer || '')}</p><button type="button" class="btn-secondary" data-brief-refresh>Rebuild today's brief</button>`;
}

export function briefContext() {
  const ctx = {};
  try { const c = computeMacroCalculations(); if (c.indicators.length) Object.assign(ctx, { usdScore: c.netScore, usdStance: c.stance, regime: c.regimeName }); } catch {}
  try { const g = liveGoldBias(); if (g.bias !== 'unavailable') ctx.goldBias = `${g.label} (v2 ${g.ruleLabel || g.rule}: ${g.reason})`; } catch {}
  try { const s = allScores(); if (s) ctx.pairs = rankPairs(pairScores(s)).filter(p => p.score != null).slice(0, 5).map(p => ({ pair: p.pair, score: p.score })); } catch {}
  return ctx;
}

export async function loadCross(force = false) {
  if (marketState.cross && !force) return marketState.cross;
  const r = await runFeed('cross-asset', force ? ['--refresh'] : [], undefined, { cacheKey: 'cross-asset' });
  marketState.cross = r.data; marketState.crossNote = r.note;
  return r.data;
}

export async function renderMarkets(force = false) {
  set('mk-status', force ? 'Refreshing free sources…' : '');
  const [cross, sur, news] = await Promise.all([
    loadCross(force),
    runFeed('surprises', [], undefined, { cacheKey: 'surprises' }),
    runFeed('news', force ? ['--refresh'] : [], undefined, { cacheKey: 'news' }),
  ]);
  set('mk-cross-content', crossHtml(cross, marketState.crossNote));
  set('mk-surprise-content', surprisesHtml(sur.data, sur.note));
  set('mk-news-content', newsHtml(news.data, news.note));
  await loadFx();
  const brief = await runFeed('brief', force ? ['--refresh'] : [], briefContext(), { cacheKey: 'brief' });
  set('mk-brief-content', briefHtml(brief.data, brief.note));
  await renderAnalytics(force);
  set('mk-status', '');
}

export function initMarkets() {
  scheduleMorningBrief();
  $('mk-refresh')?.addEventListener('click', () => void renderMarkets(true));
  document.addEventListener('click', async e => {
    if (e.target.closest?.('[data-news-ai]')) {
      set('mk-news-content', '<p class="mc-meta">Asking Gemini (if a key is configured)…</p>');
      const r = await runFeed('news', ['--ai'], undefined, { cacheKey: 'news' });
      set('mk-news-content', newsHtml(r.data, r.note));
    }
    if (e.target.closest?.('[data-brief-refresh]')) {
      set('mk-brief-content', '<p class="mc-meta">Rebuilding…</p>');
      const r = await runFeed('brief', ['--refresh'], briefContext(), { cacheKey: 'brief' });
      set('mk-brief-content', briefHtml(r.data, r.note));
    }
  });
}

// In-app schedule: build the morning brief once per local day at/after SCHEDULE.morningBrief.
export function dueForBrief(now = new Date(), last = null, at = SCHEDULE.morningBrief) {
  const [h, m] = at.split(':').map(Number);
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return { due: last !== today && now.getHours() * 60 + now.getMinutes() >= h * 60 + m, today };
}

export function scheduleMorningBrief() {
  const tick = async () => {
    const { due, today } = dueForBrief(new Date(), localStorage.getItem(SCHEDULE.lastRunKey));
    if (!due) return;
    localStorage.setItem(SCHEDULE.lastRunKey, today);
    const r = await runFeed('brief', [], briefContext(), { cacheKey: 'brief' });
    set('mk-brief-content', briefHtml(r.data, r.note));
    if (r.data && typeof Notification !== 'undefined' && Notification.permission === 'granted') new Notification('Morning brief ready', { body: (r.data.lines || [])[0] || r.data.date });
  };
  void tick();
  return setInterval(tick, SCHEDULE.checkEveryMs);
}
