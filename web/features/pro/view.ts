// @ts-nocheck
// Risk & models view: data health, API keys, model cards + accuracy, walk-forward backtest, portfolio risk, broker import.
import { $, setHtml } from '../../core/dom';
import { runFeed } from '../../data/feed';
import { errorState } from '../../components/states';
import { escape, formatTimestamp, number, signed } from '../../core/format';

const set = setHtml;
const na = why => errorState(`Unavailable${why ? ` · ${why}` : ''}`, '#pro-refresh');
const chip = (state, text = state) => `<span class="fx-chip" data-state="${{ fresh: 'ok', aging: 'warning', stale: 'error', error: 'error', missing: 'error' }[state] || ''}">${escape(text)}</span>`;
const money = v => v == null ? '—' : `${v < 0 ? '−' : ''}$${number(Math.abs(v), 0)}`;
const pct = v => v == null ? '—' : `${number(v, 1)}%`;
const sh = v => v == null ? '—' : number(v, 2);

function healthHtml(d, note) {
  if (!d) return na(note);
  const c = d.counts || {};
  const bad = [...d.series, ...d.feeds].filter(r => r.state !== 'fresh' || r.outlier || r.gaps || r.problems?.length);
  const row = r => `<tr><td><strong>${escape(r.key)}</strong><small>${escape(r.kind)}${r.cadence ? ` · ${escape(r.cadence)}` : ''}</small></td><td>${chip(r.state)}</td>
    <td class="nowrap">${r.kind === 'series' ? `${escape(r.last)}<small>${r.ageDays} days old</small>` : `${r.ageHours ?? '—'} h old<small>TTL ${r.ttlHours ?? '—'} h</small>`}</td>
    <td>${r.gaps ? `${r.gaps} gap(s)<small>${escape((r.gapExamples || []).map(g => `${g.after}→${g.before}`).join(', '))}</small>` : '—'}</td>
    <td>${r.outlier ? chip('aging', `z ${signed(r.outlier.z, 1)}`) : '—'}</td>
    <td>${escape(r.error || (r.problems || []).join(' · ') || '')}</td>
    <td>${r.snapshot ? `${escape(r.snapshot.at)}<small>${r.snapshot.count} snapshot(s)</small>` : '—'}</td></tr>`;
  const db = d.database?.rows ? `<h4 class="section-subtitle">Macro database</h4><div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Series</th><th>State</th><th>Last observation</th><th>Observations</th></tr></thead><tbody>
    ${d.database.rows.map(r => `<tr><td><strong>${escape(r.name)}</strong><small>${escape(r.key)} · ${escape(r.cadence)}</small></td><td>${chip(r.state)}</td><td>${escape(r.last || '—')}<small>${r.ageDays ?? '—'} days</small></td><td>${number(r.observations, 0)}</td></tr>`).join('')}</tbody></table></div>` : na(d.database?.error);
  return `<div class="stat-grid">
      <div class="fx-hero"><span>Fresh</span><strong>${c.fresh || 0}</strong><small>series and feeds on schedule</small></div>
      <div class="fx-hero"><span>Aging</span><strong>${c.aging || 0}</strong><small>past cadence × ${d.rules.aging} + grace</small></div>
      <div class="fx-hero"><span>Stale or error</span><strong>${(c.stale || 0) + (c.error || 0)}</strong><small>past cadence × ${d.rules.stale} + grace</small></div></div>
    <h4 class="section-subtitle">Needs attention (${bad.length})</h4>
    ${bad.length ? `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Source</th><th>State</th><th>Latest</th><th>Missing data</th><th>Outlier</th><th>Source status</th><th>Last good snapshot</th></tr></thead><tbody>${bad.map(row).join('')}</tbody></table></div>` : '<p class="mc-meta">Everything is on schedule.</p>'}
    ${db}
    <details class="panel-details"><summary>All ${d.series.length + d.feeds.length} cached sources</summary><div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Source</th><th>State</th><th>Latest</th><th>Missing data</th><th>Outlier</th><th>Source status</th><th>Last good snapshot</th></tr></thead><tbody>${[...d.series, ...d.feeds].map(row).join('')}</tbody></table></div></details>
    <p class="mc-meta">${escape(d.note)} Checked ${escape(formatTimestamp(d.builtAt))}.</p>`;
}

