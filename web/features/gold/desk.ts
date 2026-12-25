// XAU/USD desk HTML: monthly v2 call plus the market feeds already used on Markets.
// Pure strings only. Missing feeds stay labelled unavailable; nothing is invented.
import { ANALYTICS } from '../../core/config';
import { escape, monthName, number, signed } from '../../core/format';

const DESK_ASSETS = ['real10', 'dollar', 'gvz', 'vix'];

function finite(n: any) {
  return n !== null && n !== undefined && Number.isFinite(Number(n));
}

function cmeFinite(n: any) {
  if (n === null || n === undefined) return false;
  if (typeof n === 'string' && n.trim() === '') return false;
  return Number.isFinite(Number(n));
}

function dailyGoldQuote(series: any, source: string, label: string) {
  if (series?.available && finite(series.value)) {
    return { value: Number(series.value), source, label, date: series.date || null, changes: series.changes || null };
  }
  return null;
}

export function pickGoldQuote(chart: any, cross: any) {
  const spot = dailyGoldQuote(cross?.gold, 'daily', `Daily close · ${cross?.gold?.date || 'XAUS'}`);
  if (chart && finite(chart.close) && !chart.stale) {
    return {
      value: Number(chart.close),
      source: 'live',
      label: `${chart.timeframe || 'chart'} · live feed`,
      date: spot?.date || null,
      changes: spot?.changes || cross?.goldFutures?.changes || null,
    };
  }
  const futures = dailyGoldQuote(
    cross?.goldFutures,
    'futures',
    `COMEX gold futures · ${cross?.goldFutures?.date || 'GC=F'}`,
  );
  if (spot && futures) return futures.date && spot.date && futures.date > spot.date ? futures : spot;
  return spot || futures || null;
}

function changeText(changes: any, key: string, kind = 'pct') {
  const v = changes?.[key];
  if (!finite(v)) return '—';
  return kind === 'abs' ? `${signed(v, 2)} pp` : `${signed(v, 2)}%`;
}

function pendingOrMissing(pending: boolean, note: string, label: string) {
  if (pending) return `<p class="gold-desk-wait">Loading ${escape(label)}…</p>`;
  return `<p class="gold-desk-wait">${escape(label)} unavailable${note ? ` · ${escape(note)}` : ''}</p>`;
}

function ruleHtml(rule: any, live: any) {
  if (!rule) {
    return live?.model === 'v2'
      ? pendingOrMissing(false, live?.reason || '', 'Monthly rule')
      : pendingOrMissing(false, '', 'Monthly rule');
  }
  if (rule.close != null || rule.sma != null || rule.trendUp != null) {
    const trendHit = rule.trendUp === true;
    const bothHit = rule.realAndDollarFell === true;
    const long = rule.pos === 1;
    const row = (name: string, value: string, meta: string, hit: boolean | null) => {
      const tilt = hit == null ? 'neutral' : hit ? 'support' : 'pressure';
      const label = hit == null ? 'Reading' : hit ? 'Triggered' : 'Not triggered';
      return `<div class="gold-driver-row" data-tilt="${tilt}">
        <div class="gold-driver-name">${escape(name)}</div>
        <div class="gold-driver-value">${value}</div>
        <div class="gold-driver-meta">${escape(meta)}</div>
        <div class="gold-driver-tilt">${label}</div>
      </div>`;
    };
    return `<div class="gold-drivers">
      <div class="gold-drivers-label">Monthly rule · as of ${escape(monthName(rule.asOf || rule.month))}</div>
      ${row('Gold vs 10-month average', `${number(rule.close)} <span class="gold-rule-vs">vs ${number(rule.sma)}</span>`,
        trendHit ? 'Above the average: trend leg is on' : 'Below the average: trend leg is off', trendHit)}
      ${row('10-year real yield, month change', `${signed(rule.realChg, 2)} pp`,
        finite(rule.realChg) && rule.realChg < 0 ? 'Falling real yield helps the second leg' : 'Real yield did not fall',
        finite(rule.realChg) ? rule.realChg < 0 : null)}
      ${row('Broad dollar, month change', `${signed(rule.usdChg, 2)}%`,
        finite(rule.usdChg) && rule.usdChg < 0 ? 'Softer dollar helps the second leg' : 'Dollar did not fall',
        finite(rule.usdChg) ? rule.usdChg < 0 : null)}
      ${row('Real yield and dollar both fell', bothHit ? 'Yes' : 'No',
        long ? 'Long: trend or both falling' : 'Need the trend, or both falling together', bothHit || trendHit)}
    </div>`;
  }
  if (rule.pos != null) {
    return `<div class="gold-drivers"><div class="gold-drivers-label">Monthly rule</div>
      <div class="gold-driver-row" data-tilt="${rule.pos ? 'support' : 'pressure'}">
        <div class="gold-driver-name">12-month momentum</div>
        <div class="gold-driver-value">${rule.pos ? 'Long' : 'Cash'}</div>
        <div class="gold-driver-meta">Parameter-free rule</div>
        <div class="gold-driver-tilt">${rule.pos ? 'Triggered' : 'Not triggered'}</div>
      </div></div>`;
  }
  if (rule.net != null) {
    return `<div class="gold-drivers"><div class="gold-drivers-label">Monthly rule</div>
      <div class="gold-driver-row">
        <div class="gold-driver-name">Driver composite</div>
        <div class="gold-driver-value">${signed(rule.net, 2)}</div>
        <div class="gold-driver-meta">Equal-weight signed z-scores</div>
        <div class="gold-driver-tilt">${rule.net > 0 ? 'Long' : rule.net < 0 ? 'Short' : 'Flat'}</div>
      </div></div>`;
  }
  return pendingOrMissing(false, rule.reason || '', 'Monthly rule');
}

