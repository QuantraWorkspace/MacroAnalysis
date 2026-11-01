// @ts-nocheck
// Run a whitelisted data script (scripts/feeds.json) in Electron or browser mode, with last-good fallback.
import { FEED_TIMEOUT_MS } from '../core/config';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from './offline';

async function browserFeed(name, args, input) {
  const status = await (await fetch('/api/status')).json();
  const res = await fetch('/api/feed', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Macro-Token': status.csrf }, body: JSON.stringify({ name, args, input }) });
  return res.json();
}

export async function runFeed(name, args = [], input = undefined, { cacheKey = null } = {}) {
  try {
    const call = window.electronAPI?.runFeed ? window.electronAPI.runFeed(name, args, input) : browserFeed(name, args, input);
    const result = await withTimeout(call, FEED_TIMEOUT_MS, `${name} timed out.`);
    if (!result || result.error) throw new Error(result?.error || `${name} unavailable.`);
    if (cacheKey) saveLastGood(cacheKey, result);
    return { data: result, note: result.offline ? offlineText(result.cachedAt, result.offlineReason) : '' };
  } catch (err) {
    const cached = cacheKey ? loadLastGood(cacheKey) : null;
    return { data: cached?.data || null, note: cached ? offlineText(cached.savedAt, err.message) : err.message, error: !cached };
  }
}
