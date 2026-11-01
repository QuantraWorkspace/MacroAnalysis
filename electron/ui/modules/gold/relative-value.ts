// @ts-nocheck
import { $ } from '../core/dom';
import { dateLabel, escape, fmt, monthName, number } from '../core/format';
import { showToast } from '../core/notifications';
import { renderSourceStatus } from '../core/sources';
import { state, terminalInsights } from '../core/state';
import { GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, freezeGoldBiasSnapshot, goldBiasReason, tipsBenchmark } from './bias';
import { deltaLabel, getLatestIndicatorPair } from '../macro/calculations';
import { switchView } from '../shell/navigation';
import { runFeed } from '../core/feed';

const V2_LABEL = { MOM_LF: '12-month momentum, long or cash', TREND_or_RYUSD_LF: 'Trend or falling real yield and dollar, long or cash', V2_COMPOSITE_LS: 'Driver composite, long or short' };

export function liveModelHtml(d) {
  if (!d?.available) return `<span class="fx-chip" data-state="error">v2 unavailable</span> ${escape(d?.reason || 'Not built yet')}`;
  const k = d.decision.v2Model, m = d.models[k], c = d.current[k] || {};
  const stance = c.pos == null ? (c.net == null ? 'Unavailable' : c.net > 0 ? 'Long' : c.net < 0 ? 'Short' : 'Flat') : c.pos ? 'Long gold' : 'Cash (no long signal)';
  const live = d.decision.live === 'v2';
  return `<span class="fx-chip" data-state="${live ? 'ok' : 'warning'}">${live ? 'Live model: v2' : 'v2 experimental'}</span> <strong>${escape(stance)}</strong> for ${escape(monthName(d.month))} · ${escape(V2_LABEL[k] || k)}
    <small>Out of sample ${escape(m.fromMonth)}–${escape(m.toMonth)}: Sharpe ${number(m.strategy.sharpeAnn, 2)} vs ${number(m.buyHold.sharpeAnn, 2)} buy-and-hold, max drawdown ${number(m.strategy.maxDrawdownPct, 1)}% vs ${number(m.buyHold.maxDrawdownPct, 1)}%, deflated Sharpe ${number(m.deflated.probability, 2)}. ${escape(d.decision.framing || '')} ${live ? 'The v1 score below is kept for reference and is what the Accuracy ledger tracks.' : ''}</small>`;
}

async function renderLiveModel() {
  const el = $('gold-live-model');
  if (!el) return;
  try { const r = await runFeed('gold-bias-v2', [], undefined, { cacheKey: 'gold-bias-v2' }); el.innerHTML = liveModelHtml(r.data || { reason: r.note }); }
  catch (e) { el.innerHTML = liveModelHtml({ reason: String(e?.message || e) }); }
}

