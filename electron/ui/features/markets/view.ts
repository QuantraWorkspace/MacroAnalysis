// @ts-nocheck
// Markets & news view: cross-asset context, surprise index, headlines and the morning brief.
import { $, setHtml } from '../../core/dom';
import { runFeed } from '../../data/feed';
import { errorState } from '../../components/states';
import { checkSummary, claimsHtml, singleMark } from '../../components/claims';
import { escape, formatTimestamp, number, signed } from '../../core/format';
import { liveGoldBias } from '../gold/live';
import { computeMacroCalculations } from '../macro/calculations';
import { allScores, loadFx } from '../fx/view';
import { pairScores, rankPairs } from '../fx/pairs';
import { renderAnalytics } from './analytics';
import { SCHEDULE } from '../../core/config';

const marketState = {
  cross: null, surprises: null, news: null, newsNote: '', brief: null,
  newsFilter: 'all', newsQuery: '', newsAiBusy: false,
};
const set = setHtml;
const notice = (note) => note ? `<p class="mc-meta">${escape(note)}</p>` : '';
const unavailable = (why) => `<span class="fx-chip" data-state="error" title="${escape(why || '')}">unavailable</span>`;

function corrText(c) {
  if (c == null) return '—';
  const a = Math.abs(c);
  return `${signed(c, 2)} <small>${a >= 0.5 ? 'strong' : a >= 0.25 ? 'moderate' : 'weak'}</small>`;
}

function crossHtml(d, note) {
  if (!d) return errorState(note || 'Cross-asset data unavailable.', '#mk-refresh');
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
  if (!d) return errorState(note || 'Surprise index unavailable.', '#mk-refresh');
  const ccys = Object.entries(d.currencies || {});
  return `${notice(note)}<p class="mc-intro">Actual vs forecast from ForexFactory releases, normalised per event and signed so positive = stronger than expected. Index ±100 = every release a maximal beat/miss.</p>
    ${ccys.length ? `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Currency</th><th>Decay index</th>${d.windows.map(w => `<th>${w}-day index</th>`).join('')}<th>Latest releases</th></tr></thead><tbody>
    ${ccys.map(([c, v]) => `<tr><td><strong>${escape(c)}</strong></td><td class="fx-num" data-dir="${Math.sign(v.decay?.index || 0)}">${v.decay?.index == null ? '—' : signed(v.decay.index, 1)}<small>${v.decay?.n ?? 0} weighted</small></td>${d.windows.map(w => { const x = v[`${w}d`]; return `<td class="fx-num" data-dir="${Math.sign(x.index || 0)}">${x.index == null ? '—' : signed(x.index, 1)}<small>${x.n} releases</small></td>`; }).join('')}
      <td>${(v.latest || []).slice(0, 4).map(r => `<span class="fx-chip" data-state="${r.z > 0 ? 'ok' : r.z < 0 ? 'error' : ''}" title="${escape(r.date)}">${escape(r.title)} ${escape(r.actual)} vs ${escape(r.consensus)}</span>`).join(' ')}</td></tr>`).join('')}
    </tbody></table></div>` : '<p class="accuracy-note">No released events with a forecast recorded yet.</p>'}
    <p class="mc-meta">${escape(d.releases)} releases since ${escape(d.historySince || '—')}. ${escape(d.note || '')}</p>`;
}

const G10_ASSETS = new Set(['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF', 'NZD']);

