// @ts-nocheck
// Market-implied context from free FRED series (scripts/market_context.py). Descriptive only.
import { $ } from '../core/dom';
import { escape, formatTimestamp, number } from '../core/format';

const GOLD_LINK = {
  real_yield_10y: 'Gold driver: higher real yields raise the cost of holding gold.',
  usd_daily: 'Gold driver: a firmer dollar usually weighs on XAU/USD.',
  breakeven_10y: 'Inflation expectations; feeds into real yields.',
};

function signed(value, decimals) {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${value > 0 ? '+' : ''}${number(value, decimals)}`;
}

function tone(z) {
  if (z == null) return '';
  if (z >= 1.5) return 'High vs 5y';
  if (z <= -1.5) return 'Low vs 5y';
  return 'Normal range';
}

function card(m) {
  const decimals = m.unit === 'index' && Math.abs(m.value) > 20 ? 1 : m.unit === 'k' ? 0 : 2;
  const unit = m.unit === 'index' ? '' : m.unit === 'k' ? 'k' : m.unit === 'pp' ? ' pp' : '%';
  if (m.status === 'refresh_failed' || m.value == null) {
    return `<article class="mc-card" data-state="error"><header><span class="mc-name">${escape(m.name)}</span><span class="source-status" data-state="warning">Download failed</span></header>
      <p class="mc-error">${escape(m.error || 'Unavailable')} · no value shown rather than a stale guess.</p>
      <a href="${escape(m.url)}" target="_blank" rel="noopener noreferrer">FRED · ${escape(m.seriesId)}</a></article>`;
  }
  const stale = m.status === 'stale';
  return `<article class="mc-card">
    <header><span class="mc-name">${escape(m.name)}</span>${stale ? '<span class="source-status" data-state="warning">Stale</span>' : `<span class="mc-tone">${escape(tone(m.zscore))}</span>`}</header>
    <div class="mc-value">${number(m.value, decimals)}<small>${escape(unit)}</small></div>
    <dl class="mc-stats">
      <div><dt>1m</dt><dd data-dir="${Math.sign(m.change1m || 0)}">${signed(m.change1m, decimals)}</dd></div>
      <div><dt>3m</dt><dd data-dir="${Math.sign(m.change3m || 0)}">${signed(m.change3m, decimals)}</dd></div>
      <div><dt>z (5y)</dt><dd>${signed(m.zscore, 2)}</dd></div>
      <div><dt>Pctile</dt><dd>${m.percentile == null ? '—' : `${number(m.percentile, 0)}`}</dd></div>
    </dl>
    <p class="mc-meta">As of ${escape(m.date)} · ${escape(m.frequency)} · rising = ${escape(m.rising.toLowerCase())}</p>
    ${GOLD_LINK[m.id] ? `<p class="mc-gold">${escape(GOLD_LINK[m.id])}</p>` : ''}
    <a class="mc-link" href="${escape(m.url)}" target="_blank" rel="noopener noreferrer">FRED · ${escape(m.seriesId)}</a>
  </article>`;
}

export function renderMarketContext() {
  const root = $('market-context-content');
  if (!root) return;
  const items = DATA.marketContext;
  if (!Array.isArray(items) || !items.length) {
    root.innerHTML = '<p class="accuracy-note">Market context loads after the next Refresh (free FRED downloads, no key needed).</p>';
    return;
  }
  const retrieved = items.find(m => m.retrievedAt)?.retrievedAt;
  root.innerHTML = `<p class="mc-intro">Market-implied conditions, free FRED data${retrieved ? ` · retrieved ${escape(formatTimestamp(retrieved))}` : ''}. Changes are vs the reading about 1 and 3 months earlier; z-score and percentile use a 5-year lookback. Descriptive only: not part of the USD score.</p>
    <div class="mc-grid">${items.map(card).join('')}</div>`;
}
