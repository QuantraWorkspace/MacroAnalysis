// @ts-nocheck
import { calendarState } from './state';
import { renderSourceStatus } from '../core/sources';
import { state } from '../core/state';
import { renderDailyBriefing } from '../overview/briefing';
import { updateAllTimestamps } from '../shell/timestamps';

let calendarRequest = null;
let refreshCalendar: () => void;

async function fetchCalendar() {
  if (calendarRequest) return calendarRequest;
  calendarRequest = (async () => {
    try {
      let result;
      if (window.electronAPI) result = await window.electronAPI.getCalendar();
      else {
        const response = await fetch('/api/calendar');
        result = await response.json();
        if (!response.ok) throw new Error(result?.error || 'Calendar refresh failed.');
      }
      if (result?.error || !Array.isArray(result?.events)) throw new Error(result?.error || 'The calendar returned an invalid response.');
      calendarState.data = result;
      calendarState.refreshError = '';
      return true;
    } catch (err) {
      calendarState.refreshError = `Refresh failed: ${err.message}. Showing the last received data.`;
      if (!calendarState.data || calendarState.data.error) calendarState.data = { error: err.message };
      return false;
    } finally {
      calendarRequest = null;
      updateAllTimestamps();
      renderDailyBriefing();
      renderSourceStatus();
    }
  })();
  return calendarRequest;
}

function refreshVisibleCalendar() {
  if (state.view === 'calendar' && document.visibilityState !== 'hidden') refreshCalendar();
}

function initCalendarPolling(onRefresh: () => void) {
  refreshCalendar = onRefresh;
  setInterval(refreshVisibleCalendar, 60000);
  window.addEventListener('focus', refreshVisibleCalendar);
  document.addEventListener('visibilitychange', refreshVisibleCalendar);
}

export { fetchCalendar, initCalendarPolling };
