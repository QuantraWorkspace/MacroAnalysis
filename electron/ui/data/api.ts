// The renderer's one client for the local web API (browser mode on 127.0.0.1). Electron mode goes through
// window.electronAPI instead. Every helper is a thin wrapper over fetch with the same requests as before:
// callers keep their own timeouts, status checks and error messages.
const JSON_HEADERS = { 'Content-Type': 'application/json' };

export function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(path, init);
}

export async function apiJson(path: string, init?: RequestInit): Promise<any> {
  return (await fetch(path, init)).json();
}

// Service status, including the CSRF token every POST needs.
export function apiStatus(): Promise<any> {
  return apiJson('/api/status');
}

// POST with the CSRF header; the body is JSON-encoded when given (and omitted when not).
export function apiPost(path: string, csrf: string, body?: unknown): Promise<Response> {
  return fetch(path, { method: 'POST', headers: { ...JSON_HEADERS, 'X-Macro-Token': csrf }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
}

export async function apiPostJson(path: string, csrf: string, body?: unknown): Promise<any> {
  return (await apiPost(path, csrf, body)).json();
}
