// @ts-nocheck
// Daily in-app schedule (no DOM): due once per local day at/after the configured HH:MM.
import { SCHEDULE } from '../core/config';

export function dueForBrief(now = new Date(), last = null, at = SCHEDULE.morningBrief) {
  const [h, m] = at.split(':').map(Number);
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return { due: last !== today && now.getHours() * 60 + now.getMinutes() >= h * 60 + m, today };
}

// One scheduler tick. Marks the day as run before building, so a slow or failing build never runs twice a day.
export async function briefTick({ now = new Date(), storage, run, key = SCHEDULE.lastRunKey, at = SCHEDULE.morningBrief }) {
  const { due, today } = dueForBrief(now, storage.getItem(key), at);
  if (!due) return null;
  storage.setItem(key, today);
  return await run();
}