function keysHtml(d, note) {
  if (!d) return na(note);
  const store = d.keychain ? `the macOS keychain (service “${escape(d.service)}”)` : 'the .env file in the app folder';
  return `<p class="mc-intro">Keys are stored in ${store}. ${escape(d.note)}</p>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Key</th><th>Used for</th><th>Status</th><th>Set or replace</th><th></th></tr></thead><tbody>
    ${d.keys.map(k => `<tr><td><strong>${escape(k.name)}</strong></td><td>${escape(k.purpose)}</td><td>${k.set ? chip('fresh', `Set · ${k.source}`) : chip('missing', 'Not set')}</td>
      <td><form class="key-form" data-key="${escape(k.name)}"><input type="password" autocomplete="off" spellcheck="false" placeholder="Paste value" aria-label="${escape(k.name)} value"><button type="submit" class="btn-secondary">${d.keychain ? 'Save to keychain' : 'Save'}</button></form></td>
      <td>${k.source === (d.keychain ? 'keychain' : '.env') ? `<button type="button" class="btn-secondary" data-key-delete="${escape(k.name)}">Remove</button>` : ''}</td></tr>`).join('')}</tbody></table></div>
    ${d.error ? `<p class="fx-warn">${escape(d.error)}</p>` : ''}
    <p class="mc-meta">Values are sent once to the local helper and never displayed, logged or cached. Telegram alerts stay off until both Telegram fields are set.</p>`;
}

