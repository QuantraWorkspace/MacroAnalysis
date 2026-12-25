import { $ } from '../../core/dom';
import { dateLabel, escape, fmt, monthName, number } from '../../core/format';
import { showToast } from '../../core/notifications';
import { renderSourceStatus } from '../../core/sources';
import { state, terminalInsights } from '../../core/state';
import { runFeed } from '../../data/feed';
import { GOLD_BIAS_DRIVERS, computeGoldMonthlyBias, tipsBenchmark } from './bias';
import { goldDeskHtml } from './desk';
import { deltaLabel, getLatestIndicatorPair } from '../macro/calculations';
import { switchView } from '../../shell/navigation';
import { freezeLiveGoldBias, goldLivePayload, liveGoldBias } from './live';

const desk: {
  cross: any; drivers: any; cot: any; liquidity: any; cme: any;
  pending: { cross: boolean; drivers: boolean; cot: boolean; liquidity: boolean; cme: boolean };
  notes: Record<string, string>;
  started: boolean;
} = {
  cross: null, drivers: null, cot: null, liquidity: null, cme: null,
  pending: { cross: true, drivers: true, cot: true, liquidity: true, cme: true },
  notes: {}, started: false,
};

let cmeRetryTimer: ReturnType<typeof setTimeout> | null = null;

function liveModelHtml(d: any) {
  if (!d?.available) return `<span class="fx-chip" data-state="error">v2 unavailable</span> ${escape(d?.reason || 'Not built yet')}`;
  const k = d.decision.v2Model, m = d.models[k], c = d.current[k] || {};
  const stance = c.pos == null ? (c.net == null ? 'Unavailable' : c.net > 0 ? 'Long' : c.net < 0 ? 'Short' : 'Flat') : c.pos ? 'Long gold' : 'Cash (no long signal)';
  const live = d.decision.live === 'v2';
  return `<span class="fx-chip" data-state="${live ? 'ok' : 'warning'}">${live ? 'Live model: v2' : 'v2 experimental'}</span>
    <small>Out of sample ${escape(m.fromMonth)}–${escape(m.toMonth)}: Sharpe ${number(m.strategy.sharpeAnn, 2)} vs ${number(m.buyHold.sharpeAnn, 2)} buy-and-hold, max drawdown ${number(m.strategy.maxDrawdownPct, 1)}% vs ${number(m.buyHold.maxDrawdownPct, 1)}%, deflated Sharpe ${number(m.deflated.probability, 2)}. ${escape(d.decision.framing || '')} ${escape(stance)}</small>`;
}

function renderLiveModel() {
  const el = $('gold-live-model');
  if (el) el.innerHTML = liveModelHtml(goldLivePayload() || { reason: 'Loading gold bias v2…' });
}

function chartQuote() {
  const market = terminalInsights.gold;
  const last = market?.candles?.at(-1);
  return last ? { close: last.close, timeframe: market.timeframe, stale: market.stale } : null;
}

function currentRule() {
  const d = goldLivePayload();
  if (!d?.available) return null;
  return d.current?.[d.decision?.v2Model] || null;
}

function v1DriverRows(bias: any) {
  const vintage = bias.vintage || bias.month;
  return GOLD_BIAS_DRIVERS.map(id => {
    const source = DATA.series.find((s: any) => s.id === id);
    const tip = id === 'tips' ? tipsBenchmark() : null;
    if (!source && !tip) return '';
    const pts = source ? source.points.filter((p: any) => p[0].slice(0, 7) <= vintage) : [];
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
    const item = bias.items.find((x: any) => x.id === id);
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
}

function paintAbout(bias: any) {
  const scoreText = bias.net === null ? '—' : `${bias.net >= 0 ? '+' : ''}${number(bias.net, 1)}`;
  const v1 = $('gold-v1-note');
  if (v1) v1.textContent = `Reference only: the v1 driver score (in-sample-tuned) reads ${bias.label} ${scoreText}. Compare models in Risk & models.`;
  const rows = $('gold-v1-drivers');
  if (rows) {
    rows.innerHTML = `<div class="gold-drivers-label">v1 US drivers · as of ${escape(monthName(bias.vintage || bias.month))}</div>${v1DriverRows(bias) || '<div class="gold-driver-empty">No driver readings at this cutoff.</div>'}`;
  }
  const funds = getLatestIndicatorPair('fedfunds').curr;
  const scenario = $('gold-scenario-note');
  if (scenario) {
    scenario.textContent = state.exoSpreadShift
      ? `Rate scenario ${state.exoSpreadShift > 0 ? '+' : ''}${state.exoSpreadShift} bps · Fed Funds ${funds === null ? '—' : number(funds) + '%'} → ${funds === null ? '—' : number(funds + state.exoSpreadShift / 100) + '%'}. This shifts the v1 reference score only.`
      : 'The rate slider shifts the v1 reference score only. It does not change the live v2 call or produce a gold price target.';
  }
}

function paintDesk() {
  const box = $('exo-pairs-container');
  if (!box) return;
  const live = liveGoldBias();
  box.innerHTML = goldDeskHtml({
    live,
    rule: currentRule(),
    chart: chartQuote(),
    cross: desk.cross,
    drivers: desk.drivers,
    cot: desk.cot,
    liquidity: desk.liquidity,
    cme: desk.cme,
    pending: desk.pending,
    notes: desk.notes,
  });
  $('relative-open-gold')?.addEventListener('click', () => switchView('technical'));
}

async function loadDeskFeed(key: 'cross' | 'drivers' | 'cot' | 'liquidity' | 'cme', name: string) {
  try {
    const r = await runFeed(name, [], undefined, {
      cacheKey: name,
      onCached: cached => {
        desk[key] = cached.data || desk[key];
        desk.notes[key] = cached.note || '';
        desk.pending[key] = !desk[key];
        if (state.view === 'exogenous') paintDesk();
      },
    });
    desk[key] = r.data || null;
    desk.notes[key] = r.note || '';
  } catch (e: any) {
    desk.notes[key] = String(e?.message || e);
  }
  desk.pending[key] = false;
  if (state.view === 'exogenous') paintDesk();
  // Cold start: backend is building — retry without inventing COMEX tiles.
  if (key === 'cme' && !desk.cme && /building|timed out/i.test(desk.notes.cme || '') && !cmeRetryTimer) {
    cmeRetryTimer = setTimeout(() => {
      cmeRetryTimer = null;
      desk.pending.cme = !desk.cme;
      if (desk.pending.cme && state.view === 'exogenous') paintDesk();
      void loadDeskFeed('cme', 'cme-gold');
    }, 20000);
  }
}

function loadDeskFeeds() {
  if (desk.started) return;
  desk.started = true;
  void loadDeskFeed('cross', 'cross-asset');
  void loadDeskFeed('drivers', 'gold-drivers');
  void loadDeskFeed('cot', 'cot');
  void loadDeskFeed('liquidity', 'liquidity');
  void loadDeskFeed('cme', 'cme-gold');
}

function renderExogenous() {
  const bias = computeGoldMonthlyBias();            // v1 driver readings, shown for reference only
  void freezeLiveGoldBias();
  paintDesk();
  paintAbout(bias);
  renderLiveModel();
  renderSourceStatus();
  loadDeskFeeds();
}

function initGoldControls() {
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
