import { every } from '../../core/timers';
import { calendarState } from './state';
import { runAlertCheck } from '../alerts/center';
import { renderNextEventCard } from './event-day';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from '../../data/offline';
import { renderSourceStatus } from '../../core/sources';
import { state } from '../../core/state';
import { renderDailyBriefing } from '../overview/briefing';
import { updateAllTimestamps } from '../../shell/timestamps';
import { INTERVALS_MS, TIMEOUTS_MS } from '../../core/config';
import { apiFetch } from '../../data/api';

let calendarRequest: any = null;
let refreshCalendar: () => void;
let pollHandle: ReturnType<typeof setInterval> | null = null;
let pollMs = INTERVALS_MS.calendarPoll;

function desiredPollMs(result?: any): number {
  const pending = Number(result?.pendingActuals || calendarState.data?.pendingActuals || 0);
  const fromServer = Number(result?.actualsPollSeconds ?? calendarState.data?.actualsPollSeconds);
  if (pending > 0 && Number.isFinite(fromServer) && fromServer > 0) {
    return Math.max(10, fromServer) * 1000;
  }
  return INTERVALS_MS.calendarPoll;
}

function armCalendarPoll(ms: number) {
  const next = Math.max(10_000, ms);
  if (pollHandle && pollMs === next) return;
  if (pollHandle) clearInterval(pollHandle);
  pollMs = next;
  pollHandle = every(refreshVisibleCalendar, pollMs);
}

async function fetchCalendar() {
  if (calendarRequest) return calendarRequest;
  calendarRequest = (async () => {
    try {
      let result: any;
      if (window.electronAPI) result = await withTimeout(window.electronAPI.getCalendar(), TIMEOUTS_MS.calendar, 'Calendar request timed out.');
      else {
        const response = await withTimeout(apiFetch('/api/calendar'), TIMEOUTS_MS.calendar, 'Calendar request timed out.');
        result = await response.json();
        if (!response.ok) throw new Error(result?.error || 'Calendar refresh failed.');
      }
      if (result?.error || !Array.isArray(result?.events)) throw new Error(result?.error || 'The calendar returned an invalid response.');
      calendarState.data = result;
      calendarState.refreshError = '';
      if (!result.offline) saveLastGood('calendar', result);
      calendarState.offline = result.offline ? offlineText(result.cachedAt || result.fetchedAt, result.offlineReason || 'provider unreachable') : '';
      armCalendarPoll(desiredPollMs(result));
      return true;
    } catch (err: any) {
      calendarState.refreshError = `Refresh failed: ${err.message}. Showing the last received data.`;
      if (!calendarState.data || calendarState.data.error) {
        const cached = loadLastGood('calendar');
        calendarState.data = cached?.data?.events ? { ...cached.data, stale: true, offline: true, cachedAt: cached.savedAt } : { error: err.message };
      }
      calendarState.offline = calendarState.data.error ? `Calendar offline · ${err.message} · no cached schedule yet` : offlineText(calendarState.data.cachedAt || calendarState.data.fetchedAt, err.message);
      return false;
    } finally {
      calendarRequest = null;
      const banner = document.getElementById('calendar-offline');
      if (banner) {
        banner.hidden = !calendarState.offline;
        document.getElementById('calendar-offline-text')!.textContent = calendarState.offline || '';
      }
      updateAllTimestamps();
      renderDailyBriefing();
      renderSourceStatus();
      try { runAlertCheck(); } catch {}
      try { renderNextEventCard(); } catch {}
      try { (window as any).quantraTerminal?.renderHomeStrip?.(); } catch {}
    }
  })();
  return calendarRequest;
}

function refreshVisibleCalendar() {
  const pending = Number(calendarState.data?.pendingActuals || 0) > 0;
  // Hunt actuals in the background after a print even if the user is on another view.
  if (pending || (state.view === 'calendar' && document.visibilityState !== 'hidden')) {
    refreshCalendar();
  }
}

function initCalendarPolling(onRefresh: () => void) {
  refreshCalendar = onRefresh;
  document.getElementById('calendar-retry')?.addEventListener('click', () => onRefresh());
  armCalendarPoll(INTERVALS_MS.calendarPoll);
  window.addEventListener('focus', refreshVisibleCalendar);
  document.addEventListener('visibilitychange', refreshVisibleCalendar);
}

export { fetchCalendar, initCalendarPolling };