function newsTagsHtml(tags) {
  if (!tags || typeof tags !== 'object') return '';
  const biasTone = (b) => /bullish/i.test(b || '') ? 'bullish' : /bearish/i.test(b || '') ? 'bearish' : '';
  const chips = [];
  if (tags.goldBias) chips.push(`<span class="news-tag-pill" data-tone="${biasTone(tags.goldBias)}">Gold: ${escape(tags.goldBias)}</span>`);
  if (tags.usdBias) chips.push(`<span class="news-tag-pill" data-tone="${biasTone(tags.usdBias)}">USD: ${escape(tags.usdBias)}</span>`);
  if (tags.horizon) chips.push(`<span class="news-tag-pill">${escape(tags.horizon)}</span>`);
  if (tags.confidence) chips.push(`<span class="news-tag-pill" data-tone="${/high/i.test(tags.confidence) ? 'accent' : ''}">${escape(tags.confidence)} conf</span>`);
  if (Array.isArray(tags.affectedAssets) && tags.affectedAssets.length) {
    chips.push(`<span class="news-tag-pill">${tags.affectedAssets.map(escape).join(', ')}</span>`);
  }
  return chips.length ? `<div class="news-ai-tags">${chips.join('')}</div>` : '';
}

function matchesNewsFilter(item, filter, query) {
  const assets = new Set((item.assets || []).map(a => String(a).toUpperCase()));
  for (const a of (item.aiImpactTags?.affectedAssets || [])) assets.add(String(a).toUpperCase());
  if (filter === 'xau' && !assets.has('XAU')) return false;
  if (filter === 'usd' && !assets.has('USD')) return false;
  if (filter === 'g10' && ![...assets].some(a => G10_ASSETS.has(a))) return false;
  if (filter === 'high' && item.impact !== 'high') return false;
  if (filter === 'ai' && !item.aiImpact && !item.aiImpactTags) return false;
  if (query) {
    const hay = `${item.title || ''} ${item.summary || ''} ${item.source || ''} ${[...assets].join(' ')}`.toLowerCase();
    if (!hay.includes(query)) return false;
  }
  return true;
}

function newsHtml(d, note) {
  if (!d) return errorState(note || 'Headlines unavailable.', '#mk-refresh');
  const allItems = Array.isArray(d.items) ? d.items : [];
  const allFeeds = Array.isArray(d.feeds) ? d.feeds : [];
  const okCount = allFeeds.filter(f => f.ok).length;
  const feedsList = allFeeds.map(f => `<span class="fx-chip" data-state="${f.ok ? 'ok' : 'error'}" title="${escape(f.error || f.url || '')}">${escape(f.name || '')}${f.ok ? '' : ' · unavailable'}</span>`).join(' ');
  const aiCount = allItems.filter(i => i.aiImpact || i.aiImpactTags).length;
  const query = String(marketState.newsQuery || '').trim().toLowerCase();
  const filtered = allItems.filter(i => matchesNewsFilter(i, marketState.newsFilter, query));
  const filterBtns = [
    ['all', `All (${allItems.length})`],
    ['xau', 'XAU'],
    ['usd', 'USD'],
    ['g10', 'G10 FX'],
    ['high', 'High impact'],
    ['ai', `AI-tagged${aiCount ? ` (${aiCount})` : ''}`],
  ].map(([id, label]) => `<button type="button" class="news-filter-btn${marketState.newsFilter === id ? ' active' : ''}" data-news-filter="${id}">${escape(label)}</button>`).join('');
  const aiBtnLabel = marketState.newsAiBusy ? 'Analyzing headlines…' : aiCount ? 'Refresh AI notes' : 'Add AI impact notes';
  const feedsSummary = allFeeds.length
    ? `<details class="news-feeds-details"><summary><span class="news-feeds-dot" data-state="${okCount === allFeeds.length ? 'ok' : 'warn'}"></span>${okCount}/${allFeeds.length} RSS feeds live</summary><div class="news-feeds-list">${feedsList}</div></details>`
    : '';
  return `${notice(note)}
    <div class="news-toolbar">
      <div class="news-filters" role="group" aria-label="Filter headlines">${filterBtns}</div>
      <div class="news-toolbar-actions">
        <input type="search" class="news-search-input" data-news-search aria-label="Search headlines" placeholder="Filter headlines…" value="${escape(marketState.newsQuery || '')}">
        <button type="button" class="btn-secondary" data-news-ai ${marketState.newsAiBusy ? 'disabled aria-busy="true"' : ''}>${escape(aiBtnLabel)}</button>
      </div>
    </div>
    ${feedsSummary}
    ${d.aiNote ? `<p class="mc-meta">${escape(d.aiNote)}</p>` : ''}
    ${filtered.length ? `<ul class="news-list">${filtered.map(i => {
      const impact = i.impact || 'low';
      const tags = newsTagsHtml(i.aiImpactTags);
      const rationale = i.aiImpact || i.aiImpactTags?.rationale || '';
      return `<li data-impact="${escape(impact)}"><span class="news-impact">${escape(impact)}</span>
      <a href="${escape(i.link || '#')}" target="_blank" rel="noopener noreferrer">${escape(i.title || '')}</a>
      ${i.summary ? `<small class="news-summary">${escape(i.summary)}</small>` : ''}
      <small>${escape(i.source || 'RSS')} · ${escape(i.published ? formatTimestamp(i.published) : 'no date')} · ${(i.assets || []).map(escape).join(', ') || 'untagged'}</small>
      ${tags}
      ${rationale ? `<small class="news-ai-rationale">AI view: ${escape(rationale)} ${singleMark(i.aiImpactCheck)}</small>` : ''}</li>`;
    }).join('')}</ul>` : '<p class="accuracy-note">No headlines match the current filter.</p>'}
    <p class="mc-meta">Tags and impact use transparent keyword rules (scripts/config.py NEWS_*); AI impact lines are model output, not advice.</p>`;
}