const MACRO_LEGS = [
  { id: 'liquidity', tail: 'expanding', head: 'draining' },
  { id: 'real', tail: 'falling', head: 'rising' },
  { id: 'dollar', tail: 'weaker', head: 'stronger' },
];

function macroDirectionHtml(liq: any, pending: boolean, note: string) {
  if (pending && !liq) return `<section class="gold-desk-block"><h3 class="gold-desk-title">Macro direction</h3>${pendingOrMissing(true, '', 'Macro direction')}</section>`;
  const legs = MACRO_LEGS.map(spec => {
    const leg = (liq?.legs || []).find((x: any) => x.id === spec.id);
    return leg?.state ? { ...spec, ...leg } : null;
  }).filter(Boolean) as Array<{ id: string; tail: string; head: string; label: string; state: string; input?: string }>;
  if (!liq?.available || legs.length < 2) {
    return `<section class="gold-desk-block"><h3 class="gold-desk-title">Macro direction</h3>${pendingOrMissing(false, liq?.reason || note, 'Macro direction')}</section>`;
  }
  const tail = legs.filter(leg => leg.state === leg.tail).length;
  const head = legs.filter(leg => leg.state === leg.head).length;
  const lean = tail >= 2 && tail > head ? 'Bullish' : head >= 2 && head > tail ? 'Bearish' : 'Mixed';
  const tilt = lean === 'Bullish' ? 'support' : lean === 'Bearish' ? 'pressure' : 'neutral';
  const rows = legs.map(leg => {
    const rowTilt = leg.state === leg.tail ? 'support' : leg.state === leg.head ? 'pressure' : 'neutral';
    const leanLabel = rowTilt === 'support' ? 'Tailwind' : rowTilt === 'pressure' ? 'Headwind' : 'Neutral';
    return `<div class="gold-driver-row" data-tilt="${rowTilt}">
        <div class="gold-driver-name">${escape(leg.label)}</div>
        <div class="gold-driver-value">${escape(leg.state)}</div>
        <div class="gold-driver-meta">${escape(leg.input || '')}</div>
        <div class="gold-driver-tilt">${leanLabel}</div>
      </div>`;
  }).join('');
  return `<section class="gold-desk-block">
      <h3 class="gold-desk-title">Macro direction</h3>
      <div class="gold-macro-lean" data-tilt="${tilt}">
        <strong>${lean}</strong>
        <span>${escape(liq.date || '')} · liquidity, real yields, and the dollar</span>
      </div>
      <div class="gold-drivers">${rows}</div>
      <p class="mc-meta">Descriptive macro lean from the same regime legs. It does not change the monthly long or cash call.</p>
    </section>`;
}

