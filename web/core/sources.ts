import { calendarState } from '../features/calendar/state';
import { $ } from './dom';
import { escape, formatTimestamp } from './format';

function sourceHealth(s: any) {
  const latest = s.points?.at(-1);
  const retrieved = Date.parse(s.retrievedAt || '');
  const age = latest ? (Date.now() - Date.parse(latest[0])) / 86400000 : Infinity;
  if (!latest) return { label: 'No observations', state: 'warning' };
  if (s.release?.state === 'overdue' && s.release.manual) return { label: 'Update overdue', state: 'warning' };
  if (s.status === 'refresh_failed') return { label: 'Refresh failed · retained data', state: 'warning' };
  if (DATA.mode !== 'current') return { label: 'Archive', state: 'warning' };
  if (age > (s.step === 3 ? 220 : 100)) return { label: 'Older observation', state: 'warning' };
  if (!Number.isFinite(retrieved)) return { label: 'Retrieval time unknown', state: 'warning' };
  if (Date.now() - retrieved > 7 * 86400000) return { label: 'Refresh due', state: 'warning' };
  if (s.release?.state === 'overdue') return { label: 'New release expected', state: 'warning' };
  if (s.status === 'manual_snapshot') return { label: 'Manually verified snapshot', state: 'manual' };
  return { label: 'Recently retrieved', state: 'good' };
}

function sourceBadge(s: any) {
  const health = sourceHealth(s);
  return `<span class="source-status" data-state="${health.state}">${escape(health.label)}</span>`;
}

function renderSourceStatus(opts: { light?: boolean } = {}) {
  const flagged = DATA.series.filter((s: any) => sourceHealth(s).state === 'warning');
  const manual = DATA.series.filter((s: any) => s.status === 'manual_snapshot');
  const macro = flagged.length
    ? `${flagged.length} indicator${flagged.length === 1 ? '' : 's'} need attention · updated ${formatTimestamp(DATA.refreshedAt)}`
    : `${DATA.series.length} indicators current · updated ${formatTimestamp(DATA.refreshedAt)}`;
  for (const id of ['overview-source-status', 'indicators-source-status']) {
    if ($(id)) {
      $(id).textContent = macro;
      $(id).dataset.state = flagged.length ? 'warning' : '';
    }
  }
  if ($('sidebar-status')) {
    $('sidebar-status').dataset.state = flagged.length ? 'warning' : 'good';
    $('side-status-health').textContent = flagged.length
      ? `${flagged.length} source${flagged.length === 1 ? '' : 's'} need${flagged.length === 1 ? 's' : ''} attention`
      : 'No sources need attention';
  }
  if ($('fx-source-status')) $('fx-source-status').textContent = 'Indicative XAUS gold feed · US macro readings follow the selected cutoff.';
  const vintageCount = DATA.series.filter((s: any) => s.vintageStatus === 'first-release').length;
  const vintageNote = vintageCount
    ? `${vintageCount} FRED series carry ALFRED first-release vintages. Live cutoff uses the latest published values; an earlier cutoff uses prints released by that month-end.`
    : 'First-release vintages are not loaded yet. Refresh after FRED_API_KEY is set to attach ALFRED history.';
  if ($('overview-vintage-note')) $('overview-vintage-note').textContent = vintageNote;
  if ($('calendar-source-status')) {
    const actualsState = ({current: 'checked · delayed updates', stale: 'cached / stale', unavailable: 'unavailable'} as Record<string, string>)[calendarState.data?.actualsStatus] || calendarState.data?.actualsStatus || 'limited coverage';
    const actuals = `${calendarState.data?.actualsSource || 'Released values'}: ${actualsState}`;
    const actualsTime = calendarState.data?.actualsFetchedAt ? ` · values checked ${formatTimestamp(calendarState.data.actualsFetchedAt)}` : '';
    const warning = [calendarState.data?.actualsWarning, calendarState.data?.warning, calendarState.refreshError].filter(Boolean).join(' · ');
    $('calendar-source-status').textContent = calendarState.data?.error
      ? `Calendar unavailable · ${calendarState.data.error}`
      : calendarState.data
        ? `${calendarState.data.source || 'Calendar provider'} · schedule ${calendarState.data.stale ? 'cached / stale' : 'retrieved'} ${formatTimestamp(calendarState.data.fetchedAt)} · ${actuals}${actualsTime}${warning ? ` · ${warning}` : ''} · times shown in your local timezone`
        : 'Calendar · waiting for provider';
    $('calendar-source-status').dataset.state = calendarState.data?.error ? 'error' : (calendarState.data?.stale || warning) ? 'warning' : '';
  }
  // Full indicator health table is expensive; skip on nav chrome updates.
  if (opts.light) return;
  if ($('source-health-content')) $('source-health-content').innerHTML = `<p class="accuracy-note">Reference periods identify observations. Retrieval times show when the app downloaded or verified data. Live views use the latest published series. An earlier cutoff uses ALFRED first-release vintages when they are loaded. ISM PMI refreshes from the latest official report, and the last verified snapshot is kept if that download is unavailable. Next-release dates are estimated from each series' usual publication lag and can shift with holidays.</p><div class="accuracy-scroll"><table class="accuracy-table"><thead><tr><th>Indicator</th><th>Status</th><th>Latest reference period</th><th>Next release (approx.)</th><th>Retrieved / verified</th><th>Source</th></tr></thead><tbody>${DATA.series.map((s: any) => `<tr><td>${escape(s.name)}</td><td>${sourceBadge(s)}</td><td>${escape(s.points?.at(-1)?.[0] || '—')}</td><td>${s.release ? `${escape(s.release.expectedRelease)}${s.release.state !== 'current' ? ` · <strong>${escape(s.release.state)}</strong>` : ''}` : '—'}</td><td>${escape(formatTimestamp(s.retrievedAt))}</td><td>${/^https:\/\//.test(s.url || '') ? `<a href="${escape(s.url)}" target="_blank" rel="noopener noreferrer">${escape(s.provider || 'Source')} · ${escape(s.seriesId || s.id)}</a>` : escape(s.provider || DATA.source)}</td></tr>`).join('')}</tbody></table></div>`;
}

export { renderSourceStatus, sourceBadge, sourceHealth };
