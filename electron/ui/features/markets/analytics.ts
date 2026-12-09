// @ts-nocheck
// Markets analytics tabs: gold drivers & fair value, why gold moved, COT positioning, net liquidity & regime,
// risk calendar heatmap and post-release summaries. All numbers come from the Python feeds; gaps show as unavailable.
import { $, setHtml } from '../../core/dom';
import { runFeed } from '../../data/feed';
import { ANALYTICS } from '../../core/config';
import { errorState } from '../../components/states';
import { checkSummary, claimsHtml } from '../../components/claims';
import { escape, formatTimestamp, number, signed } from '../../core/format';

const set = setHtml;
const na = (why) => errorState(`Unavailable${why ? ` · ${why}` : ''}`, '#mk-refresh');
const link = (url, label) => url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(label)}</a>` : escape(label);

function spark(values, w = 160, h = 32) {
  const v = (values || []).filter(x => x != null);
  if (v.length < 2) return '';
  const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1;
  const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - (x - lo) / r * h).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
}

function driversHtml(d, why, note) {
  if (!d) return na(note);
  const f = d.fairValue || {}, x = d.decomposition || {};
  const weak = f.available && f.r2 < ANALYTICS.fairValueMinR2;
  const fv = f.available ? `<div class="stat-grid">
      <div class="fx-hero"><span>Gold (XAU/USD)</span><strong>${number(f.gold, 2)}</strong><small>${escape(f.date)} · 10y real yield ${number(f.realYield, 2)}%</small></div>
      <div class="fx-hero"><span>Real-rate fair value</span><strong>${number(f.fair, 2)}</strong><small>slope ${signed(f.slope, 1)} $/pp · R² ${number(f.r2, 2)} · ${f.n} days</small></div>
      <div class="fx-hero"><span>Gap to fair value</span><strong data-dir="${Math.sign(f.gap)}">${signed(f.gap, 2)}</strong><small>${signed(f.gapPct, 2)}% · z ${f.z == null ? '—' : signed(f.z, 2)}</small></div></div>
      ${weak ? `<p class="fx-warn">Fit is weak (R² ${number(f.r2, 2)} &lt; ${ANALYTICS.fairValueMinR2}): since 2022 central-bank buying has broken the gold/real-rate link, so the gap is not a valuation signal.</p>` : ''}`
    : na(f.reason);
  const dc = x.available ? `<h4 class="section-subtitle">Daily move decomposition · ${escape(x.date)}</h4>
      <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Driver</th><th>Change</th><th>Beta</th><th>Contribution</th></tr></thead><tbody>
      ${x.drivers.map(r => `<tr><td>${link(r.url, `${r.name} (${r.series})`)}</td><td>${signed(r.change, 3)} ${escape(r.unit)}</td><td>${signed(r.beta, 2)}</td><td data-dir="${Math.sign(r.contribution)}">${signed(r.contribution, 2)}%</td></tr>`).join('')}
      <tr><td>Unexplained (flows, news, positioning)</td><td>—</td><td>—</td><td data-dir="${Math.sign(x.unexplained)}">${signed(x.unexplained, 2)}%</td></tr>
      <tr><td><strong>Gold daily move</strong></td><td>—</td><td>—</td><td><strong>${signed(x.goldMove, 2)}%</strong></td></tr></tbody></table></div>
      <p class="mc-meta">${escape(x.note)} R² ${number(x.r2, 2)} over ${x.n} days. ETF flows: unavailable (${escape(x.flows?.reason || '')}).</p>`
    : na(x.reason);
  const w = why && !why.error ? `<h4 class="section-subtitle">Why did gold move? · ${escape(why.date)}${why.lagDays > 3 ? ` (${why.lagDays} days ago: latest day with every driver)` : ''}</h4>
      <p class="mc-meta">${checkSummary(why.check)}</p>
      ${claimsHtml(why.check, why.text, { format: t => escape(t).replace(/\[(\d+)\]/g, '<sup>[$1]</sup>'), source: 'figures: model inputs' })}
      <ol class="cite-list">${(why.citations || []).map(c => `<li>${link(c.url, c.text)} <small>${escape(c.kind)}</small></li>`).join('')}</ol>
      <p class="mc-meta">${why.mode === 'ai' ? 'Gemini, grounded on the numbered inputs' : 'Rule-based'} · ${escape(why.note || '')}</p>`
    : na(why?.error || 'Explanation unavailable.');
  return `<p class="mc-intro">Descriptive regressions on free FRED and XAUS data. Not a forecast.</p>${fv}${dc}${w}`;
}

function cotHtml(d, note) {
  if (!d) return na(note);
  return `<p class="mc-intro">Speculator (non-commercial) net futures position as a percentile of the last ${d.lookbackYears} years. Flags at ≥${d.high} (crowded long) and ≤${d.low} (crowded short). Extremes can persist.</p>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Market</th><th>Net position</th><th>% of OI</th><th>1w change</th><th>Percentile</th><th>Flag</th><th>52w</th></tr></thead><tbody>
    ${d.markets.map(m => m.available ? `<tr><td><strong>${escape(m.asset)}</strong><small>${escape(m.market)}</small></td><td>${number(m.net, 0)}</td><td>${m.netPctOi == null ? '—' : `${signed(m.netPctOi, 1)}%`}</td>
      <td data-dir="${Math.sign(m.change1w)}">${signed(m.change1w, 0)}</td><td>${m.percentile}</td><td>${m.flag ? `<span class="fx-chip" data-state="warning">${escape(m.flag)}</span>` : '—'}</td><td>${spark(m.spark, 120, 24)}</td></tr>`
      : `<tr><td><strong>${escape(m.asset)}</strong></td><td colspan="6">${na(m.reason)}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">Report as of ${escape(d.asOf || '—')}. ${escape(d.note)} Source: ${link(d.source, 'CFTC Public Reporting')}.</p>`;
}

function liquidityHtml(d, note) {
  if (!d) return na(note);
  if (!d.available) return na(d.reason);
  return `<p class="mc-intro">Fed net liquidity = balance sheet (${link(d.sources.assets, 'WALCL')}) − Treasury General Account (${link(d.sources.tga, 'WTREGEN')}) − reverse repo (${link(d.sources.rrp, 'RRPONTSYD')}).</p>
    <div class="stat-grid"><div class="fx-hero"><span>Net liquidity</span><strong>$${number(d.value, 0)} bn</strong><small>${escape(d.date)} · 4w ${signed(d.change4w, 0)} · 13w ${signed(d.change13w, 0)} $bn</small>${spark(d.spark)}</div>
      <div class="fx-hero"><span>Correlation of weekly changes (2y)</span><strong>${d.corrGold == null ? '—' : signed(d.corrGold, 2)}</strong><small>with gold · S&amp;P 500 ${d.corrSpx == null ? '—' : signed(d.corrSpx, 2)}</small></div>
      <div class="fx-hero"><span>Macro regime</span><strong>${escape(d.regime)}</strong><small>rule-based, see legs below</small></div></div>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Leg</th><th>State</th><th>Input</th></tr></thead><tbody>
    ${d.legs.map(l => `<tr><td>${escape(l.label)}</td><td>${l.state ? escape(l.state) : '<span class="fx-chip" data-state="error">Unavailable</span>'}</td><td>${escape(l.input)}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">${escape(d.note)}</p>`;
}

function heatmapHtml(d, note) {
  if (!d) return na(note);
  const label = s => ANALYTICS.heatmapImpactLabels[s] || '';
  const day = iso => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
  return `<p class="mc-intro">This week's scheduled releases by currency and day. Colour = highest impact; ◆ = central bank rate decision. Hover a cell for the events.</p>
    <div class="fx-table-wrap"><table class="fx-table heatmap"><thead><tr><th>Currency</th>${d.days.map(x => `<th>${escape(day(x))}</th>`).join('')}</tr></thead><tbody>
    ${d.currencies.map(c => `<tr><td><strong>${escape(c)}</strong></td>${d.days.map(x => { const v = d.grid[c][x]; const tip = v.events.map(e => `${e.impact}: ${e.title}${e.actual ? ` (${e.actual} vs ${e.consensus || 'n/a'})` : ''}`).join('\n');
      return `<td class="heat-cell" data-heat="${v.score}" title="${escape(tip || 'No events')}">${v.cb ? '<span class="heat-cb" title="' + escape(v.cb) + '">◆</span> ' : ''}${v.count ? `${v.count} · ${label(v.score)}` : ''}</td>`; }).join('')}</tr>`).join('')}
    </tbody></table></div><p class="mc-meta">Week of ${escape(d.week)} (ForexFactory, archived ${escape(formatTimestamp(d.updatedAt))}). ${escape(d.note)}</p>`;
}

function releasesHtml(d, note) {
  if (!d) return na(note);
  if (!d.items?.length) return `<p class="accuracy-note">No ${escape(d.impacts.join('/'))}-impact releases in the last ${Math.round(d.lookbackHours / 24)} days.</p>`;
  return `<p class="mc-intro">Summary right after each ${escape(d.impacts.join('/'))}-impact release: actual vs consensus, surprise z-score, first-hour gold reaction.</p>
    <ul class="news-list">${d.items.map(s => { const f = s.facts; return `<li data-impact="${f.impact === 'High' ? 'high' : 'medium'}"><span class="news-impact">${escape(f.currency)}</span>
      <div><strong>${escape(f.title)}</strong> <small>${escape(formatTimestamp(f.date))} · ${f.z == null ? 'no z-score' : `z ${signed(f.z, 2)}`} · gold ${f.goldReaction == null ? 'reaction unavailable' : `${signed(f.goldReaction, 2)}% first hour`} · ${s.mode === 'ai' ? 'Gemini' : 'rule-based'}</small>
      ${claimsHtml(s.check, s.text, { source: 'figures: release data' })}${f.source ? `<small>${link(f.source, 'Source')}</small>` : ''}</div></li>`; }).join('')}</ul>`;
}

export async function renderAnalytics(force = false) {
  const flag = force ? ['--refresh'] : [];
  const jobs = [
    ['gold-drivers', flag, async r => { const why = await runFeed('why-gold', [], undefined, { cacheKey: 'why-gold', force }); set('mk-drivers-content', driversHtml(r.data, why.data, r.note)); }],
    ['cot', flag, r => set('mk-cot-content', cotHtml(r.data, r.note))],
    ['liquidity', flag, r => set('mk-liquidity-content', liquidityHtml(r.data, r.note))],
    ['heatmap', flag, r => set('mk-heatmap-content', heatmapHtml(r.data, r.note))],
    ['releases', [], r => set('mk-releases-content', releasesHtml(r.data, r.note))],
  ];
  // gold-drivers is drawn only once why-gold is in, so its saved copy is not painted early.
  await Promise.all(jobs.map(async ([name, args, draw]) => draw(await runFeed(name, args, undefined, { cacheKey: name, force, onCached: name === 'gold-drivers' ? undefined : draw }))));
}
