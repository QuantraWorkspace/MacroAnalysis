// Run a whitelisted data script (scripts/feeds.json) in Electron or browser mode, with last-good fallback.
import { FEED_TIMEOUT_MS } from '../core/config';
import { loadLastGood, offlineText, saveLastGood, withTimeout } from './offline';
import { apiPost, apiStatus } from './api';

async function browserFeed(name: any, args: any, input: any) {
  const status = await apiStatus();
  const res = await apiPost('/api/feed', status.csrf, { name, args, input });
  return res.json();
}

export async function runFeed(name: any, args: string[] = [], input: unknown = undefined, { cacheKey = null as string | null } = {}) {
  try {
    const call = window.electronAPI?.runFeed ? window.electronAPI.runFeed(name, args, input) : browserFeed(name, args, input);
    const result: any = await withTimeout(call, FEED_TIMEOUT_MS, `${name} timed out.`);
    if (!result || result.error) throw new Error(result?.error || `${name} unavailable.`);
    if (cacheKey) saveLastGood(cacheKey, result);
    return { data: result, note: result.offline ? offlineText(result.cachedAt, result.offlineReason) : '' };
  } catch (err: any) {
    const cached = cacheKey ? loadLastGood(cacheKey) : null;
    return { data: cached?.data || null, note: cached ? offlineText(cached.savedAt, err.message) : err.message, error: !cached };
  }
}
