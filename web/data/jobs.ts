import { apiFetch } from './api';
import { service } from '../core/state';

/** Poll /api/status until a background Cloud Run job finishes. */
export async function waitForJob(
  label: string,
  opts: {
    maxMs?: number;
    onProgress?: (info: { secs: number; pct?: number; text: string; detail?: string }) => void;
  } = {},
) {
  const maxMs = opts.maxMs ?? 360000;
  const started = Date.now();
  while (Date.now() - started < maxMs) {
    await new Promise(r => setTimeout(r, 1500));
    const status = await apiFetch('/api/status').then(r => r.json());
    if (status.csrf) service.csrf = status.csrf;
    if (!status.busy) {
      if (status.jobError) throw new Error(status.jobError);
      return status;
    }
    const secs = Math.round((Date.now() - started) / 1000);
    const p = status.jobProgress;
    let text = `${label} in progress… ${secs}s`;
    let pct: number | undefined;
    let detail = '';
    if (p && typeof p.total === 'number' && p.total > 0) {
      pct = typeof p.pct === 'number' ? p.pct : Math.round((100 * (p.done || 0)) / p.total);
      detail = String(p.detail || '');
      text = `${p.done}/${p.total}` + (detail ? ` · ${detail}` : '') + ` · ${secs}s`;
    }
    opts.onProgress?.({ secs, pct, text, detail });
  }
  throw new Error(`${label} timed out. Wait a minute and try again.`);
}
