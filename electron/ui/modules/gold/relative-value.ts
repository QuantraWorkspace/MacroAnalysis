// @ts-nocheck
import { $ } from '../core/dom';
import { dateLabel, escape, fmt, monthName, number } from '../core/format';
import { showToast } from '../core/notifications';
import { renderSourceStatus } from '../core/sources';
import { state, terminalInsights } from '../core/state';
import { GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, freezeGoldBiasSnapshot, goldBiasReason, tipsBenchmark } from './bias';
import { deltaLabel, getLatestIndicatorPair, summary } from '../macro/calculations';
import { switchView } from '../shell/navigation';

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

  const driverRows = GOLD_BIAS_DRIVERS.map(id => {
    const source = DATA.series.find(s => s.id === id);
    const tip = id === 'tips' ? tipsBenchmark() : null;
    if (!source && !tip) return '';
    const reading = source ? summary(source) : { last: tip ? [tip.date || `${state.cutoff}-01`, tip.value] : null, delta: null };
    const name = source ? source.name : '10-year TIPS real yield';
    const valueText = source && reading.last
      ? escape(fmt(source, reading.last[1]))
      : tip
        ? `${number(tip.value, 2)}%`
        : '—';
    const metaText = reading.last
      ? `${escape(dateLabel(reading.last[0]))}${source && reading.delta !== null ? ` · ${escape(deltaLabel(source, reading.delta))}` : tip?.status ? ` · ${escape(tip.status)}` : ''}`
      : '—';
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
          <div class="gold-hero-score">Score ${scoreText}</div>
        </div>
      </header>
      <p class="gold-hero-desc">${escape(bias.desc)}</p>
      <p class="gold-hero-why">${escape(goldBiasReason(bias.items))}</p>
      <div class="gold-drivers">
        <div class="gold-drivers-label">US drivers</div>
        ${driverRows || '<div class="gold-driver-empty">No driver readings at this cutoff.</div>'}
      </div>
      <footer class="gold-relative-footer">
        <div class="gold-relative-notes">
          ${scenarioNote ? `<span>${escape(scenarioNote)}</span>` : '<span>Bias uses current calendar month · driver dates can lag</span>'}
        </div>
        <button id="relative-open-gold" class="btn-secondary">Open chart</button>
      </footer>
    </article>`;
  $('relative-open-gold').addEventListener('click', () => switchView('technical'));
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