function accuracyBlock(card) {
  const a = card.accuracy || {};
  if (card.id === 'gold-bias') {
    if (a.hitRate == null) return na(a.reason);
    return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Method</th><th>Hit rate (3 classes, ±1%)</th></tr></thead><tbody>
      <tr><td><strong>Gold bias model</strong></td><td>${pct(a.hitRate)}</td></tr><tr><td>Persistence (last month's class)</td><td>${pct(a.persistence)}</td></tr>
      <tr><td>Climatology (most common class so far)</td><td>${pct(a.climatology)}</td></tr>
      <tr><td>Model, directional calls only</td><td>${pct(a.directionalHitRate)} <small>${a.directionalN} calls</small></td></tr></tbody></table></div>
      <p class="mc-meta">${chip('aging', 'In-sample-tuned')} Weights were chosen on this same history, so these rates flatter v1.</p>
      <p class="mc-meta">${a.n} months, ${escape(a.fromMonth)} to ${escape(a.toMonth)}. Brier: ${escape(a.brierNote)}</p>${a.pointInTime ? `<p class="mc-meta">${chip('fresh', 'Point-in-time')} ${escape(a.dataNote)}</p>` : `<p class="fx-warn">${escape(a.dataNote)}</p>`}`;
  }
  if (card.id === 'gold-bias-v2') {
    if (!a.available) return na(a.reason);
    const names = { v1: 'v1 driver score (in-sample-tuned)', V2_COMPOSITE_LS: 'v2 composite (long/short)', MOM_LF: 'v2 12-month momentum (long/cash)', TREND_or_RYUSD_LF: 'v2 trend or falling real yield & dollar (long/cash)' };
    const dec = card.decision || {};
    return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Model, out of sample</th><th>Sharpe (ann.)</th><th>Max drawdown</th><th>Deflated Sharpe</th></tr></thead><tbody>
      ${Object.entries(a.summary).map(([k, x]) => `<tr${k === dec.v2Model ? ' aria-current="true"' : ''}><td>${escape(names[k] || k)}${k === dec.v2Model ? ' <small>chosen v2</small>' : ''}</td><td>${sh(x.sharpe)}</td><td>${number(x.maxDD, 1)}%</td><td>${x.deflated == null ? '—' : number(x.deflated, 2)}</td></tr>`).join('')}</tbody></table></div>
      <p class="mc-meta">${chip(dec.live === 'v2' ? 'fresh' : 'aging', dec.live === 'v2' ? 'Live' : 'Experimental')} ${escape(dec.rule || '')} ${escape(dec.framing || '')} ${escape(dec.caveat || '')}</p><p class="mc-meta">${escape(a.note)}</p>`;
  }
  if (card.id === 'forecasts') {
    if (!a.available) return na(a.reason);
    return `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Indicator</th><th>Scored</th><th>Model MAE</th><th>Random-walk MAE</th><th>Theil U</th><th>Direction hit</th><th>Range coverage</th></tr></thead><tbody>
      ${a.indicators.map(r => `<tr><td>${escape(r.name)}</td><td>${r.n}</td><td>${number(r.mae, 3)}</td><td>${number(r.maeRandomWalk, 3)}</td><td>${r.theilU ?? '—'}</td><td>${r.directionHit == null ? `— <small>no moves called</small>` : pct(r.directionHit)}</td><td>${pct(r.coverage)}</td></tr>`).join('')}</tbody></table></div>
      <p class="mc-meta">Beats random walk on ${a.beatsRandomWalk} of ${a.of} indicators. ${escape(a.note)} Brier: not applicable (point forecasts).</p>`;
  }
  return na(a.reason);
}

function modelsHtml(d, note) {
  if (!d) return na(note);
  const cards = d.cards.map(c => `<article class="model-card"><h4 class="section-subtitle">${escape(c.name)}${c.status ? ` ${chip(c.status === 'live' ? 'fresh' : 'aging', c.status === 'live' ? 'Live' : c.status === 'selectable' ? 'Selectable' : 'Experimental')}` : ''}</h4><p class="mc-meta">Output: ${escape(c.output)} · ${escape(c.source)}</p>
    <div class="model-card-grid"><div><h5>Inputs</h5><ul>${c.inputs.map(i => `<li>${escape(i.name)}${i.weight != null ? ` <small>weight ${number(i.weight, 2)}</small>` : ''}</li>`).join('')}</ul></div>
    <div><h5>Method</h5><p>${escape(c.method)}</p></div><div><h5>Limits</h5><ul>${c.limits.map(l => `<li>${escape(l)}</li>`).join('')}</ul></div></div>
    <h5>Accuracy vs naive benchmarks</h5>${accuracyBlock(c)}</article>`).join('');
  const k = d.consensus;
  const cons = k?.available ? `<article class="model-card"><h4 class="section-subtitle">Benchmark: market consensus (ForexFactory)</h4>
    <div class="stat-grid"><div class="fx-hero"><span>Closer than previous print</span><strong>${pct(k.closerThanPrevious)}</strong><small>${number(k.n, 0)} archived releases · ${k.ties} ties</small></div>
    <div class="fx-hero"><span>Direction of change called</span><strong>${pct(k.directionHit)}</strong><small>${number(k.directionN, 0)} releases where both moved</small></div></div><p class="mc-meta">${escape(k.note)}</p></article>` : na(k?.reason);
  return cards + cons;
}

const MODEL_NAMES = { v1: 'v1 driver score', V2_COMPOSITE_LS: 'v2 composite (long/short)', MOM_LF: 'v2 12-month momentum (long/cash)', TREND_or_RYUSD_LF: 'v2 trend or falling real yield & dollar (long/cash)' };
let btData = null, btModel = null;

export function backtestHtml(d, note, pick) {
  if (!d) return na(note);
  if (!d.available) return na(d.reason);
  const dec = d.decision, sel = pick && d.models[pick] ? pick : (dec.live === 'v2' ? dec.v2Model : 'v1');
  const m = d.models[sel], s = m.strategy, b = m.buyHold, f = m.deflated;
  const curve = (() => { const v = m.curve; const lo = Math.min(0, ...v), hi = Math.max(...v), r = hi - lo || 1, w = 600, h = 80;
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" width="100%" height="${h}" aria-label="Compounded out-of-sample return"><polyline fill="none" stroke="currentColor" stroke-width="1.5" points="${v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - (x - lo) / r * h).toFixed(1)}`).join(' ')}"/></svg>`; })();
  const role = k => k === 'v1' ? (dec.live === 'v1' ? chip('fresh', 'Live') : chip('aging', 'Selectable')) : k === dec.v2Model ? (dec.live === 'v2' ? chip('fresh', 'Live') : chip('aging', 'Experimental')) : chip('', 'Candidate');
  const cmp = Object.entries(d.models).map(([k, x]) => `<tr${k === sel ? ' aria-current="true"' : ''}><td><button type="button" class="btn-secondary" data-bt-model="${escape(k)}" aria-pressed="${k === sel}">${escape(MODEL_NAMES[k] || k)}</button><small>${escape(d.labels[k] || '')}</small></td><td>${role(k)}</td>
    <td>${sh(x.strategy.sharpeAnn)}</td><td>${number(x.strategy.maxDrawdownPct, 1)}%</td><td>${signed(x.strategy.cagrPct, 1)}%</td><td>${pct(x.exposure)}</td><td>${x.deflated.probability == null ? '—' : number(x.deflated.probability, 2)}</td></tr>`).join('')
    + `<tr><td><strong>Buy and hold gold</strong><small>benchmark</small></td><td></td><td>${sh(b.sharpeAnn)}</td><td>${number(b.maxDrawdownPct, 1)}%</td><td>${signed(b.cagrPct, 1)}%</td><td>100%</td><td>—</td></tr>`;
  const row = (label, x) => `<tr><td><strong>${label}</strong></td><td>${x.months}</td><td>${signed(x.meanPct, 2)}%</td><td>${number(x.volPct, 1)}%</td><td>${sh(x.sharpeAnn)}</td><td>${signed(x.totalPct, 1)}%</td><td>${number(x.maxDrawdownPct, 1)}%</td><td>${pct(x.hitRate)}</td></tr>`;
  const full = Object.entries(d.fullPeriod).map(([k, x]) => `${escape(MODEL_NAMES[k] || 'Buy and hold')}: Sharpe ${sh(x.strategy.sharpeAnn)}, max DD ${number(x.strategy.maxDrawdownPct, 1)}%`).join(' · ');
  return `${d.pointInTime ? `<p class="mc-meta">${chip('fresh', 'Point-in-time')} ${escape(d.dataNote)}</p>` : `<p class="fx-warn">${escape(d.dataNote)} Deflated Sharpe is withheld. Add FRED_API_KEY in API keys for a point-in-time run.</p>`}
    <div class="stat-grid"><div class="fx-hero"><span>Decision</span><strong>${dec.live === 'v2' ? 'v2 live' : 'v1 stays live'}</strong><small>${escape(MODEL_NAMES[dec.v2Model])} · ${escape(dec.framing || (dec.ship ? '' : 'v2 shown as experimental'))}</small></div>
      <div class="fx-hero"><span>Rule checks</span><strong>${dec.beatsV1DeflatedSharpe ? '✓' : '✗'} DSR · ${dec.beatsBuyHoldSharpe ? '✓' : '✗'} Sharpe · ${dec.beatsBuyHoldDrawdown ? '✓' : '✗'} DD</strong><small>${escape(dec.rule)}</small></div>
      <div class="fx-hero"><span>Trials counted</span><strong>${d.trials.count}</strong><small>${d.trials.dev} from Dev's research + ${d.trials.ours} thresholds tried here</small></div></div>
    ${dec.caveat ? `<p class="fx-warn">${escape(dec.caveat)}</p>` : ''}
    <h4 class="section-subtitle">Out of sample, ${escape(m.fromMonth)} to ${escape(m.toMonth)} (${d.months} months, same months for every model)</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Model (select)</th><th>Role</th><th>Sharpe (ann.)</th><th>Max drawdown</th><th>CAGR</th><th>Time in market</th><th>Deflated Sharpe</th></tr></thead><tbody>${cmp}</tbody></table></div>
    <h4 class="section-subtitle">${escape(MODEL_NAMES[sel] || sel)}</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Out of sample</th><th>Months</th><th>Mean / month</th><th>Vol (ann.)</th><th>Sharpe (ann.)</th><th>Total</th><th>Max drawdown</th><th>Hit rate</th></tr></thead><tbody>${row('Model, net of costs', s)}${row('Buy and hold gold', b)}</tbody></table></div>
    <div class="stat-grid"><div class="fx-hero"><span>Deflated Sharpe</span><strong>${f.probability == null ? '—' : number(f.probability, 2)}</strong><small>${f.probability == null ? escape(f.reason || '') : `${f.probability >= 0.95 ? 'passes' : 'below'} the 0.95 bar · ${f.trials} trials, variance from ${f.trialSharpes}`}</small></div>
      <div class="fx-hero"><span>Sharpe per month vs luck bar</span><strong>${f.srPerMonth == null ? '—' : number(f.srPerMonth, 3)}</strong><small>expected max of unskilled trials ${f.sr0PerMonth == null ? '—' : number(f.sr0PerMonth, 3)} · skew ${f.skew ?? '—'} · kurtosis ${f.kurtosis ?? '—'}</small></div></div>
    <h4 class="section-subtitle">Compounded out-of-sample return (%)</h4>${curve}
    ${m.folds.length ? `<h4 class="section-subtitle">Recent folds</h4><div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Train</th><th>Test</th><th>Chosen threshold</th><th>Train Sharpe (ann.)</th></tr></thead><tbody>
    ${m.folds.map(x => `<tr><td>${escape(x.trainFrom)} → ${escape(x.trainTo)}</td><td>${escape(x.testFrom)} → ${escape(x.testTo)}</td><td>|net| ≥ ${x.threshold}</td><td>${x.trainSharpeAnn ?? '—'}</td></tr>`).join('')}</tbody></table></div>` : '<p class="mc-meta">Parameter-free rule: nothing is trained, so there are no folds.</p>'}
    <p class="mc-meta">Since 2006 (all months, for comparison with Dev's research): ${full}.</p>
    <p class="mc-meta">${escape(d.trials.note)} Cost ${d.config.costBpsPerSide} bp per side per unit of position change. ${escape(d.goldSeries)}</p>
    <h4 class="section-subtitle">FX pair signals</h4>${na(d.fxPairs?.reason)}
    <p class="mc-meta">${escape(d.note)} Built ${escape(formatTimestamp(d.builtAt))}.</p>`;
}