function briefHtml(d, note) {
  if (!d) return errorState(note || 'Morning brief unavailable.', '#mk-refresh');
  const body = claimsHtml(d.check, d.mode === 'ai' && d.text ? d.text : (d.lines || []).join('\n'), { source: 'figures: app data' });
  return `${notice(note)}<p class="mc-meta">${escape(d.date)} · ${d.mode === 'ai' ? 'Gemini summary of the facts below' : 'Rule-based brief'}${d.note ? ` · ${escape(d.note)}` : ''} · cached for the day</p>
    <p class="mc-meta">${checkSummary(d.check)}</p>${body}
    <p class="fx-warn">${escape(d.disclaimer || '')}</p><button type="button" class="btn-secondary" data-brief-refresh>Rebuild today's brief</button>`;
}

function briefContext() {
  const ctx = {};
  try { const c = computeMacroCalculations(); if (c.indicators.length) Object.assign(ctx, { usdScore: c.netScore, usdStance: c.stance, regime: c.regimeName }); } catch {}
  try { const g = liveGoldBias(); if (g.bias !== 'unavailable') ctx.goldBias = `${g.label} (v2 ${g.ruleLabel || g.rule}: ${g.reason})`; } catch {}
  try { const s = allScores(); if (s) ctx.pairs = rankPairs(pairScores(s)).filter(p => p.score != null).slice(0, 5).map(p => ({ pair: p.pair, score: p.score })); } catch {}
  return ctx;
}

export async function loadCross(force = false) {
  if (marketState.cross && !force) return marketState.cross;
  const r = await runFeed('cross-asset', force ? ['--refresh'] : [], undefined, {
    cacheKey: 'cross-asset', onCached: c => { marketState.crossNote = c.note; set('mk-cross-content', crossHtml(c.data, c.note)); },
  });
  marketState.cross = r.data; marketState.crossNote = r.note;
  return r.data;
}

// One panel: load, then draw. A failure is drawn into that panel only, so it never holds up or blanks the others.
async function panel(id: string, load: () => Promise<string>) {
  try { set(id, await load()); } catch (err) { set(id, errorState(err instanceof Error ? err.message : 'Unavailable.', '#mk-refresh')); }
}

