import { renderAnalytics } from '../analytics/dashboard';
import { $ } from '../../core/dom';
import { dateLabel, escape, fmt, number, sanitizeEngineText } from '../../core/format';
import { showProgressToast, showToast } from '../../core/notifications';
import { service, state } from '../../core/state';
import { renderExogenous } from '../gold/relative-value';
import { updateAllTimestamps } from '../../shell/timestamps';
import { apiFetch, apiPost } from '../../data/api';
import { waitForJob } from '../../data/jobs';
import { checkSummary, claimMark, claimsHtml } from '../../components/claims';

function refreshLabel(text: string) {
  const span = $('refresh')?.querySelector('span');
  if (span) span.textContent = text;
}

function predictLabel(text: string) {
  const span = $('predict')?.querySelector('span');
  if (span) span.textContent = text;
}

function showForecast(result: any) {
  service.forecast = result;
  updateAllTimestamps();
  if (state.view === 'exogenous') renderExogenous();
  if (!result) return;

  if (state.view === 'accuracy') renderAnalytics();
  const rows = result.predictions.map((p: any) => {
    const s = DATA.series.find((x: any) => x.id === p.id);
    if (!s) return '';
    const actual = s.points.find((x: any) => x[0] === p.target_date);
    return `
      <tr>
        <td><strong>${escape(p.name)}</strong><span class="date-sub">${dateLabel(p.target_date)}</span></td>
        <td style="color: var(--accent-purple); font-weight: 700; font-family: var(--font-mono);">${fmt(s, p.estimate)} ${claimMark('estimate', p.check?.estimate?.why || 'A prediction: it cannot be checked until the number is released. The accuracy tracker grades it afterwards.')}<span class="date-sub">Range ${fmt(s, p.low)} to ${fmt(s, p.high)}</span></td>
        <td style="font-family: var(--font-mono);">${fmt(s, p.baseline)}<span class="date-sub">Baseline MAE: ${number(p.baseline_mae, s.decimals)}</span></td>
        <td style="font-family: var(--font-mono);">${actual ? `Published: <strong>${fmt(s, actual[1])}</strong>` : '<span class="badge-pill">Awaiting Release</span>'}</td>
        <td><div style="font-size: var(--fs-body); color: var(--text-secondary); line-height: var(--lh-snug);">${claimsHtml(p.check?.reason, sanitizeEngineText(p.reason), { source: 'figures: observed data' })}${p.risk ? `<div class="date-sub">Risk:</div>${claimsHtml(p.check?.risk, sanitizeEngineText(p.risk), { source: 'figures: observed data' })}` : ''}</div></td>
      </tr>
    `;
  }).join('');

  const displayModel = 'Intelligent Engine';
  $('forecast-results').innerHTML = `
    <div style="margin-bottom: var(--sp-4); font-size: var(--fs-body); background: var(--bg-inset); padding: var(--sp-3) var(--sp-4); border-radius: var(--radius-sm); border: 1px solid var(--border);">
      <div style="font-weight: 700; color: var(--text-highlight); margin-bottom: var(--sp-1);">${displayModel} · Generated ${escape(result.generatedAt)}</div>
      <p class="mc-meta" style="margin: 0 0 var(--sp-1);">${checkSummary(result.check?.outlook)} · every estimate is marked ⚠️ until its release is published</p>
      <div style="color: var(--text-secondary);">${claimsHtml(result.check?.outlook, sanitizeEngineText(result.outlook), { source: 'figures: observed data' })}</div>
    </div>
    <div class="table-scroll"><table class="indicators-table"><thead><tr><th>Indicator / Target</th><th>Intelligent Forecast</th><th>Persistence Baseline</th><th>Outcome</th><th>Rationale</th></tr></thead><tbody>${rows}</tbody></table></div>
  `;
}