function riskHtml(d, note) {
  if (!d) return na(note);
  if (!d.available) return `<p class="accuracy-note">${escape(d.reason)}</p>`;
  const max = Math.max(...d.exposures.map(e => Math.abs(e.usd)), 1);
  return `<div class="stat-grid"><div class="fx-hero"><span>Open trades</span><strong>${d.trades}</strong><small>gross non-USD exposure ${money(d.grossUsd)}</small></div>
      <div class="fx-hero"><span>1-day VaR 95%</span><strong>${money(d.var['95'])}</strong><small>historical, ${d.days} days</small></div>
      <div class="fx-hero"><span>Expected shortfall 95%</span><strong>${money(d.expectedShortfall?.['95'])}</strong><small>average loss in worst tail</small></div></div>
    <div class="stat-grid"><div class="fx-hero"><span>1-day VaR 99%</span><strong>${money(d.var['99'])}</strong><small>${d.window ? `${escape(d.window.start)} → ${escape(d.window.end)}` : ''}</small></div>
      <div class="fx-hero"><span>Stop risk</span><strong>${money(d.stopRisk?.totalUsd)}</strong><small>${d.stopRisk?.missing?.length ? `${d.stopRisk.missing.length} trade(s) missing stop` : 'recorded stops only'}</small></div>
      <div class="fx-hero"><span>Tail sample</span><strong>${d.days} days</strong><small>common observations used</small></div></div>
    <h4 class="section-subtitle">Exposure by currency (USD)</h4><div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Currency</th><th>Net exposure</th><th></th></tr></thead><tbody>
    ${d.exposures.map(e => `<tr><td><strong>${escape(e.ccy)}</strong></td><td data-dir="${Math.sign(e.usd)}">${money(e.usd)}</td><td><div class="fx-bar"><i data-dir="${Math.sign(e.usd)}" style="width:${(Math.abs(e.usd) / max * 50).toFixed(1)}%"></i></div></td></tr>`).join('')}</tbody></table></div>
    <h4 class="section-subtitle">Stress scenarios (instant shock)</h4><div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Scenario</th><th>P&amp;L</th><th>Moves applied</th><th>Note</th></tr></thead><tbody>
    ${d.stress.map(s => `<tr><td>${escape(s.label)}</td><td data-dir="${Math.sign(s.pnl)}">${money(s.pnl)}</td><td>${escape(Object.entries(s.moves).map(([k, v]) => `${k} ${v > 0 ? '+' : ''}${v}%`).join(', ') || '—')}</td><td>${escape(s.note)}</td></tr>`).join('')}</tbody></table></div>
    ${d.unsupported.length ? `<p class="fx-warn">Not in the risk model: ${escape(d.unsupported.join(', '))}.</p>` : ''}
    ${Object.keys(d.missing).length ? `<p class="fx-warn">No USD rate for ${escape(Object.entries(d.missing).map(([k, v]) => `${k} (${v})`).join(', '))}.</p>` : ''}
    ${d.flags?.length ? `<div class="fx-warn"><strong>Risk controls need review</strong><ul>${d.flags.map(f => `<li>${escape(f)}</li>`).join('')}</ul></div>` : ''}
    <p class="mc-meta">${escape(d.note)}</p>`;
}