function renderExogenous() {
  const market = terminalInsights.gold;
  const last = market?.candles?.at(-1);
  const bias = computeGoldMonthlyBias();
  freezeGoldBiasSnapshot(bias);
  const month = monthName(bias.month);
  const scoreText = bias.net === null ? '—' : `${bias.net >= 0 ? '+' : ''}${number(bias.net, 1)}`;
  const priceLine = last
    ? `${number(last.close)} <span class="gold-price-unit">USD / oz</span>`
    : '—';
  const feedLine = last
    ? `${escape(market.timeframe)} · ${market.stale ? 'stale feed' : 'live feed'}`
    : 'Waiting for gold feed';

  const vintage = bias.vintage || bias.month;
  const driverRows = GOLD_BIAS_DRIVERS.map(id => {
    const source = DATA.series.find(s => s.id === id);
    const tip = id === 'tips' ? tipsBenchmark() : null;
    if (!source && !tip) return '';
    const pts = source ? source.points.filter(p => p[0].slice(0, 7) <= vintage) : [];
    const last = pts.length ? pts[pts.length - 1] : null;
    const prev = pts.length > 1 ? pts[pts.length - 2] : null;
    const delta = last && prev ? last[1] - prev[1] : null;
    const name = source ? source.name : '10-year TIPS real yield';
    const valueText = source && last
      ? escape(fmt(source, last[1]))
      : tip
        ? `${number(tip.value, 2)}%`
        : '—';
    const metaText = last
      ? `${escape(dateLabel(last[0]))}${source && delta !== null ? ` · ${escape(deltaLabel(source, delta))}` : tip?.status ? ` · ${escape(tip.status)}` : ''}`
      : tip?.status ? escape(tip.status) : '—';
    const item = bias.items.find(x => x.id === id);
    const tilt = item
      ? item.score > 0.5 ? 'support' : item.score < -0.5 ? 'pressure' : 'neutral'
      : 'neutral';
    const tiltLabel = tilt === 'support' ? 'Supports' : tilt === 'pressure' ? 'Pressures' : 'Neutral';
    return `<div class="gold-driver-row" data-tilt="${tilt}">
      <div class="gold-driver-name">${escape(name)}${id === 'tips' || id === 'usd' ? `<span class="date-sub">${id === 'tips' ? 'Primary · real yield' : 'Primary · dollar'}</span>` : ''}</div>
      <div class="gold-driver-value">${valueText}</div>
      <div class="gold-driver-meta">${metaText}</div>
      <div class="gold-driver-tilt">${tiltLabel}</div>
    </div>`;
  }).join('');

  const funds = getLatestIndicatorPair('fedfunds').curr;
  const scenarioNote = state.exoSpreadShift
    ? `Rate scenario ${state.exoSpreadShift > 0 ? '+' : ''}${state.exoSpreadShift} bps · Fed Funds ${funds === null ? '—' : number(funds) + '%'} → ${funds === null ? '—' : number(funds + state.exoSpreadShift / 100) + '%'}`
    : '';

  $('exo-pairs-container').innerHTML = `
    <article class="gold-relative-card">
      <header class="gold-hero">
        <div class="gold-hero-main">
          <div class="gold-hero-symbol">XAU/USD</div>
          <div class="gold-hero-price">${priceLine}</div>
          <div class="gold-hero-feed">${feedLine}</div>
        </div>
        <div class="gold-hero-bias">
          <div class="gold-hero-month">${escape(month)}</div>
          <div class="gold-hero-stance ${bias.pill}">${escape(bias.label)}</div>
          <div class="gold-hero-score">Score ${scoreText}${bias.strength ? ` · ${escape(bias.strength)}` : ''}</div>
          <div class="gold-hero-feed">${bias.freezeEligible ? 'Tracked in Accuracy' : 'Display only · needs medium+'}</div>
        </div>
      </header>
      <p class="gold-live-model mc-meta" id="gold-live-model">Loading live model…</p>
      <p class="gold-hero-desc"><strong>v1 (in-sample-tuned):</strong> ${escape(bias.desc)}</p>
      <p class="gold-hero-why">${escape(goldBiasReason(bias.items))}</p>
      <div class="gold-drivers">
        <div class="gold-drivers-label">US drivers · as of ${escape(monthName(bias.vintage || bias.month))}</div>
        ${driverRows || '<div class="gold-driver-empty">No driver readings at this cutoff.</div>'}
      </div>
      <footer class="gold-relative-footer">
        <div class="gold-relative-notes">
          ${scenarioNote ? `<span>${escape(scenarioNote)}</span>` : `<span>Month-start vintage · drivers through ${escape(monthName(bias.vintage || bias.month))}</span>`}
        </div>
        <button id="relative-open-gold" class="btn-secondary">Open chart</button>
      </footer>
    </article>`;
  $('relative-open-gold').addEventListener('click', () => switchView('technical'));
  renderLiveModel();
  renderSourceStatus();
}

function initGoldControls() {
    // Gold policy-rate scenario slider
    const exoSlider = $('exo-spread-slider');
    const exoVal = $('exo-spread-val');
    const exoReset = $('exo-reset-btn');
  
    if (exoSlider && exoVal) {
      exoSlider.addEventListener('input', () => {
        state.exoSpreadShift = parseInt(exoSlider.value);
        exoVal.textContent = `${state.exoSpreadShift >= 0 ? '+' : ''}${state.exoSpreadShift} bps`;
        renderExogenous();
      });
    }
  
    if (exoReset) {
      exoReset.addEventListener('click', () => {
        state.exoSpreadShift = 0;
        exoSlider.value = 0;
        exoVal.textContent = '0 bps';
        renderExogenous();
        showToast('Policy-rate scenario reset', 'refresh-cw');
      });
    }
}

export { initGoldControls, renderExogenous };