function fairHtml(drivers: any, pending: boolean, note: string) {
  if (pending && !drivers) return pendingOrMissing(true, '', 'Fair value');
  const f = drivers?.fairValue;
  if (!f?.available) return `<p class="gold-desk-wait">Fair value unavailable${f?.reason || note ? ` · ${escape(f?.reason || note)}` : ''}</p>`;
  const weak = f.r2 < ANALYTICS.fairValueMinR2;
  return `<div class="stat-grid gold-desk-stats">
      <div class="fx-hero"><span>Daily gold</span><strong>${number(f.gold, 2)}</strong><small>${escape(f.date || '')} · 10y real yield ${number(f.realYield, 2)}%</small></div>
      <div class="fx-hero"><span>Real-rate fair value</span><strong>${number(f.fair, 2)}</strong><small>slope ${signed(f.slope, 1)} $/pp · R² ${number(f.r2, 3)} · ${f.n} days</small></div>
      <div class="fx-hero"><span>Gap to fair value</span><strong data-dir="${Math.sign(f.gap || 0)}">${signed(f.gap, 2)}</strong><small>${signed(f.gapPct, 2)}% · z ${f.z == null ? '—' : signed(f.z, 2)}</small></div>
    </div>
    ${weak ? `<p class="fx-warn">Fit is weak (R² ${number(f.r2, 3)} &lt; ${ANALYTICS.fairValueMinR2}): since 2022 central-bank buying has broken the gold/real-rate link, so the gap is not a valuation signal.</p>` : ''}
    <p class="mc-meta">Descriptive rolling fit of gold on the 10-year TIPS yield. Not a forecast or a price target.</p>`;
}

function ratioHtml(cross: any) {
  const r = (cross?.ratios || []).find((x: any) => x.id === 'copper_gold');
  if (!r) return '';
  if (!r.available) return `<p class="gold-desk-wait">Copper / gold ratio unavailable${r.reason ? ` · ${escape(r.reason)}` : ''}</p>`;
  return `<div class="fx-hero gold-desk-ratio"><span>${escape(r.name)}</span><strong>${number(r.value, 3)}</strong>
    <small>${escape(r.date || '')} · 1w ${changeText(r.changes, '1w')} · 1m ${changeText(r.changes, '1m')} · ${r.percentile}th percentile of ${Math.round((r.percentileDays || 0) / 365)}y · ${escape(r.note || '')}</small></div>`;
}