function researchHtml(d, note) {
  if (!d) return na(note);
  if (!d.available) return na(d.reason || note);
  const s = d.signal || {};
  const p = d.portfolio || {};
  const b = d.riskBudget;
  const flags = d.flags || [];
  const concentration = (p.concentration || []).slice(0, 5);
  return `<div class="stat-grid"><div class="fx-hero"><span>Review status</span><strong>${escape(String(d.status || 'review').replaceAll('_', ' '))}</strong><small>deterministic controls only</small></div>
    <div class="fx-hero"><span>Model context</span><strong>${escape(s.available ? (s.bias || 'unavailable') : 'unavailable')}</strong><small>${escape(s.model || 'No cached model')}</small></div>
    <div class="fx-hero"><span>Audit fingerprint</span><strong>${escape((d.audit?.inputFingerprint || '').slice(0, 12) || '—')}</strong><small>generated ${escape(formatTimestamp(d.generatedAt))}</small></div></div>
    <p class="mc-intro"><strong>Research context, not an order.</strong> ${escape(d.note)}</p>
    <h4 class="section-subtitle">Current deterministic signal</h4>
    <div class="fx-table-wrap"><table class="fx-table"><tbody><tr><td>Live model</td><td>${escape(s.model || '—')}</td></tr><tr><td>Position state</td><td>${escape(s.bias || '—')}</td></tr><tr><td>As of</td><td>${escape(s.asOf || s.month || '—')}</td></tr><tr><td>Reason</td><td>${escape(s.reason || '—')}</td></tr></tbody></table></div>
    <h4 class="section-subtitle">Portfolio controls</h4>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Control</th><th>Value</th><th>Interpretation</th></tr></thead><tbody>
      <tr><td>Stop-loss risk</td><td>${money(p.stopRisk?.totalUsd)}</td><td>${p.stopRisk?.missing?.length ? `${p.stopRisk.missing.length} open trade(s) lack a stop` : 'Recorded stops only'}</td></tr>
      <tr><td>Expected shortfall 95%</td><td>${money(p.expectedShortfall?.['95'])}</td><td>${p.days || 0} common daily observations</td></tr>
      <tr><td>Risk budget</td><td>${money(b?.riskBudgetUsd)}</td><td>${b ? `${number(b.riskBudgetPct, 2)}% of ${money(b.equity)}` : 'Not supplied'}</td></tr>
      <tr><td>Largest exposure</td><td>${concentration.length ? `${escape(concentration[0].ccy)} ${pct(concentration[0].sharePct)}` : '—'}</td><td>${concentration.length ? 'of gross non-USD exposure' : 'No exposure data'}</td></tr>
    </tbody></table></div>
    ${flags.length ? `<div class="fx-warn"><strong>Review flags</strong><ul>${flags.map(f => `<li>${escape(f)}</li>`).join('')}</ul></div>` : `<p class="mc-meta">No deterministic review flags were raised.</p>`}
    <h4 class="section-subtitle">Next actions</h4><ul>${(d.nextActions || []).map(a => `<li>${escape(a)}</li>`).join('')}</ul>
    <p class="mc-meta">Sources: ${escape((d.audit?.sources || []).join(' · '))}. AI is not used for this decision record.</p>`;
}

