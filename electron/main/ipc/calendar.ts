// USD economic calendar, recorded actuals, event research and analysis export (scripts/economic_calendar.py).
import type { IpcContext } from './context';

export function register(ctx: IpcContext) {
  const { handle, calendarCommand, exportEventAnalysis } = ctx;
  handle('macro:get-accuracy', () => calendarCommand('accuracy'));
  handle('macro:record-actual', (_event, eventId, actual, sourceUrl) => {
    if (typeof actual !== 'string' || actual.length > 100 || typeof sourceUrl !== 'string' || sourceUrl.length > 2000) return { error: 'Invalid actual or source URL.' };
    return calendarCommand('record-actual', eventId, { actual, sourceUrl });
  });
  handle('macro:get-calendar', () => calendarCommand('calendar'));
  handle('macro:get-event-research', (_event, eventId) => calendarCommand('saved', eventId));
  handle('macro:research-event', (_event, eventId, opts) => calendarCommand('research', eventId, opts));
  handle('macro:export-event-analysis', (_event, payload) => exportEventAnalysis(payload));
}