async function connectService() {
  // If inside Electron
  if (window.electronAPI) {
    service.connected = true;
    service.keyConfigured = true;
    service.model = 'Intelligent Engine';
    $('connection-status').innerHTML = '<span style="color: var(--bullish);">● Quantra Terminal Ready · Local FRED & Intelligent Engine Connected</span>';
    $('refresh').disabled = false;
    $('predict').disabled = false;

    try {
      const savedForecast = await window.electronAPI.getForecast();
      if (savedForecast) showForecast(savedForecast);
    } catch (e) { console.warn('Saved forecast could not be loaded:', e); }
    return;
  }

  // If served via web HTTP
  if (location.protocol === 'file:') {
    $('connection-status').textContent = 'Open via http://127.0.0.1:8765 or Electron for live FRED updates and Intelligent Engine forecasting.';
    return;
  }

  try {
    const response = await apiFetch('/api/status');
    const r = await response.json();
    Object.assign(service, { connected: true, keyConfigured: r.keyConfigured, csrf: r.csrf, model: 'Intelligent Engine' });
    $('connection-status').innerHTML = `<span style="color: var(--bullish);">● Connected to Backend · Intelligent Engine</span>`;
    $('refresh').disabled = false;
    $('predict').disabled = !r.keyConfigured;

    const fRes = await apiFetch('/api/forecast');
    const f = await fRes.json();
    if (f.forecast) showForecast(f.forecast);
  } catch {
    $('connection-status').textContent = 'Local server unavailable.';
  }
}

function initForecastControls() {
    // Refresh FRED Data
    $('refresh').addEventListener('click', async () => {
      $('refresh').disabled = true;
      $('refresh-icon').classList.add('spin');
      refreshLabel('Refreshing…');
      const progress = showProgressToast('FRED Sync', 'Downloading latest observations…', 'refresh-cw');
  
      try {
        if (window.electronAPI) {
          const res = await window.electronAPI.refreshFred();
          if (res.success) {
            progress.close();
            showToast('FRED series updated successfully', 'success', 'FRED Sync Complete');
            setTimeout(() => location.reload(), 600);
          } else {
            throw new Error(res.error || 'Refresh failed');
          }
        } else {
          const res = await apiPost('/api/refresh', service.csrf);
          const body = await res.json().catch(() => ({}));
          if (res.status === 202 || body.accepted) {
            await waitForJob('Refresh', {
              onProgress: ({ text, pct }) => {
                progress.update(`FRED ${text}`, pct);
                refreshLabel(typeof pct === 'number' ? `Refreshing… ${pct}%` : 'Refreshing…');
              },
            });
            progress.close();
            showToast('Data refreshed', 'success', 'Data Sync Complete');
            setTimeout(() => location.reload(), 600);
            return;
          }
          if (!res.ok) throw new Error(body.error || 'Web refresh failed');
          progress.close();
          showToast('Data refreshed', 'success', 'Data Sync Complete');
          setTimeout(() => location.reload(), 600);
        }
      } catch (err: any) {
        progress.close();
        showToast(`Refresh error: ${err.message}`, 'error', 'FRED Sync Error');
      } finally {
        $('refresh').disabled = false;
        $('refresh-icon').classList.remove('spin');
        refreshLabel('Refresh data');
      }
    });
  
    // Generate Intelligent Engine Forecasts
    $('predict').addEventListener('click', async () => {
      $('predict').disabled = true;
      $('predict-icon').classList.add('spin');
      predictLabel('Forecasting…');
      const progress = showProgressToast('Intelligent Engine', 'Generating forward nowcasts…', 'sparkles');
  
      try {
        if (window.electronAPI) {
          const res = await window.electronAPI.generateForecast();
          if (res.success && res.forecast) {
            progress.close();
            showForecast(res.forecast);
            showToast('Predictions generated', 'success', 'Intelligent Engine');
          } else {
            throw new Error(res.error || 'Forecast generation failed.');
          }
        } else {
          const res = await apiPost('/api/forecast', service.csrf);
          const data = await res.json().catch(() => ({}));
          if (res.status === 202 || data.accepted) {
            await waitForJob('Forecast', {
              onProgress: ({ text, pct }) => {
                progress.update(text, pct);
                predictLabel(typeof pct === 'number' ? `Forecasting… ${pct}%` : 'Forecasting…');
              },
            });
            progress.close();
            const fRes = await apiFetch('/api/forecast');
            const f = await fRes.json();
            if (f.forecast) {
              showForecast(f.forecast);
              showToast('Predictions generated', 'success', 'Intelligent Engine');
            } else {
              throw new Error('Forecast finished but no result was saved.');
            }
            return;
          }
          if (data.forecast) {
            progress.close();
            showForecast(data.forecast);
            showToast('Predictions generated', 'success', 'Intelligent Engine');
          } else {
            throw new Error(data.error || 'Forecast failed.');
          }
        }
      } catch (err: any) {
        progress.close();
        showToast(err.message, 'error', 'Intelligent Engine Error');
      } finally {
        $('predict').disabled = false;
        $('predict-icon').classList.remove('spin');
        predictLabel('Generate Forecasts');
      }
    });
}

export { connectService, initForecastControls };
