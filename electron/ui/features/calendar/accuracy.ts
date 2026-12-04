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
    const pending = result.events.filter((r: any) => r.actual === null && Date.parse(r.scheduledAt) <= Date.now());
    // Hit rates are shown with their 95% range, and called evidence only once enough calls are graded.
    const rate = (hits: number, n: number, low: any, high: any, enough: boolean) => !n ? '—'
      : `${hits}/${n} · ${number(100 * hits / n, 0)}%<br><small>${enough ? '' : 'too few to judge · '}95% range ${number(100 * low, 0)}–${number(100 * high, 0)}%</small>`;
    const cohorts = (result.cohorts || []).filter((c: any) => c.scored || c.pending || c.goldN || c.goldPending);
    const goldCell = (r: any) => {
      if (!r.goldDirection) return '—';
      const m = r.goldMove;
      const moved = m ? `<br><small class="${m.pct > 0 ? 'text-up' : m.pct < 0 ? 'text-down' : ''}">${m.pct > 0 ? '+' : ''}${number(m.pct, 2)}% in 60 min</small>` : '<br><small>move pending</small>';
      return `${escape(r.goldDirection)}${r.goldBasis === 'rule' ? ' <small>(rule)</small>' : ''}${moved}`;
    };
    container.innerHTML = `
      <p>${result.scored} scored · ${result.pending} pending. The first prediction completed before each release is frozen; re-analysis cannot overwrite it.</p>
      ${cohorts.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Estimates</th><th>Scored</th><th>Closer / further than consensus</th><th>Surprise direction right</th><th>Gold call right</th></tr></thead><tbody>${cohorts.map((c: any) => `<tr><td>${escape(c.label)}</td><td>${c.scored}${c.pending ? ` <small>+${c.pending} pending</small>` : ''}</td><td>${c.closer} / ${c.further}${c.tie ? ` <small>(${c.tie} tied)</small>` : ''}</td><td>${rate(c.directionHits, c.directionN, c.hitLow, c.hitHigh, c.enough)}</td><td>${rate(c.goldHits, c.goldN, c.goldLow, c.goldHigh, c.goldEnough)}${c.goldPending ? `<br><small>${c.goldPending} awaiting the gold move</small>` : ''}</td></tr>`).join('')}</tbody></table></div>
      <p class="accuracy-note">Surprise direction: whether the actual landed on the side of the consensus the estimate leaned to. Gold call: whether XAU/USD moved that way in the 60 minutes after the release (indicative 15-minute candles). Below ${result.minIndependent} graded calls a hit rate is not evidence of skill.</p>` : ''}
      <p class="accuracy-note">Actuals are first recorded values from the calendar provider or your source entry, not guaranteed first-release vintages. AI post-mortems are excluded. Bias = prediction minus actual. Comparisons with consensus use the same releases.</p>
      ${result.groups.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release</th><th>Scored</th><th>Mean absolute error</th><th>Bias</th><th>AI / consensus MAE (paired)</th></tr></thead><tbody>${result.groups.map((g: any) => `<tr><td>${escape(g.title)}</td><td>${g.count}</td><td>${metric(g.mae, g.unit)}</td><td>${metric(g.bias, g.unit)}</td><td>${metric(g.pairedModelMae, g.unit)} / ${metric(g.consensusMae, g.unit)} (${g.consensusCount})</td></tr>`).join('')}</tbody></table></div>` : '<p>No scored predictions yet. New numeric pre-release predictions will appear here.</p>'}
      ${result.events.length ? `<div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Release / scheduled</th><th>Frozen prediction</th><th>Consensus</th><th>Actual / source</th><th>Absolute error</th><th>Gold call / move</th></tr></thead><tbody>${result.events.map((r: any) => `<tr><td>${escape(r.title)}<br><small>${escape(formatTimestamp(r.scheduledAt))}</small></td><td>${escape(r.prediction)}<br><small>${escape(formatTimestamp(r.predictedAt))} · ${r.groundingStatus === 'grounded' ? 'Search-grounded' : r.inputs?.length ? `${r.inputs.length} FRED inputs` : 'Unverified'}</small></td><td>${escape(r.consensus || '—')}</td><td>${r.actual === null ? 'Pending' : `${escape(r.actual)}<br><a href="${escape(r.actualSource)}" target="_blank" rel="noopener noreferrer">${escape(r.actualSourceKind)}</a>`}</td><td>${metric(r.absoluteError, r.errorUnit)}</td><td>${goldCell(r)}</td></tr>`).join('')}</tbody></table></div>` : ''}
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