function assetsHtml(cross: any, pending: boolean, note: string) {
  if (pending && !cross) return pendingOrMissing(true, '', 'Gold market context');
  if (!cross) return pendingOrMissing(false, note, 'Gold market context');
  const rows = DESK_ASSETS.map(id => (cross.assets || []).find((a: any) => a.id === id)).filter(Boolean);
  if (!rows.length) return pendingOrMissing(false, note, 'Gold market context');
  return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Market</th><th>Last</th><th>1w</th><th>1m</th><th>Corr. to gold</th></tr></thead><tbody>
    ${rows.map((a: any) => a.available
      ? `<tr><td><strong>${escape(a.name)}</strong><small>${escape(a.date || '')}</small></td>
          <td class="fx-num">${number(a.value, a.value > 100 ? 2 : 2)}</td>
          <td class="fx-num" data-dir="${Math.sign(a.changes?.['1w'] || 0)}">${changeText(a.changes, '1w', a.changeKind)}</td>
          <td class="fx-num" data-dir="${Math.sign(a.changes?.['1m'] || 0)}">${changeText(a.changes, '1m', a.changeKind)}</td>
          <td class="fx-num">${a.goldCorr == null ? '—' : signed(a.goldCorr, 2)}</td></tr>`
      : `<tr><td><strong>${escape(a.name)}</strong></td><td colspan="4">${escape(a.reason || 'unavailable')}</td></tr>`).join('')}
  </tbody></table></div>
  <p class="mc-meta">Daily closes. Correlation is the 60-day correlation of daily returns with XAU/USD. Descriptive only.</p>`;
}

function cotHtml(cot: any, pending: boolean, note: string) {
  if (pending && !cot) return pendingOrMissing(true, '', 'Gold positioning');
  const m = (cot?.markets || []).find((x: any) => x.asset === 'XAU');
  if (!m) return pendingOrMissing(false, note, 'Gold positioning');
  if (!m.available) return pendingOrMissing(false, m.reason || note, 'Gold positioning');
  return `<div class="stat-grid gold-desk-stats">
      <div class="fx-hero"><span>Speculator net</span><strong>${number(m.net, 0)}</strong><small>${escape(m.date || cot.asOf || '')} · ${m.netPctOi == null ? '—' : `${signed(m.netPctOi, 1)}% of open interest`}</small></div>
      <div class="fx-hero"><span>3-year percentile</span><strong>${m.percentile}</strong><small>1w ${signed(m.change1w, 0)}${m.flag ? ` · ${escape(m.flag)}` : ''}</small></div>
    </div>
    <p class="mc-meta">CFTC non-commercial net futures. Flags at ≥${cot.high} crowded long and ≤${cot.low} crowded short. Extremes can persist.</p>`;
}

function cmeHtml(cme: any, pending: boolean, note: string) {
  if (pending && !cme) return pendingOrMissing(true, '', 'COMEX gold futures');
  if (!cme?.available) return pendingOrMissing(false, cme?.reason || note, 'COMEX gold futures');
  const liq = cme.liquid || {};
  const rollKnown = cme.quotesAvailable !== false && (cme.roll === true || cme.roll === false);
  const roll = !rollKnown
    ? 'unavailable'
    : cme.roll
      ? `Roll · nearest ${cme.nearest?.code || cme.nearest?.month || 'month'} · liquid ${liq.code || liq.month || 'month'}`
      : 'Front month is liquid';
  const rollLabel = !rollKnown ? 'unavailable' : cme.roll ? 'Roll' : 'No roll';
  const tiles = `<div class="stat-grid gold-desk-stats">
      <div class="fx-hero"><span>Liquid month</span><strong>${escape(liq.code || '—')}</strong><small>${escape(liq.month || '')}</small></div>
      <div class="fx-hero"><span>Delayed last</span><strong>${cmeFinite(liq.last) ? number(liq.last, 2) : 'unavailable'}</strong><small>${escape(cme.quoteDelay || '10 minutes')} delayed · ${escape(cme.quoteTradeDate || '')}</small></div>
      <div class="fx-hero"><span>Settlement</span><strong>${cmeFinite(liq.settle) ? number(liq.settle, 2) : 'unavailable'}</strong><small>${escape(cme.settlementTradeDate || '')}</small></div>
      <div class="fx-hero"><span>Volume</span><strong>${cmeFinite(liq.volume) ? number(liq.volume, 0) : 'unavailable'}</strong><small>contracts</small></div>
      <div class="fx-hero"><span>Open interest</span><strong>${cmeFinite(liq.openInterest) ? number(liq.openInterest, 0) : 'unavailable'}</strong><small>prior session on the settlement report</small></div>
      <div class="fx-hero"><span>Roll</span><strong>${escape(rollLabel)}</strong><small>${escape(roll)}</small></div>
    </div>`;
  const rows = (cme.curve || []).map((r: any) => `<tr>
      <td><strong>${escape(r.code || r.month || '')}</strong><small>${escape(r.month || '')}</small></td>
      <td class="fx-num">${cmeFinite(r.last) ? number(r.last, 2) : 'unavailable'}</td>
      <td class="fx-num">${cmeFinite(r.settle) ? number(r.settle, 2) : 'unavailable'}</td>
      <td class="fx-num">${cmeFinite(r.volume) ? number(r.volume, 0) : 'unavailable'}</td>
      <td class="fx-num">${cmeFinite(r.openInterest) ? number(r.openInterest, 0) : 'unavailable'}</td>
      <td>${escape(r.lastTradeDate || '—')}</td>
    </tr>`).join('');
  const stale = cme.stale ? ' · stale snapshot' : '';
  return `${tiles}
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Month</th><th>Last</th><th>Settle</th><th>Volume</th><th>Open interest</th><th>Last trade</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="mc-meta">${escape(cme.note || '')}${escape(stale)}</p>`;
}

function liquidityHtml(liq: any, pending: boolean, note: string) {
  if (pending && !liq) return pendingOrMissing(true, '', 'Net liquidity');
  if (!liq?.available) return pendingOrMissing(false, liq?.reason || note, 'Net liquidity');
  return `<div class="stat-grid gold-desk-stats">
      <div class="fx-hero"><span>Net liquidity</span><strong>$${number(liq.value, 0)} bn</strong><small>${escape(liq.date || '')} · 4w ${signed(liq.change4w, 0)} · 13w ${signed(liq.change13w, 0)} $bn</small></div>
      <div class="fx-hero"><span>Correlation with gold</span><strong>${liq.corrGold == null ? '—' : signed(liq.corrGold, 2)}</strong><small>weekly changes, 2 years</small></div>
      <div class="fx-hero"><span>Macro regime</span><strong>${escape(liq.regime || '—')}</strong><small>rule-based gold tailwind / headwind legs</small></div>
    </div>`;
}

function decompHtml(drivers: any, pending: boolean, note: string) {
  if (pending && !drivers) return pendingOrMissing(true, '', 'Daily move');
  const x = drivers?.decomposition;
  if (!x?.available) return pendingOrMissing(false, x?.reason || note, 'Daily move');
  return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Driver</th><th>Change</th><th>Beta</th><th>Contribution</th></tr></thead><tbody>
      ${x.drivers.map((r: any) => `<tr><td>${escape(r.name)} (${escape(r.series)})</td><td>${signed(r.change, 3)} ${escape(r.unit)}</td><td>${signed(r.beta, 2)}</td><td data-dir="${Math.sign(r.contribution)}">${signed(r.contribution, 2)}%</td></tr>`).join('')}
      <tr><td>Unexplained (flows, news, positioning)</td><td>—</td><td>—</td><td data-dir="${Math.sign(x.unexplained)}">${signed(x.unexplained, 2)}%</td></tr>
      <tr><td><strong>Gold daily move</strong></td><td>—</td><td>—</td><td><strong>${signed(x.goldMove, 2)}%</strong></td></tr>
    </tbody></table></div>
    <p class="mc-meta">${escape(x.date || '')}. ${escape(x.note || '')} R² ${number(x.r2, 2)} over ${x.n} days. ETF flows: unavailable (${escape(x.flows?.reason || 'not in the model')}).</p>`;
}

