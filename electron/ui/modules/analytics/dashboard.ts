// @ts-nocheck
import { $ } from '../core/dom';
import { escape, formatTimestamp, monthName, number } from '../core/format';
import { switchView } from '../shell/navigation';

async function renderAnalytics() {
  const container = $('analytics-content');
  if (!container) return;
  try {
    const result = window.electronAPI ? await window.electronAPI.getAnalytics() : await (await fetch('/api/analytics')).json();
    if (result.error) throw new Error(result.error);
    const metric = value => value === null || value === undefined ? '—' : number(value, 3);
    const c = result.calendar, m = result.indicators, t = result.technical;
    const g = result.goldBias || { scored: 0, pending: 0, hitRate: null, events: [], historical: null };
    const h = g.historical;
    // Percentages carry their sample size and 95% interval; tiny samples are flagged, not hidden.
    const withInterval = (rate, low, high, n, small) => {
      if (rate == null) return '—';
      const ci = low == null ? '' : ` (95% CI ${number(low * 100, 0)}–${number(high * 100, 0)}%)`;
      return `${number(rate * 100, 0)}%${ci} · n=${n}${small ? ' · small sample, not evidence of skill' : ''}`;
    };
    const shortRate = rate => rate == null ? '—' : `${number(rate * 100, 0)}%`;
    const hitRate = withInterval(g.hitRate, g.hitLow, g.hitHigh, g.scored, g.smallSample);
    const ds = h?.directionalStats;
    const histRate = h?.directionalHitRate == null ? '—' : withInterval(h.directionalHitRate, ds?.hitLow, ds?.hitHigh, h.directionalMonths || 0, ds?.smallSample);
    const strengthRow = key => {
      const row = h?.byStrength?.[key];
      if (!row || !row.scored) return `${key}: —`;
      const rate = row.hitRate == null ? '—' : `${number(row.hitRate * 100, 0)}%`;
      const ci = row.hitLow == null ? '' : `, CI ${number(row.hitLow * 100, 0)}–${number(row.hitHigh * 100, 0)}%`;
      return `${key}: ${rate} (n=${row.scored}${ci}${row.smallSample ? ', small sample' : ''})`;
    };
    const allRate = h?.allDirectionalHitRate == null ? null : `${number(h.allDirectionalHitRate * 100, 0)}%`;
    const histBlock = h && h.months
      ? `<p><strong>Historical backtest</strong> · ${histRate} hit rate on medium+ freezes · ${h.directionalMonths || 0} months · ${escape(monthName(h.fromMonth))} → ${escape(monthName(h.toMonth))}${allRate ? ` · all directional calls ${allRate} (${h.allDirectionalMonths || 0})` : ''}${h.allHitRate != null ? ` · all signals incl. choppy ${number(h.allHitRate * 100, 0)}% (${h.allMonths} months)` : ''}</p>
         <p class="${h.pointInTime ? 'accuracy-note' : 'fx-warn'}">${h.pointInTime ? '<span class="fx-chip" data-state="ok">Point-in-time</span> ' : '<span class="fx-chip" data-state="warning">Look-ahead</span> '}${escape(h.dataNote || '')}${h.lookAheadDirectionalHitRate != null ? ` The earlier look-ahead record showed ${number(h.lookAheadDirectionalHitRate * 100, 0)}% on ${h.lookAheadDirectionalMonths} directional months; that figure was inflated.` : ''}</p>
         <p class="accuracy-note">${escape(h.source || 'Change-led month-start vintage vs GC=F')}. Live Accuracy only freezes medium/strong setups. Strength split: ${strengthRow('weak')} · ${strengthRow('medium')} · ${strengthRow('strong')}. Weights were tuned on this history, so even the point-in-time figure is in-sample.</p>`
      : '<p class="accuracy-note">Historical backtest unavailable until macro series and gold history can be loaded.</p>';
    container.innerHTML = `<div class="analytics-summary"><article><span>Calendar forecasts</span><strong>${c.scored} scored</strong><small>${c.pending} pending · compared with consensus</small></article><article><span>Indicator forecasts</span><strong>${m.scored} scored</strong><small>${m.pending} pending · compared with persistence</small></article><article><span>Gold monthly bias</span><strong>${shortRate(g.hitRate)} live · ${shortRate(h?.directionalHitRate)} hist.</strong><small>Live: ${escape(hitRate)} · ${g.pending} pending</small></article><article><span>Technical analysis</span><strong>${t.total} snapshots</strong><small>Zone interactions tracked; no trade win rate</small></article></div>
    <section class="analytics-section"><h3>Economic calendar</h3><p class="accuracy-note">First eligible pre-release prediction and first recorded actual are frozen. Actuals may be provider or user recorded; first-release vintage is not guaranteed. Comparisons use matched releases.</p>${c.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release</th><th>Scored</th><th>AI MAE</th><th>Bias</th><th>Paired AI / consensus MAE</th></tr></thead><tbody>${c.groups.map(g=>`<tr><td>${escape(g.title)}</td><td>${g.count}</td><td>${metric(g.mae)} ${escape(g.unit)}</td><td>${metric(g.bias)} ${escape(g.unit)}</td><td>${metric(g.pairedModelMae)} / ${metric(g.consensusMae)} · ${g.consensusCount} matched</td></tr>`).join('')}</tbody></table></div>` : '<p>No scored calendar forecasts yet. Analyze an upcoming numeric release before its scheduled time to begin tracking.</p>'}<button id="analytics-open-calendar" class="btn-secondary">Calendar outcomes & source entries</button></section>
    <section class="analytics-section"><h3>Indicator forecasts</h3><p class="accuracy-note">Tracking begins with newly generated forecasts. The first estimate per indicator and target is frozen. Actuals are frozen on first observation by this tracker from downloaded data, which may already include revisions. Legacy forecasts are not retroactively scored. MAE and bias use each indicator’s displayed units; values across units are not pooled. Derived payroll levels are marked and are not independent forecasts.</p>${m.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator</th><th>Unit</th><th>Scored / pending</th><th>AI MAE</th><th>Persistence MAE</th><th>Bias</th></tr></thead><tbody>${m.groups.map(g=>`<tr><td>${escape(g.name)}${g.derived ? ' · derived' : ''}</td><td>${escape(g.unit)}</td><td>${g.scored} / ${g.pending}</td><td>${metric(g.mae)}</td><td>${metric(g.baselineMae)}</td><td>${metric(g.bias)}</td></tr>`).join('')}</tbody></table></div>` : '<p>No tracked indicator forecasts yet. Generate forecasts in Indicators to begin.</p>'}${m.events.length ? `<details><summary>Saved estimates and outcomes · latest 100</summary><div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator / target</th><th>Frozen at</th><th>Estimate / baseline</th><th>First observed actual</th></tr></thead><tbody>${m.events.map(r=>`<tr><td>${escape(r.name)}<br>${escape(r.targetDate)}</td><td>${escape(formatTimestamp(r.predictedAt))}</td><td>${metric(r.estimate)} / ${metric(r.baseline)} ${escape(r.unit)}</td><td>${r.actual === null ? 'Pending' : `${metric(r.actual)} ${escape(r.unit)}<br>${escape(formatTimestamp(r.actualRecordedAt))}`}</td></tr>`).join('')}</tbody></table></div></details>` : ''}</section>
    <section class="analytics-section"><h3>Gold monthly bias</h3><p class="accuracy-note">Change-led score (TIPS / Fed Funds / Treasuries / USD). First medium+ freeze for each calendar month is kept (month-start vintage). Weak and choppy stay display-only. After the month ends, gold returns classify the outcome as bullish (≥ +1%), bearish (≤ −1%), or choppy. Hit rate is directional agreement only — not a trade P&amp;L.</p>${histBlock}${g.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Month</th><th>Frozen bias</th><th>Score</th><th>Gold return</th><th>Actual / hit</th></tr></thead><tbody>${g.events.map(r=>`<tr><td>${escape(monthName(r.month))}</td><td>${escape(r.label || r.bias)}${r.strength ? ` · ${escape(r.strength)}` : ''}</td><td>${r.net >= 0 ? '+' : ''}${number(r.net, 1)}</td><td>${r.actualReturn === null || r.actualReturn === undefined ? 'Pending' : `${r.actualReturn >= 0 ? '+' : ''}${number(r.actualReturn, 2)}%`}</td><td>${r.actualBias ? `${escape(r.actualBias)}${r.hit ? ' · hit' : ' · miss'}` : 'Pending'}</td></tr>`).join('')}</tbody></table></div>` : '<p>No frozen monthly gold biases yet. Open XAU/USD relative value to freeze this month’s bias.</p>'}</section>
    <section class="analytics-section"><h3>Technical zone outcomes</h3><p class="accuracy-note">Snapshots are saved only when you request analysis. The connected feed evaluates later closed candles that began after the analysis completed. A touch means price overlapped the zone; invalidation means a close beyond its boundary. These are descriptive outcomes, not profitable trades. Missing candle coverage is flagged. Earlier analyses are not imported.</p>${t.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Analyzed / timeframe</th><th>Bias</th><th>Zones</th><th>Later bars / coverage</th></tr></thead><tbody>${t.events.map(r=>`<tr><td>${escape(formatTimestamp(r.analyzedAt))}<br>${escape(r.timeframe)}</td><td>${escape(r.bias)}</td><td>${r.zones.length ? r.zones.map(z=>`${escape(z.label)}: ${escape(z.outcome)}${z.firstTouch ? ` · touched ${escape(formatTimestamp(z.firstTouch))}` : ''}${z.invalidatedAt ? ` · invalidated ${escape(formatTimestamp(z.invalidatedAt))}` : ''}`).join('<br>') : 'No zones identified'}</td><td>${r.evaluatedBars} · ${escape(r.coverage)}</td></tr>`).join('')}</tbody></table></div>` : '<p>No saved technical snapshots yet. Click Analyze & mark POI on the gold chart to begin.</p>'}</section>
    <section class="analytics-section"><h3>Coverage & interpretation</h3><p>Macro regime, USD scorecard and tactical playbooks still have no validated outcome score. Gold monthly bias tracks medium+ live freezes and a change-led GC=F backtest separately.</p><p class="accuracy-note">Small samples do not establish predictive skill. Calendar, indicator, gold-bias and zone metrics measure different things and are not pooled into one accuracy percentage.</p></section>`;
    $('analytics-open-calendar').addEventListener('click', () => { switchView('calendar'); $('calendar-accuracy-panel').open = true; $('calendar-accuracy-panel').scrollIntoView({behavior:'smooth'}); });
  } catch (err) { container.textContent = `Accuracy dashboard unavailable: ${err.message}`; }
}

function initAnalytics() {
    $('refresh-analytics').addEventListener('click', renderAnalytics);
}

export { initAnalytics, renderAnalytics };
