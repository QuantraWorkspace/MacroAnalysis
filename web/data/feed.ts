// Run a whitelisted data script (scripts/feeds.json) in Electron or browser mode, with last-good fallback.
// Plain reads (a cacheKey and no args) are cheap to repeat: a result younger than FEED_FRESH_MS is reused without
// starting the script, an older saved copy is handed to onCached at once while the script runs, and identical
// reads in flight share one process. Any arg (--refresh, --ai, --write, a command) is an action and always runs.
import { FEED_FRESH_MS, FEED_TIMEOUT_MS } from '../core/config';
import { loadLastGood, offlineText, saveLastGood, updatingText, withTimeout } from './offline';
import { apiPost, apiStatus } from './api';

type FeedResult = { data: any; note: string; error?: boolean };
type FeedOptions = { cacheKey?: string | null; force?: boolean; onCached?: (cached: FeedResult) => void };

const inFlight = new Map<string, Promise<FeedResult>>();

async function browserFeed(name: any, args: any, input: any) {
  const status = await apiStatus();
  const res = await apiPost('/api/feed', status.csrf, { name, args, input });
  return res.json();
}

async function execute(name: any, args: string[], input: unknown, cacheKey: string | null): Promise<FeedResult> {
  try {
    const call = window.electronAPI?.runFeed ? window.electronAPI.runFeed(name, args, input) : browserFeed(name, args, input);
    const result: any = await withTimeout(call, FEED_TIMEOUT_MS, `${name} timed out.`);
    if (!result || result.error) throw new Error(result?.error || `${name} unavailable.`);
    if (cacheKey) saveLastGood(cacheKey, result);
    return { data: result, note: resultNote(result) };
  } catch (err: any) {
    const cached = cacheKey ? loadLastGood(cacheKey) : null;
    return { data: cached?.data || null, note: cached ? offlineText(cached.savedAt, err.message) : err.message, error: !cached };
  }
}

function resultNote(result: any) {
  return result?.offline ? offlineText(result.cachedAt, result.offlineReason) : '';
}

export async function runFeed(name: any, args: string[] = [], input: unknown = undefined, { cacheKey = null, force = false, onCached }: FeedOptions = {}): Promise<FeedResult> {
  if (!cacheKey) return execute(name, args, input, null);
  const plainRead = !force && args.length === 0;
  const cached = plainRead ? loadLastGood(cacheKey) : null;
  const age = cached ? Date.now() - Date.parse(cached.savedAt) : Infinity;
  if (cached && age >= 0 && age < FEED_FRESH_MS) return { data: cached.data, note: resultNote(cached.data) };
  if (cached && onCached) {
    try { onCached({ data: cached.data, note: updatingText(cached.savedAt) }); } catch {}
  }
  const key = JSON.stringify([name, args, input ?? null, cacheKey]);
  let pending = inFlight.get(key);
  if (!pending) {
    pending = execute(name, args, input, cacheKey).finally(() => inFlight.delete(key));
    inFlight.set(key, pending);
  }
  return pending;
}
