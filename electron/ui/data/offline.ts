// Last-good response cache (browser storage) and request timeouts for live feeds.
// The backend keeps its own on-disk cache; this covers the case where the backend itself is unreachable.
const PREFIX = 'macroTerminal.lastGood.';

export function saveLastGood(key: string, data: unknown) {
  try { localStorage.setItem(PREFIX + key, JSON.stringify({ savedAt: new Date().toISOString(), data })); } catch {}
}

export function loadLastGood(key: string): { savedAt: string; data: any } | null {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    const parsed = raw ? JSON.parse(raw) : null;
    return parsed && parsed.savedAt ? parsed : null;
  } catch { return null; }
}

export function withTimeout<T>(promise: Promise<T>, ms: number, message = 'Request timed out.'): Promise<T> {
  let timer: any;
  return Promise.race([
    promise.finally(() => clearTimeout(timer)),
    new Promise<T>((_, reject) => { timer = setTimeout(() => reject(new Error(message)), ms); }),
  ]);
}

export function offlineText(savedAt: string | undefined, reason?: string) {
  const when = savedAt ? new Date(savedAt).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }) : 'unknown time';
  return `Offline · last updated ${when}${reason ? ` · ${reason}` : ''}`;
}

export function updatingText(savedAt: string | undefined) {
  const when = savedAt ? new Date(savedAt).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }) : 'unknown time';
  return `Updating… · showing data from ${when}`;
}