function importHtml(res) {
  const form = `<p class="mc-intro">Import closed and open trades from a MetaTrader 4 “Detailed Statement” or MetaTrader 5 “Trade History Report” (HTML) or a CSV with the same columns. Read-only: no broker login, no connection, no trading.</p>
    <div class="panel-actions"><input type="file" id="mt-file" accept=".htm,.html,.csv,text/html,text/csv" aria-label="Statement file"><button type="button" class="btn-secondary" id="mt-preview">Preview</button><button type="button" class="btn-primary" id="mt-import" disabled>Import into journal</button></div>`;
  if (!res) return form;
  if (res.error) return form + na(res.error);
  return form + `<p class="mc-meta">${escape(res.platform)} statement: ${res.found} trades found, ${res.new} new, ${res.duplicates} already imported, ${res.skipped} non-trade rows skipped${res.imported ? ` · <strong>${res.imported} imported</strong>` : ''}.</p>
    ${res.preview.length ? `<div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Ticket</th><th>Status</th><th>Symbol</th><th>Side</th><th>Lots</th><th>Entry</th><th>Exit</th><th>Opened (server)</th><th>Broker P&amp;L</th></tr></thead><tbody>
    ${res.preview.map(t => `<tr><td>${escape(t.ticket)}</td><td>${chip(t.status === 'new' ? 'fresh' : 'aging', t.status === 'new' ? 'New' : 'Already imported')}</td><td>${escape(t.symbol)}</td><td>${escape(t.direction)}</td><td>${number(t.lots, 2)}</td><td>${t.entry}</td><td>${t.exit ?? 'open'}</td><td>${escape(t.openedAt)}</td><td data-dir="${Math.sign(t.brokerProfit || 0)}">${t.brokerProfit == null ? '—' : number(t.brokerProfit, 2)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <p class="mc-meta">${escape(res.note)}</p>`;
}

async function readStatement() {
  const f = $('mt-file')?.files?.[0];
  if (!f) return null;
  const buf = new Uint8Array(await f.arrayBuffer());
  const enc = buf[0] === 0xff && buf[1] === 0xfe ? 'utf-16le' : buf[0] === 0xfe && buf[1] === 0xff ? 'utf-16be' : 'utf-8';   // MT5 reports are UTF-16
  return { content: new TextDecoder(enc).decode(buf), filename: f.name };
}

let lastImport = null;
const loaders = {
  health: async force => { const draw = r => set('pro-health-content', healthHtml(r.data, r.note)); draw(await runFeed('health', [], undefined, { cacheKey: 'health', force, onCached: draw })); },
  keys: async () => { const r = await runFeed('keys', ['status']); set('pro-keys-content', keysHtml(r.data, r.note)); },
  models: async force => { const draw = r => set('pro-models-content', modelsHtml(r.data, r.note)); draw(await runFeed('model-cards', [], undefined, { cacheKey: 'model-cards', force, onCached: draw })); },
  backtest: async force => { const draw = r => { btData = r; set('pro-backtest-content', backtestHtml(r.data, r.note, btModel)); }; draw(await runFeed('backtest-wf', force ? ['--refresh'] : [], undefined, { cacheKey: 'backtest-wf', onCached: draw })); },
  risk: async force => { const draw = r => set('pro-risk-content', riskHtml(r.data, r.note)); draw(await runFeed('risk', [], undefined, { cacheKey: 'risk', force, onCached: draw })); },
  research: async force => { const draw = r => set('pro-research-content', researchHtml(r.data, r.note)); draw(await runFeed('research-risk', [], undefined, { cacheKey: 'research-risk', force, onCached: draw })); },
  import: async () => { if (!$('mt-file')) set('pro-import-content', importHtml(lastImport)); },
};

export async function renderPro(force = false) {
  set('pro-status', force ? 'Refreshing…' : '');
  await Promise.all(Object.values(loaders).map(f => f(force)));
  set('pro-status', '');
}

export function initPro() {
  $('pro-refresh')?.addEventListener('click', () => void renderPro(true));
  document.addEventListener('submit', async e => {
    const form = e.target.closest?.('.key-form');
    if (!form) return;
    e.preventDefault();
    const input = form.querySelector('input');
    const value = input.value;
    input.value = '';                                  // never keep the secret in the DOM
    if (!value.trim()) return;
    const r = await runFeed('keys', ['set'], { name: form.dataset.key, value });
    set('pro-keys-content', keysHtml(r.data, r.note));
  });
  document.addEventListener('click', async e => {
    const del = e.target.closest?.('[data-key-delete]');
    if (del) { const r = await runFeed('keys', ['delete'], { name: del.dataset.keyDelete }); set('pro-keys-content', keysHtml(r.data, r.note)); }
    const pick = e.target.closest?.('[data-bt-model]');
    if (pick && btData) { btModel = pick.dataset.btModel; set('pro-backtest-content', backtestHtml(btData.data, btData.note, btModel)); return; }
    const cmd = e.target.closest?.('#mt-preview') ? 'preview' : e.target.closest?.('#mt-import') ? 'import' : null;
    if (!cmd) return;
    const body = await readStatement();
    if (!body) { lastImport = { error: 'Choose a statement file first.' }; set('pro-import-content', importHtml(lastImport)); return; }
    const r = await runFeed('broker-import', [cmd], body);
    lastImport = r.data || { error: r.note };
    const files = $('mt-file')?.files;
    set('pro-import-content', importHtml(lastImport));
    if (files && $('mt-file')) $('mt-file').files = files;
    if ($('mt-import')) $('mt-import').disabled = !(cmd === 'preview' && lastImport.new > 0);
    if (cmd === 'import') void loaders.risk();
  });
}
