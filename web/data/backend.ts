// Backend status indicator: desktop = main-process heartbeat (python + supervised children); browser = /api/heartbeat.
import { $ } from '../core/dom';
import { formatTimestamp } from '../core/format';
import { BACKEND } from '../core/config';
import { apiFetch } from './api';

const TEXT = { ok: 'Backend OK', degraded: 'Backend degraded', down: 'Backend down', starting: 'Backend starting…' };

function backendLine(st: any) {
  const state = st?.state || 'starting';
  const restarts = st?.restarts ? ` · ${st.restarts} restart${st.restarts === 1 ? '' : 's'}` : '';
  const title = [st?.lastOkAt ? `Last heartbeat ${formatTimestamp(st.lastOkAt)}` : 'No heartbeat yet', st?.lastError ? `Last error: ${st.lastError}` : '', st?.python ? `Python ${st.python}` : '']
    .filter(Boolean).join('\n');
  return { state, text: `${(TEXT as Record<string, any>)[state] || state}${restarts}`, title };
}

function paint(st: any) {
  const el = $('side-backend');
  if (!el) return;
  const v = backendLine(st);
  el.dataset.state = v.state; el.textContent = v.text; el.title = v.title;
}

export function initBackendStatus() {
  const api = window.electronAPI;
  if (api?.backendStatus) {
    api.backendStatus().then(paint).catch(() => paint({ state: 'down', lastError: 'Main process did not answer' }));
    api.onBackendStatus?.(paint);
    return;
  }
  let failures = 0;
  const poll = async () => {
    try {
      const r = await apiFetch('/api/heartbeat', { cache: 'no-store' });
      const d = await r.json();
      failures = d.ok ? 0 : failures + 1;
      paint({ state: d.ok ? 'ok' : failures >= BACKEND.failuresBeforeDown ? 'down' : 'degraded', lastOkAt: d.ok ? new Date().toISOString() : null, lastError: d.error || null, python: d.python });
    } catch (e) {
      failures += 1;
      paint({ state: failures >= BACKEND.failuresBeforeDown ? 'down' : 'degraded', lastError: 'Local server not reachable' });
    }
  };
  void poll();
  setInterval(poll, BACKEND.pollMs);
}
