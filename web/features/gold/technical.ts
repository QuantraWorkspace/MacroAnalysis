// @ts-nocheck
import { $ } from '../../core/dom';
import { escape, number } from '../../core/format';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from '../../data/offline';
import { state, terminalInsights } from '../../core/state';
import { renderExogenous } from './relative-value';
import { renderDailyBriefing } from '../overview/briefing';
import { TIMEOUTS_MS } from '../../core/config';
import { apiPostJson, apiStatus } from '../../data/api';
import { checkSummary, claimMark, claimsHtml } from '../../components/claims';

function initTechnicalAnalysis() {
  let candles = [];
  let analysis = null;
  let busy = false;
  let revision = 0;
  let live = true;
  let fetching = false;
  let timer = null;
  let closedCandles = [];
  let feedStale = false;
  let visibleCandles = 180;
  let candleOffset = 0;
  let priceOffset = 0;
  let drag = null;
  const chart = $('ta-chart');
  function resetChart() {
    visibleCandles = 180;
    candleOffset = 0;
    priceOffset = 0;
    draw();
  }
  function zoomChart(factor) {
    visibleCandles = Math.max(20, Math.min(Math.max(20, candles.length), Math.round(visibleCandles * factor)));
    draw();
  }
  $('ta-zoom-in').addEventListener('click', () => zoomChart(0.8));
  $('ta-zoom-out').addEventListener('click', () => zoomChart(1.25));
  $('ta-reset-chart').addEventListener('click', resetChart);
  chart.addEventListener('pointerdown', event => {
    if (!candles.length || event.button !== 0) return;
    const svg = chart.querySelector('svg');
    if (!svg) return;
    const bounds = svg.getBoundingClientRect();
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, offset: candleOffset, price: priceOffset, width: bounds.width, height: bounds.height };
    chart.setPointerCapture(event.pointerId);
    chart.classList.add('is-dragging');
    event.preventDefault();
  });
  chart.addEventListener('pointermove', event => {
    if (!drag || event.pointerId !== drag.id) return;
    candleOffset = Math.max(0, Math.min(Math.max(0, candles.length - visibleCandles), drag.offset + Math.round((event.clientX - drag.x) / (drag.width * 975 / 1100) * Math.min(visibleCandles, candles.length))));
    priceOffset = drag.price + (event.clientY - drag.y) / (drag.height * 366 / 440);
    draw();
  });
  function endDrag(event) {
    if (!drag || event.pointerId !== drag.id) return;
    drag = null;
    chart.classList.remove('is-dragging');
    if (chart.hasPointerCapture(event.pointerId)) chart.releasePointerCapture(event.pointerId);
  }
  chart.addEventListener('pointerup', endDrag);
  chart.addEventListener('pointercancel', endDrag);
  chart.addEventListener('lostpointercapture', endDrag);
  chart.addEventListener('wheel', event => {
    if (!candles.length) return;
    event.preventDefault();
    zoomChart(event.deltaY < 0 ? 0.8 : 1.25);
  }, { passive: false });
  chart.addEventListener('keydown', event => {
    if (!candles.length) return;
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      candleOffset += (event.key === 'ArrowLeft' ? 1 : -1) * Math.max(1, Math.round(visibleCandles / 10));
      draw();
    } else if (event.key === '+' || event.key === '=') zoomChart(0.8);
    else if (event.key === '-') zoomChart(1.25);
    else if (event.key === 'Home') resetChart();
    else return;
    event.preventDefault();
  });
  async function requestTechnical(path, payload, desktopMethod) {
    if (window.electronAPI?.[desktopMethod]) return withTimeout(window.electronAPI[desktopMethod](path === '/api/gold-market-data' ? payload.timeframe : payload), path === '/api/gold-market-data' ? 35000 : 140000, 'Gold feed timed out.');
    const status = await withTimeout(apiStatus(), TIMEOUTS_MS.localServer, 'Local server not responding.');
    if (path === '/api/gold-market-data') return withTimeout(apiPostJson(path, status.csrf, payload), 35000, 'Gold feed timed out.');
    return apiPostJson(path, status.csrf, payload);
  }
  async function refreshGold() {
    if (!live || fetching) return;
    fetching = true;
    const requestedRevision = revision;
    try {
      const result = await requestTechnical('/api/gold-market-data', {timeframe:$('ta-timeframe').value}, 'getGoldMarketData');
      if (!live || requestedRevision !== revision) return;
      if (result.error) throw new Error(result.error);
      const market = result.market;
      const tf = $('ta-timeframe').value;
      if (!market.offline) saveLastGood(`gold-${tf}`, market);
      terminalInsights.gold = market;
      terminalInsights.goldError = market.offline ? offlineText(market.cachedAt, market.offlineReason) : '';
      if (state.view === 'exogenous') renderExogenous();
      feedStale = market.stale;
      candles = market.candles;
      closedCandles = market.closedCandles;
      draw();
      $('ta-analyze').disabled = busy || market.stale;
      $('ta-feed-badge').textContent = market.offline ? 'Offline' : market.stale ? 'Stale' : 'Connected';
      $('ta-feed-badge').dataset.state = market.offline ? 'offline' : market.stale ? 'stale' : 'live';
      $('ta-feed-status').textContent = market.offline
        ? `${offlineText(market.cachedAt, market.offlineReason)} · showing cached candles, retrying every minute`
        : `Latest candle ${new Date(market.asOf).toLocaleString()} · refreshes every minute`;
      $('ta-retry').hidden = !market.offline;
      $('ta-feed-status').title = `${market.provider}. ${market.note || ''} Checked ${market.fetchedAt}`;
      renderDailyBriefing();
      if (!analysis && !busy) $('ta-status').textContent = market.stale ? 'Waiting for fresh candles. The market may be closed.' : 'Ready to analyze market structure and POI zones.';
    } catch (err) {
      if (live && requestedRevision === revision) {
        feedStale = true;
        const cached = !candles.length ? loadLastGood(`gold-${$('ta-timeframe').value}`) : null;
        if (cached?.data?.candles?.length) {
          candles = cached.data.candles;
          closedCandles = cached.data.closedCandles || [];
          terminalInsights.gold = { ...cached.data, stale: true, offline: true, cachedAt: cached.savedAt };
          draw();
        }
        if (terminalInsights.gold) terminalInsights.gold.stale = true;
        terminalInsights.goldError = offlineText(terminalInsights.gold?.cachedAt || cached?.savedAt, err.message);
        if (state.view === 'exogenous') renderExogenous();
        renderDailyBriefing();
        $('ta-analyze').disabled = true;
        $('ta-feed-badge').textContent = 'Offline';
        $('ta-feed-badge').dataset.state = 'offline';
        $('ta-feed-status').textContent = candles.length
          ? `${terminalInsights.goldError} · showing last good candles, retrying every minute`
          : `Gold feed offline · ${err.message} · no cached candles yet, retrying every minute`;
        $('ta-retry').hidden = false;
        if (!candles.length) $('ta-chart').innerHTML = '<div class="ta-empty">Gold feed offline and no cached candles yet. Use Retry now or wait for the automatic retry.</div>';
      }
    } finally {
      fetching = false;
      if (live) timer = setTimeout(refreshGold, requestedRevision !== revision ? 0 : 60000);
    }
  }
  function draw() {
    if (!candles.length) return;
    candleOffset = Math.max(0, Math.min(candleOffset, Math.max(0, candles.length - visibleCandles)));
    const end = candles.length - candleOffset;
    const shown = candles.slice(Math.max(0, end - visibleCandles), end);
    const zones = analysis?.zones || [];
    const width = 1100, height = 440, left = 20, right = 105, top = 32, bottom = 42;
    const low = Math.min(...shown.map(c => c.low), ...zones.map(z => z.low));
    const high = Math.max(...shown.map(c => c.high), ...zones.map(z => z.high));
    const pad = Math.max((high - low) * 0.08, 1);
    const shift = priceOffset * (high - low + pad * 2);
    const y = value => top + (high + pad + shift - value) / (high - low + pad * 2) * (height - top - bottom);
    const step = (width - left - right) / shown.length;
    let svg = '<defs><clipPath id="ta-plot-clip"><rect x="20" y="32" width="975" height="366"/></clipPath></defs>';
    for (let i = 0; i <= 5; i++) {
      const price = low - pad + shift + (high - low + pad * 2) * i / 5;
      svg += `<line x1="${left}" x2="${width-right}" y1="${y(price)}" y2="${y(price)}" stroke="var(--border)"/><text x="${width-right+8}" y="${y(price)+4}" fill="var(--text-muted)" font-size="13">${number(price)}</text>`;
    }
    svg += '<g clip-path="url(#ta-plot-clip)">';
    for (const [i, z] of zones.entries()) {
      const color = ['support','demand'].includes(z.type) ? 'var(--bullish)' : ['resistance','supply'].includes(z.type) ? 'var(--bearish)' : 'var(--accent-cyan)';
      svg += `<g><title>${escape(z.label)}: ${number(z.low)}–${number(z.high)}. ${escape(z.reason)}</title><rect x="${left}" y="${y(z.high)}" width="${width-left-right}" height="${Math.max(2,y(z.low)-y(z.high))}" fill="${color}" fill-opacity="0.12" stroke="${color}" stroke-dasharray="4 3"/><text x="${left+6}" y="${top+12+i*15}" fill="${color}" font-size="13">${i+1}. ${escape(z.label)} · ${number(z.low)}–${number(z.high)}</text></g>`;
    }
    shown.forEach((c,i) => {
      const x = left + step * (i + 0.5), color = c.close >= c.open ? 'var(--bullish)' : 'var(--bearish)';
      svg += `<g><title>${escape(c.time)} · O ${c.open} H ${c.high} L ${c.low} C ${c.close}</title><line x1="${x}" x2="${x}" y1="${y(c.high)}" y2="${y(c.low)}" stroke="${color}"/><rect x="${x-step*0.3}" y="${y(Math.max(c.open,c.close))}" width="${Math.max(1,step*0.6)}" height="${Math.max(1,Math.abs(y(c.open)-y(c.close)))}" fill="${color}"/></g>`;
    });
    svg += `</g><text x="${left}" y="${height-12}" fill="var(--text-muted)" font-size="13">${escape(shown[0].time)} UTC</text><text x="${width-right}" y="${height-12}" text-anchor="end" fill="var(--text-muted)" font-size="13">${escape(shown[shown.length-1].time)} · USD / oz</text>`;
    $('ta-chart').innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Gold candles with AI points of interest">${svg}</svg>`;
  }
  function clearAnalysis() {
    revision++;
    analysis = null;
    terminalInsights.technical = null;
    $('ta-journal').disabled = true;
    $('ta-analysis').innerHTML = '<div class="ta-insights-empty">Structure, bias, and POI zones will appear after analysis.</div>';
    draw();
  }
  $('ta-retry')?.addEventListener('click', () => { clearTimeout(timer); $('ta-feed-status').textContent = 'Retrying gold feed…'; refreshGold(); });
  $('ta-timeframe').addEventListener('change', () => {
    clearAnalysis();
    resetChart();
    clearTimeout(timer);
    candles = [];
    closedCandles = [];
    feedStale = true;
    $('ta-analyze').disabled = true;
    $('ta-chart').innerHTML = '<div class="ta-empty">Loading the selected timeframe…</div>';
    $('ta-feed-badge').textContent = 'Connecting';
    $('ta-feed-badge').dataset.state = 'offline';
    $('ta-feed-status').textContent = 'Loading gold candles…';
    $('ta-status').textContent = 'Waiting for market data…';
    terminalInsights.gold = null;
    renderDailyBriefing();
    refreshGold();
  });
  $('ta-analyze').addEventListener('click', async () => {
    if (busy || !live || !candles.length || feedStale) return;
    busy = true;
    const currentRevision = revision;
    const button = $('ta-analyze');
    button.disabled = true;
    button.textContent = 'Analyzing gold…';
    $('ta-status').textContent = 'Finding market structure and points of interest…';
    try {
      const payload = {candles: closedCandles, timeframe: $('ta-timeframe').value};
      let result: any;
      if (window.electronAPI?.analyzeTechnical) result = await window.electronAPI.analyzeTechnical(payload);
      else {
        const status = await apiStatus();
        result = await apiPostJson('/api/technical-analysis', status.csrf, payload);
      }
      if (result.error) throw new Error(result.error);
      if (revision !== currentRevision) return;
      analysis = result.analysis;
      terminalInsights.technical = analysis;
      $('ta-journal').disabled = !analysis.snapshotId;
      renderDailyBriefing();
      draw();
      $('ta-status').textContent = `${analysis.bias.toUpperCase()} · ${analysis.timeframe} · ${analysis.zones.length} POI zones`;
      const contextHtml = `<p class="ta-muted">Calculated structure: ${escape(analysis.structure.bias)} · ATR(14): ${number(analysis.structure.atr14)} · ${analysis.structure.gapCount} candle gaps</p><p class="ta-muted">${analysis.higherTimeframes.map(context => context.unavailable ? `${escape(context.timeframe)}: unavailable — ${escape(context.unavailable)}` : `${escape(context.timeframe)}: ${escape(context.bias)} (through ${escape(context.asOf)})`).join('<br>')}</p>`;
      const tc = analysis.check;
      $('ta-analysis').innerHTML = `<p class="ta-muted">Bias: ${escape(analysis.bias)} ${claimMark('estimate', tc?.bias?.why || 'A call about the future, not a checked fact.')} · ${checkSummary(tc?.summary)}</p>${claimsHtml(tc?.summary, analysis.summary, { source: 'figures: candles' })}${contextHtml}<div class="ta-zones">${analysis.zones.map((z,i) => `<article class="ta-zone"><h3>${i+1}. ${escape(z.label)}</h3><p>${escape(z.type.replace(/_/g,' '))} · ${number(z.low)}–${number(z.high)}<br>${escape(z.invalidationRule)} · Confidence: ${escape(z.confidence)}</p>${claimsHtml(tc?.zones?.[z.id], z.reason, { source: 'figures: candles' })}<p class="ta-muted">Created: ${escape(z.createdAt)}<br>Confirmed: ${escape(z.confirmedAt)} · Later touches: ${z.touches}<br>Source candles: ${z.sourceCandles.map(escape).join(', ')}</p></article>`).join('')}</div><p class="ta-muted">Analysis uses candles through ${escape(analysis.asOf)}. Drag the chart to explore candles; use zoom controls to adjust the view. Confidence describes the strength of the setup, not a measured win rate.</p>`;
    } catch (err) {
      if (revision === currentRevision) $('ta-status').textContent = err.message;
    } finally {
      busy = false;
      button.disabled = !live || !candles.length || feedStale;
      button.textContent = 'Analyze & mark POI';
    }
  });
  refreshGold();
}

export { initTechnicalAnalysis };