export function goldDeskHtml(input: any) {
  const live = input.live || {};
  const quote = pickGoldQuote(input.chart, input.cross);
  const moves = quote?.changes || (input.cross?.gold?.available ? input.cross.gold.changes : null);
  const month = monthName(live.month);
  const priceLine = quote ? `${number(quote.value)} <span class="gold-price-unit">USD / oz</span>` : '—';
  const feedLine = quote ? escape(quote.label) : 'Waiting for gold feed';
  const moveLine = moves
    ? `1d ${changeText(moves, '1d')} · 1w ${changeText(moves, '1w')} · 1m ${changeText(moves, '1m')}`
    : input.pending?.cross ? 'Loading daily moves…' : 'Daily moves unavailable';
  const pending = input.pending || {};
  const notes = input.notes || {};

  return `<article class="gold-relative-card">
    <header class="gold-hero">
      <div class="gold-hero-main">
        <div class="gold-hero-symbol">XAU/USD</div>
        <div class="gold-hero-price">${priceLine}</div>
        <div class="gold-hero-feed">${feedLine}</div>
        <div class="gold-hero-moves">${escape(moveLine)}</div>
      </div>
      <div class="gold-hero-bias">
        <div class="gold-hero-month">${escape(month)}</div>
        <div class="gold-hero-stance ${escape(live.pill || 'bg-neutral')}">${escape(live.label || 'UNAVAILABLE')}</div>
        <div class="gold-hero-score">Gold bias v2${live.ruleLabel ? ` · ${escape(live.ruleLabel)}` : ''}</div>
        <div class="gold-hero-feed">${live.pos == null ? 'Not tracked' : 'Tracked in Accuracy'}</div>
      </div>
    </header>
    <p class="gold-hero-desc">${escape(live.desc || '')}</p>
    <p class="gold-hero-why">${escape(live.reason || '')}</p>
    ${ruleHtml(input.rule, live)}
    ${macroDirectionHtml(input.liquidity, !!pending.liquidity, notes.liquidity || '')}
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">COMEX gold futures</h3>
      ${cmeHtml(input.cme, !!pending.cme, notes.cme || '')}
    </section>
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">Relative value</h3>
      ${fairHtml(input.drivers, !!pending.drivers, notes.drivers || '')}
      ${ratioHtml(input.cross)}
    </section>
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">Gold market context</h3>
      ${assetsHtml(input.cross, !!pending.cross, notes.cross || '')}
    </section>
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">Positioning and liquidity</h3>
      ${cotHtml(input.cot, !!pending.cot, notes.cot || '')}
      ${liquidityHtml(input.liquidity, !!pending.liquidity, notes.liquidity || '')}
    </section>
    <section class="gold-desk-block">
      <h3 class="gold-desk-title">Latest daily move</h3>
      ${decompHtml(input.drivers, !!pending.drivers, notes.drivers || '')}
    </section>
    <footer class="gold-relative-footer">
      <div class="gold-relative-notes"><span>Descriptive market context. The monthly call is long or cash; v2 never shorts.</span></div>
      <button id="relative-open-gold" class="btn-secondary">Open chart</button>
    </footer>
  </article>`;
}