// Every panel loads side by side and is drawn when its own data arrives. Only the brief waits, for FX:
// its context reads the FX scores.
export async function renderMarkets(force = false) {
  set('mk-status', force ? 'Refreshing free sources…' : '');
  try {
    await Promise.allSettled([
      panel('mk-cross-content', async () => crossHtml(await loadCross(force), marketState.crossNote)),
      panel('mk-surprise-content', async () => {
        const r = await runFeed('surprises', [], undefined, { cacheKey: 'surprises', force, onCached: c => set('mk-surprise-content', surprisesHtml(c.data, c.note)) });
        return surprisesHtml(r.data, r.note);
      }),
      panel('mk-news-content', async () => {
        const r = await runFeed('news', force ? ['--refresh'] : [], undefined, {
          cacheKey: 'news',
          onCached: c => {
            marketState.news = c.data;
            marketState.newsNote = c.note;
            set('mk-news-content', newsHtml(c.data, c.note));
          },
        });
        marketState.news = r.data;
        marketState.newsNote = r.note;
        return newsHtml(r.data, r.note);
      }),
      panel('mk-brief-content', async () => {
        await loadFx();
        const r = await runFeed('brief', force ? ['--refresh'] : [], briefContext(), { cacheKey: 'brief', onCached: c => set('mk-brief-content', briefHtml(c.data, c.note)) });
        return briefHtml(r.data, r.note);
      }),
      renderAnalytics(force),
    ]);
  } finally {
    set('mk-status', '');
  }
}

export function initMarkets() {
  scheduleMorningBrief();
  $('mk-refresh')?.addEventListener('click', () => void renderMarkets(true));
  document.addEventListener('click', async e => {
    const filterBtn = e.target.closest?.('[data-news-filter]');
    if (filterBtn && marketState.news) {
      marketState.newsFilter = filterBtn.dataset.newsFilter || 'all';
      set('mk-news-content', newsHtml(marketState.news, marketState.newsNote));
      return;
    }
    const aiBtn = e.target.closest?.('[data-news-ai]');
    if (aiBtn && !marketState.newsAiBusy) {
      marketState.newsAiBusy = true;
      aiBtn.disabled = true;
      aiBtn.setAttribute('aria-busy', 'true');
      aiBtn.textContent = 'Analyzing headlines…';
      try {
        const r = await runFeed('news', ['--ai'], undefined, { cacheKey: 'news' });
        marketState.news = r.data;
        marketState.newsNote = r.note;
      } finally {
        marketState.newsAiBusy = false;
        set('mk-news-content', newsHtml(marketState.news, marketState.newsNote));
      }
      return;
    }
    if (e.target.closest?.('[data-brief-refresh]')) {
      set('mk-brief-content', '<p class="mc-meta">Rebuilding…</p>');
      const r = await runFeed('brief', ['--refresh'], briefContext(), { cacheKey: 'brief' });
      set('mk-brief-content', briefHtml(r.data, r.note));
    }
  });
  document.addEventListener('input', e => {
    const searchInput = e.target.closest?.('[data-news-search]');
    if (searchInput && marketState.news) {
      const caret = searchInput.selectionStart;
      marketState.newsQuery = searchInput.value;
      set('mk-news-content', newsHtml(marketState.news, marketState.newsNote));
      const nextInput = $('mk-news-content')?.querySelector?.('[data-news-search]');
      if (nextInput) {
        nextInput.focus();
        if (typeof caret === 'number') nextInput.setSelectionRange?.(caret, caret);
      }
    }
  });
}

export { dueForBrief } from '../../data/schedule';
import { briefTick } from '../../data/schedule';

function scheduleMorningBrief() {
  const tick = async () => {
    const r = await briefTick({ storage: localStorage, run: () => runFeed('brief', [], briefContext(), { cacheKey: 'brief' }) });
    if (!r) return;
    set('mk-brief-content', briefHtml(r.data, r.note));
    if (r.data && typeof Notification !== 'undefined' && Notification.permission === 'granted') new Notification('Morning brief ready', { body: (r.data.lines || [])[0] || r.data.date });
  };
  void tick();
  return setInterval(tick, SCHEDULE.checkEveryMs);
}
