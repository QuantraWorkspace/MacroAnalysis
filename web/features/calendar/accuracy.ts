import { $ } from '../../core/dom';
import { escape, formatTimestamp, number } from '../../core/format';
import { showToast } from '../../core/notifications';
import { apiJson, apiPostJson, apiStatus } from '../../data/api';

async function renderAccuracy() {
  const container = $('accuracy-content');
  if (!container) return;
  try {
    const result = window.electronAPI
      ? await window.electronAPI.getAccuracy()
      : await apiJson('/api/accuracy');
    if (result.error) throw new Error(result.error);
    const metric = (v: any, unit: any) => v === null || v === undefined ? '—' : `${number(v, 3)} ${escape(unit || '')}`;
    const events = Array.isArray(result.events) ? result.events : [];
    const groups = Array.isArray(result.groups) ? result.groups : [];
    const legacyGroups = Array.isArray(result.legacyGroups) ? result.legacyGroups : [];
    const pending = events.filter((r: any) => r.actual === null && Date.parse(r.scheduledAt) <= Date.now());
    // Hit rates are shown with their 95% range, and called evidence only once enough calls are graded.
    const minN = Number(result.minIndependent) || 30;
    const gateBar = (n: number, enough: boolean) => {
      const pct = Math.min(100, Math.round((n / minN) * 100));
      return `<div class="acc-gate-wrap" title="${n} of ${minN} calls needed for statistical significance"><span class="acc-gate-bar"><span class="acc-gate-fill${enough ? ' is-ready' : ''}" style="width:${pct}%"></span></span><small>${n}/${minN}</small></div>`;
    };
    const rate = (hits: number, n: number, low: any, high: any, enough: boolean, showGate = false) => !n ? '—'
      : `${hits}/${n} · ${number(100 * hits / n, 0)}%${low != null && high != null ? `<br><small>${enough ? '' : 'too few to judge · '}95% range ${number(100 * low, 0)}–${number(100 * high, 0)}%</small>` : ''}${showGate ? gateBar(n, enough) : ''}`;
    const cohorts = (result.cohorts || []).filter((c: any) => c.scored || c.pending || c.goldN || c.goldPending || c.gold15mN || c.gold15mPending);
    const goldMoveLine = (m: any, windowLabel: string) => m && m.pct !== null && m.pct !== undefined
      ? `<small class="${m.pct > 0 ? 'text-up' : m.pct < 0 ? 'text-down' : ''}">${windowLabel}: ${m.pct > 0 ? '+' : ''}${number(m.pct, 2)}%</small>`
      : '';
    const goldCell = (r: any) => {
      if (!r.goldDirection) return '—';
      const movesHtml = [goldMoveLine(r.goldMove15m, '15m'), goldMoveLine(r.goldMove, '60m')].filter(Boolean).join('');
      const moved = movesHtml ? `<div class="acc-move-list">${movesHtml}</div>` : '<br><small>move pending</small>';
      const basis = r.goldBasis === 'rule'
        ? ' <small>(rule)</small>'
        : r.goldBasis === 'bundle-composite'
          ? ' <small>(bundle)</small>'
          : r.goldBasis === 'bundle-sibling'
            ? ' <small>(bundle sibling)</small>'
            : '';
      return `${escape(r.goldDirection)}${basis}${moved}`;
    };
    const pairedCell = (modelMae: any, benchMae: any, count: any, unit: any) => {
      if (modelMae == null || benchMae == null) return `— / — (${count ?? 0})`;
      const cls = modelMae < benchMae - 1e-9 ? 'acc-win' : modelMae > benchMae + 1e-9 ? 'acc-loss' : '';
      return `<span class="${cls}">${metric(modelMae, unit)}</span> / ${metric(benchMae, unit)} (${count ?? 0})`;
    };
    const groupRows = (rows: any[]) => rows.map((g: any) => `<tr><td>${escape(g.title)}</td><td>${g.count}</td><td>${metric(g.mae, g.unit)}</td><td>${metric(g.bias, g.unit)}</td><td>${pairedCell(g.pairedModelMae, g.consensusMae, g.consensusCount, g.unit)}</td><td>${pairedCell(g.pairedModelPersistenceMae, g.persistenceMae, g.persistenceCount, g.unit)}</td></tr>`).join('');
    const splitSummary = result.blindScored != null || result.legacyScored != null
      ? ` (${result.blindScored ?? 0} blind · ${result.legacyScored ?? 0} legacy v1)`
      : '';
    const legacySection = legacyGroups.length
      ? `<details class="accuracy-legacy"><summary>Legacy (v1) estimates excluded from blind MAE benchmarks · ${result.legacyScored ?? 0} scored</summary><div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release (legacy v1)</th><th>Scored</th><th>Mean absolute error</th><th>Bias</th><th>AI / consensus MAE (paired)</th><th>AI / persistence MAE (paired)</th></tr></thead><tbody>${groupRows(legacyGroups)}</tbody></table></div></details>`
      : (result.legacyScored ? `<p class="accuracy-note">Legacy (v1) estimates (${result.legacyScored} scored) are excluded from the blind MAE benchmarks above.</p>` : '');
    container.innerHTML = `
      <p>${result.scored ?? 0} scored${splitSummary} · ${result.pending ?? 0} pending. The first prediction completed before each release is frozen; re-analysis cannot overwrite it.</p>
      ${cohorts.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Estimates</th><th>Scored</th><th>Closer / further vs consensus</th><th>Closer / further vs previous</th><th>Surprise direction right</th><th>Gold 15m right</th><th>Gold 60m right</th></tr></thead><tbody>${cohorts.map((c: any) => {
        const vsPrev = (c.closerThanPrevious || c.furtherFromPrevious || c.tiePrevious)
          ? `${c.closerThanPrevious ?? 0} / ${c.furtherFromPrevious ?? 0}${c.tiePrevious ? ` <small>(${c.tiePrevious} tied)</small>` : ''}`
          : '—';
        const g15 = c.gold15mN
          ? `${c.gold15mHits}/${c.gold15mN} · ${number(100 * c.gold15mHits / c.gold15mN, 0)}%`
          : (c.gold15mPending ? `<small>${c.gold15mPending} pending</small>` : '—');
        return `<tr><td>${escape(c.label)}</td><td>${c.scored}${c.pending ? ` <small>+${c.pending} pending</small>` : ''}</td><td>${c.closer} / ${c.further}${c.tie ? ` <small>(${c.tie} tied)</small>` : ''}</td><td>${vsPrev}</td><td>${rate(c.directionHits, c.directionN, c.hitLow, c.hitHigh, c.enough, true)}</td><td>${g15}</td><td>${rate(c.goldHits, c.goldN, c.goldLow, c.goldHigh, c.goldEnough)}${c.goldPending ? `<br><small>${c.goldPending} awaiting move</small>` : ''}</td></tr>`;
      }).join('')}</tbody></table></div>
      <p class="accuracy-note">Surprise direction: whether the actual landed on the side of the consensus the estimate leaned to. Gold call: XAU/USD move over 15m (initial impulse) and 60m (follow-through) on indicative 15-minute candles. Below ${result.minIndependent} graded calls a hit rate is not evidence of skill.</p>` : ''}
      <p class="accuracy-note">Actuals are first recorded values. When ForexFactory is blocked, the fallback prefers the ALFRED vintage on the release date and labels a revised FRED print when that vintage is unavailable. AI post-mortems are excluded. Bias = prediction minus actual. Comparisons with consensus and naive persistence (previous) use paired releases.</p>
      ${groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release (blind v2+)</th><th>Scored</th><th>Mean absolute error</th><th>Bias</th><th>AI / consensus MAE (paired)</th><th>AI / persistence MAE (paired)</th></tr></thead><tbody>${groupRows(groups)}</tbody></table></div>` : '<p>No scored blind predictions yet. New numeric pre-release predictions (v2+) will appear here.</p>'}
      ${legacySection}
      ${events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release / scheduled</th><th>Frozen prediction</th><th>Consensus</th><th>Actual / source</th><th>Absolute error</th><th>Gold call / move</th></tr></thead><tbody>${events.map((r: any) => {
        const leadTime = r.hoursBeforeRelease != null ? ` · ${number(r.hoursBeforeRelease, 1)}h before` : '';
        const rerun = r.latestResearchPrediction && r.latestResearchPrediction !== r.prediction
          ? `<br><small>Latest re-run: ${escape(r.latestResearchPrediction)}</small>`
          : '';
        return `<tr><td>${escape(r.title)}<br><small>${escape(formatTimestamp(r.scheduledAt))}</small></td><td>${escape(r.prediction)}<br><small>${escape(formatTimestamp(r.predictedAt))}${leadTime} · ${r.groundingStatus === 'grounded' ? (r.crawlUsed ? 'Crawl-grounded' : 'Search-grounded') : r.inputs?.length ? `${r.inputs.length} FRED inputs` : 'Unverified'}</small>${rerun}</td><td>${escape(r.consensus || '—')}</td><td>${r.actual === null ? 'Pending' : `${escape(r.actual)}<br><a href="${escape(r.actualSource)}" target="_blank" rel="noopener noreferrer">${escape(r.actualSourceKind)}</a>`}</td><td>${metric(r.absoluteError, r.errorUnit)}</td><td>${goldCell(r)}</td></tr>`;
      }).join('')}</tbody></table></div>` : ''}
      ${pending.length ? `<form id="accuracy-form" class="accuracy-form"><label>Released event<select id="accuracy-event" required>${pending.map((r: any) => `<option value="${escape(r.eventId)}">${escape(r.title)} · ${escape(formatTimestamp(r.scheduledAt))}</option>`).join('')}</select></label><label>Actual with unit<input id="accuracy-actual" placeholder="e.g. 150K or 0.3%" maxlength="100" required></label><label>Release source URL<input id="accuracy-source" type="url" placeholder="https://…" maxlength="2000" required></label><button class="btn-secondary" type="submit">Record actual</button><p class="accuracy-note">Check the release and units carefully. This freezes the first-recorded actual.</p></form>` : ''}
    `;
    const form = $('accuracy-form');
    if (form) form.addEventListener('submit', async (e: any) => {
      e.preventDefault();
      const button = form.querySelector('button');
      button.disabled = true;
      try {
        const eventId = $('accuracy-event').value;
        const actual = $('accuracy-actual').value;
        const sourceUrl = $('accuracy-source').value;
        let saved: any;
        if (window.electronAPI) saved = await window.electronAPI.recordActual(eventId, actual, sourceUrl);
        else {
          const status = await apiStatus();
          saved = await apiPostJson('/api/accuracy/actual', status.csrf, {eventId, actual, sourceUrl});
        }
        if (saved.error) throw new Error(saved.error);
        showToast('Actual recorded. Accuracy updated.', 'success');
        await renderAccuracy();
      } catch (err: any) { showToast(err.message, 'error'); }
      finally { button.disabled = false; }
    });
  } catch (err: any) { container.textContent = `Accuracy tracker unavailable: ${err.message}`; }
}

export { renderAccuracy };
