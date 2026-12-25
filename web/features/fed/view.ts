// Fed page: the AI brief (./brief.ts), policy rate, FOMC meetings, market pricing, the dual mandate, policy rules, projections,
// balance sheet, communication and gold on FOMC days. Every number comes from the `fed` feed (scripts/fed.py)
// with its FRED series; a section whose source failed says so instead of showing a guess.
import { $, setHtml } from '../../core/dom';
import { escape, formatTimestamp, number, signed } from '../../core/format';
import { runFeed } from '../../data/feed';
import { errorState } from '../../components/states';
import { sparkline } from '../../components/sparkline';
import { initFedBrief, renderFedBrief } from './brief';

let loaded = false;
let staleRetryTimer: ReturnType<typeof setTimeout> | null = null;
const na = (why?: string) => errorState(`Unavailable${why ? ` · ${why}` : ''}`, '#fed-refresh');
const link = (url: string, label: string) => url ? `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(label)}</a>` : escape(label);
const pct = (v: any, dp = 2) => v == null ? '—' : `${number(v, dp)}%`;
const bp = (v: any) => v == null ? '—' : `${v > 0 ? '+' : ''}${number(v, 0)} bp`;
const day = (iso: string) => iso ? new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '—';

function tile(label: string, value: string, meta: string, title = '') {
  return `<div class="home-tile"${title ? ` title="${escape(title)}"` : ''}><span class="home-tile-label">${escape(label)}</span><strong class="home-tile-value num">${value}</strong><span class="home-tile-meta">${meta}</span></div>`;
}

function nextFomc(m: any) {
  const today = new Date().toLocaleDateString('en-CA');
  const upcoming = [...(m?.upcoming || []), m?.next].filter((x: any) => x?.date && String(x.date).slice(0, 10) >= today);
  upcoming.sort((a: any, b: any) => String(a.date).localeCompare(String(b.date)));
  const next = upcoming[0];
  if (!next) return null;
  const days = Math.round((Date.parse(`${String(next.date).slice(0, 10)}T12:00:00`) - Date.parse(`${today}T12:00:00`)) / 86400000);
  return { next, days };
}

function heroHtml(d: any) {
  const p = d.policy, m = d.meetings, pr = d.pricing, core = d.mandate?.corePce, u = d.mandate?.unemployment;
  const move = p?.lastChange ? `Last move ${bp(p.lastChange.change * 100)} on ${day(p.lastChange.date)}` : 'No change on record';
  const meeting = nextFomc(m);
  return [
    p?.available ? tile('Target range', `${number(p.lower, 2)}–${number(p.upper, 2)}%`, escape(move)) : tile('Target range', 'unavailable', ''),
    p?.available ? tile('Effective rate', pct(p.effr), `Interest on reserves ${pct(p.iorb)} · ${escape(day(p.effrDate))}`) : tile('Effective rate', 'unavailable', ''),
    meeting ? tile('Next FOMC decision', escape(day(meeting.next.date)), `${meeting.days === 0 ? 'today' : `in ${meeting.days} day${meeting.days === 1 ? '' : 's'}`}${meeting.next.sep ? ' · with projections' : ''}`) : tile('Next FOMC decision', m?.last ? escape(day(m.last.date)) : 'unavailable', m?.last ? 'Last decision · next date not in the cached calendar' : ''),
    d.fedwatch?.available && d.fedwatch.next
      ? (() => {
          const next = d.fedwatch.next;
          const [label, value] = [['ease', next.ease], ['hold', next.hold], ['hike', next.hike]]
            .reduce((best: any, row: any) => row[1] > best[1] ? row : best);
          return tile('Next FOMC priced', `${number(value, 0)}% ${label}`, `${number(next.ease, 0)}% ease · ${number(next.hold, 0)}% hold · ${number(next.hike, 0)}% hike · ${escape(day(next.date))}`, d.fedwatch.note || '');
        })()
      : tile('Next FOMC priced', 'unavailable', d.fedwatch?.reason || ''),
    core ? tile('Core PCE inflation', pct(core.yoy), `${signed(core.gap, 2)} pp vs 2% target · ${escape(day(core.date))}`) : tile('Core PCE inflation', 'unavailable', ''),
    u ? tile('Unemployment', pct(u.rate, 1), `${u.gap == null ? 'natural rate unavailable' : `${signed(u.gap, 1)} pp vs natural rate`} · ${escape(day(u.date))}`) : tile('Unemployment', 'unavailable', ''),
  ].join('');
}

// Target range as a band, effective rate as a line, over the last ten years.
function rangeChart(h: any) {
  const upper = h?.upper || [], lower = h?.lower || [], effr = h?.effr || [];
  if (upper.length < 2) return '';
  const w = 720, ht = 180, padL = 34, padB = 20, padT = 8;
  const all = [...upper, ...lower, ...effr].map((r: any) => r[1]);
  const hi = Math.ceil(Math.max(...all)), lo = Math.floor(Math.min(0, ...all));
  const t0 = Date.parse(upper[0][0]), t1 = Date.parse(upper.at(-1)[0]);
  const x = (d: string) => padL + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (w - padL - 4);
  const y = (v: number) => padT + (1 - (v - lo) / (hi - lo || 1)) * (ht - padT - padB);
  const path = (rows: any[]) => rows.map((r, i) => `${i ? 'L' : 'M'}${x(r[0]).toFixed(1)} ${y(r[1]).toFixed(1)}`).join(' ');
  const band = `${path(upper)} ${[...lower].reverse().map((r: any) => `L${x(r[0]).toFixed(1)} ${y(r[1]).toFixed(1)}`).join(' ')} Z`;
  const ticks = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).filter(v => (hi - lo) <= 6 || v % 2 === 0);
  const years = [...new Set(upper.map((r: any) => r[0].slice(0, 4)))].filter((_, i, a) => i % 2 === 0 || i === a.length - 1) as string[];
  return `<svg class="fed-chart" viewBox="0 0 ${w} ${ht}" role="img" aria-label="Federal funds target range and effective rate, last ten years">
    ${ticks.map(v => `<line class="fed-grid" x1="${padL}" x2="${w - 4}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/><text class="fed-axis" x="${padL - 6}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end">${v}%</text>`).join('')}
    ${years.map(yr => `<text class="fed-axis" x="${x(`${yr}-01-01`).toFixed(1)}" y="${ht - 4}" text-anchor="middle">${yr}</text>`).join('')}
    <path class="fed-band" d="${band}"/><path class="fed-line" d="${path(effr)}"/></svg>
    <p class="mc-meta"><span class="fed-key fed-key-band"></span>Target range <span class="fed-key fed-key-line"></span>Effective rate · monthly, last 10 years</p>`;
}

function policyHtml(d: any) {
  const p = d.policy, r = d.rules, pr = d.pricing;
  if (!p?.available) return na(p?.reason);
  const rulesHtml = r?.available ? `<h4 class="section-subtitle">Policy rules</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Rule</th><th>Suggested rate</th><th>vs policy midpoint (${pct(r.inputs.policyMid, 3)})</th></tr></thead><tbody>
    ${r.rules.map((x: any) => `<tr><td>${escape(x.name)}</td><td>${pct(x.value)}${x.value < 0 ? ' <small>(floor 0%)</small>' : ''}</td><td data-dir="${Math.sign(x.vsPolicyBp || 0)}">${bp(x.vsPolicyBp)}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">Inputs: neutral real rate ${pct(r.inputs.rStar)} (${escape(r.inputs.rStarSource)}), core PCE ${pct(r.inputs.inflation)} (${escape(r.inputs.inflationDate.slice(0, 7))}), unemployment ${pct(r.inputs.unemployment, 1)} vs natural ${pct(r.inputs.natural, 1)}, output gap ${signed(r.inputs.outputGap, 2)}% by Okun's law. ${escape(r.note)}</p>`
    : na(r?.reason);
  const watch = d.fedwatch;
  const watchHtml = watch?.available ? `<h4 class="section-subtitle">Meeting odds</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Meeting</th><th>Ease</th><th>Hold</th><th>Hike</th><th>Most likely range</th><th>This meeting</th></tr></thead><tbody>
    ${watch.meetings.map((m: any) => {
      const likely = [...(m.ranges || [])].sort((a: any, b: any) => b.probability - a.probability)[0];
      return `<tr><td>${escape(day(m.date))}${m.sep ? '<small> · projections</small>' : ''}</td><td>${number(m.ease, 1)}%</td><td>${number(m.hold, 1)}%</td><td>${number(m.hike, 1)}%</td><td>${likely ? `${escape(likely.range)} · ${number(likely.probability, 1)}%` : '—'}</td><td data-dir="${Math.sign(m.changeBp || 0)}">${bp(m.changeBp)}</td></tr>`;
    }).join('')}</tbody></table></div>
    <p class="mc-meta">${escape(watch.note || '')}${watch.tradeDate ? ` Settlement ${escape(watch.tradeDate)}.` : ''}${watch.stale ? ' Stale snapshot.' : ''}</p>`
    : `<h4 class="section-subtitle">Meeting odds</h4>${na(watch?.reason || 'Meeting odds unavailable.')}`;
  const pricingHtml = pr?.available ? `<h4 class="section-subtitle">Cash-market check</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Tenor</th><th>Yield</th><th>Minus effective rate</th><th>As of</th></tr></thead><tbody>
    ${pr.tenors.map((t: any) => `<tr><td>${link(t.url, `${t.label} (${t.id})`)}</td><td>${pct(t.yield)}</td><td data-dir="${Math.sign(t.spreadBp)}">${bp(t.spreadBp)}</td><td>${escape(day(t.date))}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">${escape(pr.note)}</p>` : na(pr?.reason);
  return `<div class="fed-policy-top"><div>${rangeChart(p.history)}</div>
      <dl class="fed-facts"><div><dt>Target range</dt><dd>${number(p.lower, 2)}–${number(p.upper, 2)}%</dd></div>
      <div><dt>Effective rate</dt><dd>${pct(p.effr)} <small>${escape(day(p.effrDate))}</small></dd></div>
      <div><dt>Interest on reserves</dt><dd>${pct(p.iorb)}</dd></div>
      <div><dt>Last change</dt><dd>${p.lastChange ? `${bp(p.lastChange.change * 100)} <small>${escape(day(p.lastChange.date))}</small>` : '—'}</dd></div></dl></div>
    ${watchHtml}${pricingHtml}${rulesHtml}${meetingsHtml(d.meetings)}
    <p class="mc-meta">Sources: ${link(p.sources.upper, 'DFEDTARU')}, ${link(p.sources.lower, 'DFEDTARL')}, ${link(p.sources.effr, 'DFF')}, ${link(p.sources.iorb, 'IORB')}.</p>`;
}

function meetingsHtml(m: any) {
  if (!m?.available) return `<h4 class="section-subtitle">FOMC meetings</h4>${na(m?.reason)}`;
  return `<h4 class="section-subtitle">FOMC meetings</h4>
    <div class="fed-meetings">${m.upcoming.map((x: any, i: number) => `<div class="fed-meeting${i === 0 ? ' is-next' : ''}"><strong>${escape(day(x.date))}</strong><small>${x.sep ? 'Statement + projections' : 'Statement'}</small></div>`).join('')}</div>
    <p class="mc-meta">${escape(m.note)} Last decision: ${escape(day(m.last?.date))}. ${link(m.source, 'FOMC calendar')}.</p>`;
}

function mandateHtml(d: any) {
  const m = d.mandate;
  if (!m?.available) return na('Inflation and employment data unavailable.');
  const core = m.corePce, head = m.pce, u = m.unemployment;
  const inflation = core ? `<div class="fed-mandate-card"><h4>Price stability <small>target ${pct(m.target, 0)} PCE inflation</small></h4>
      <div class="fed-big">${pct(core.yoy)}<small>core PCE, year on year · ${escape(core.date.slice(0, 7))}</small></div>${sparkline(core.spark, { width: 260, height: 44, label: 'Core PCE inflation, 3 years' })}
      <dl class="fed-facts"><div><dt>3-month annualised</dt><dd>${pct(core.annualised3m)}</dd></div><div><dt>6-month annualised</dt><dd>${pct(core.annualised6m)}</dd></div>
      <div><dt>Headline PCE</dt><dd>${pct(head?.yoy)}</dd></div><div><dt>Gap to target</dt><dd>${signed(core.gap, 2)} pp</dd></div></dl>
      <p class="mc-meta">${link(core.url, 'PCEPILFE')} · ${head ? link(head.url, 'PCEPI') : ''}</p></div>` : `<div class="fed-mandate-card">${na('Core PCE unavailable.')}</div>`;
  const jobs = u ? `<div class="fed-mandate-card"><h4>Maximum employment <small>against CBO's natural rate</small></h4>
      <div class="fed-big">${pct(u.rate, 1)}<small>unemployment rate · ${escape(u.date.slice(0, 7))}</small></div>${sparkline(u.spark, { width: 260, height: 44, label: 'Unemployment rate, 3 years' })}
      <dl class="fed-facts"><div><dt>Natural rate</dt><dd>${pct(u.natural, 1)}</dd></div><div><dt>Gap</dt><dd>${u.gap == null ? '—' : `${signed(u.gap, 1)} pp`}</dd></div>
      <div><dt>12-month change</dt><dd>${u.change12m == null ? '—' : `${signed(u.change12m, 1)} pp`}</dd></div></dl>
      <p class="mc-meta">${link(u.url, 'UNRATE')} · ${link(u.naturalUrl, 'NROU')}</p></div>` : `<div class="fed-mandate-card">${na('Unemployment unavailable.')}</div>`;
  const expectations = m.expectations?.length ? `<h4 class="section-subtitle">Inflation expectations</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Measure</th><th>Latest</th><th>1-month change</th><th>As of</th></tr></thead><tbody>
    ${m.expectations.map((e: any) => `<tr><td>${link(e.url, `${e.label} (${e.id})`)}</td><td>${pct(e.value)}</td><td data-dir="${Math.sign(e.change1m || 0)}">${e.change1m == null ? '—' : `${signed(e.change1m, 2)} pp`}</td><td>${escape(day(e.date))}</td></tr>`).join('')}</tbody></table></div>` : '';
  return `<div class="fed-mandate">${inflation}${jobs}</div>${expectations}`;
}

function projectionsHtml(d: any) {
  const p = d.projections;
  if (!p?.available) return na('Summary of Economic Projections unavailable from FRED.');
  return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Median projection</th>${p.years.map((y: string) => `<th>${escape(y)}</th>`).join('')}<th>Longer run</th></tr></thead><tbody>
    ${p.rows.map((r: any) => `<tr><td>${link(r.url, `${r.label} (${r.id})`)}</td>${p.years.map((y: string) => `<td>${r.years[y] == null ? '—' : pct(r.years[y], 1)}</td>`).join('')}<td>${r.id === 'FEDTARMD' ? pct(p.longerRun, 1) : '—'}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">${escape(p.note)} Longer-run rate: ${link(p.longerRunUrl, 'FEDTARMDLR')}.</p>`;
}

function balanceHtml(d: any) {
  const b = d.balance;
  if (!b?.available) return na('Balance sheet data unavailable.');
  const money = (v: any) => v == null ? '—' : `$${number(v, 0)} bn`;
  const delta = (v: any) => v == null ? '—' : `${v > 0 ? '+' : ''}${number(v, 0)}`;
  return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Item</th><th>Latest</th><th>13 weeks</th><th>52 weeks</th><th>Peak</th><th>3 years</th></tr></thead><tbody>
    ${b.items.map((i: any) => `<tr><td>${link(i.url, `${i.label} (${i.id})`)}<br><small>${escape(day(i.date))}</small></td><td>${money(i.valueBn)}</td><td data-dir="${Math.sign(i.change13wBn || 0)}">${delta(i.change13wBn)}</td><td data-dir="${Math.sign(i.change52wBn || 0)}">${delta(i.change52wBn)}</td><td>${money(i.peakBn)}<br><small>${escape(day(i.peakDate))}</small></td><td>${sparkline(i.spark, { width: 140, height: 28, label: `${i.label}, 3 years` })}</td></tr>`).join('')}</tbody></table></div>
    <p class="mc-meta">${escape(b.note)} Net liquidity and its link to gold are on Markets & news → Liquidity & regime.</p>`;
}

function newsHtml(d: any) {
  const n = d.news;
  if (!n?.available) return na('Fed releases, speeches and calendar unavailable.');
  const list = (items: any[], empty: string) => items.length ? `<ul class="fed-list">${items.map((i: any) => `<li>${link(i.link, i.title)}<small>${escape(i.published ? formatTimestamp(i.published) : '')}</small></li>`).join('')}</ul>` : `<p class="mc-meta">${escape(empty)}</p>`;
  const upcoming = n.upcoming.length ? `<ul class="fed-list">${n.upcoming.map((e: any) => `<li><span>${escape(e.title)}</span><small>${escape(formatTimestamp(e.date))}${e.impact ? ` · ${escape(e.impact)} impact` : ''}</small></li>`).join('')}</ul>` : '<p class="mc-meta">No Fed events in the saved calendar week.</p>';
  return `<div class="fed-news"><div><h4 class="section-subtitle">Coming up</h4>${upcoming}</div>
    <div><h4 class="section-subtitle">Policy releases</h4>${list(n.releases, 'No recent policy releases in the feed.')}<p class="mc-meta">${link(n.sources.releases, 'Federal Reserve press releases')}</p></div>
    <div><h4 class="section-subtitle">Speeches</h4>${list(n.speeches, 'Speeches feed unavailable.')}<p class="mc-meta">${link(n.sources.speeches, 'Federal Reserve speeches')}</p></div></div>`;
}

function goldHtml(d: any) {
  const g = d.gold;
  if (!g?.available) return na(g?.reason);
  const row = (label: string, s: any) => `<tr><td>${escape(label)}</td><td>${s.n}</td><td>${s.avgAbsMove == null ? '—' : pct(s.avgAbsMove)}</td><td>${s.baselineAvgAbsMove == null ? '—' : pct(s.baselineAvgAbsMove)}</td><td>${s.upShare == null ? '—' : `${number(100 * s.upShare, 0)}%`}</td></tr>`;
  return `<p class="mc-intro">How much gold and the dollar moved on past FOMC decision days compared with an ordinary day.</p>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Market</th><th>Decision days</th><th>Average move</th><th>Average on any day</th><th>Share of up days</th></tr></thead><tbody>
    ${row('Gold (XAU/USD)', g.gold)}${row('Broad dollar index', g.usd)}</tbody></table></div>
    <p class="mc-meta">Recent decision days: ${(g.lastDates || []).map((x: string) => escape(day(x))).join(', ') || '—'}. ${escape(g.note || '')}</p>`;
}

export async function renderFed(force = false) {
  const status = $('fed-status');
  if (status) status.textContent = force || !loaded ? 'Loading Fed data from FRED and federalreserve.gov…' : '';
  if (!loaded) setHtml('fed-brief-content', '<p class="mc-meta">Reading the latest FOMC statements, minutes, Beige Book, speeches and Fed headlines…</p>');
  void renderFedBrief(force);
  const result = await runFeed('fed', force ? ['--refresh'] : [], undefined, { cacheKey: 'fed', onCached: draw });
  draw(result);
  if ((result.data?.needsRefresh || result.data?.stale || result.data?.building) && !staleRetryTimer) {
    staleRetryTimer = setTimeout(() => {
      staleRetryTimer = null;
      loaded = false;
      try { localStorage.removeItem('macroTerminal.lastGood.fed'); } catch {}
      void renderFed(false);
    }, 20000);
  }
}

function draw(r: any) {
  const status = $('fed-status');
  loaded = true;
  const observed = r.data?.policy?.date ? ` · FRED ${r.data.policy.date}` : '';
  if (status) status.textContent = r.data ? `${r.note ? `${r.note} · ` : ''}Updated ${formatTimestamp(r.data.generatedAt)}${observed}${r.data.missing?.length ? ` · ${r.data.missing.length} series unavailable` : ''}` : '';
  if (status && r.data?.missing?.length) status.title = `Unavailable: ${r.data.missing.join(', ')}`;
  const d = r.data;
  if (!d) {
    ['fed-policy-content', 'fed-mandate-content', 'fed-projections-content', 'fed-balance-content', 'fed-news-content', 'fed-gold-content'].forEach(id => setHtml(id, na(r.note)));
    setHtml('fed-hero', '');
    return;
  }
  setHtml('fed-hero', heroHtml(d));
  setHtml('fed-policy-content', policyHtml(d));
  setHtml('fed-mandate-content', mandateHtml(d));
  setHtml('fed-projections-content', projectionsHtml(d));
  setHtml('fed-balance-content', balanceHtml(d));
  setHtml('fed-news-content', newsHtml(d));
  setHtml('fed-gold-content', goldHtml(d));
}

export function initFed() {
  // Soft reload: serve cache immediately. Background --refresh is kicked by the feed runner when stale.
  // A forced live crawl often fails on Cloud Run (FRED blocked) and wiped the page before.
  $('fed-refresh')?.addEventListener('click', () => {
    loaded = false;
    try { localStorage.removeItem('macroTerminal.lastGood.fed'); } catch {}
    void renderFed(false);
  });
  initFedBrief();
}
