// The renderer's one client for the local web API. Every helper is a thin wrapper over fetch:
// callers keep their own timeouts, status checks and error messages.
const JSON_HEADERS = { 'Content-Type': 'application/json' };

export function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(path, init);
}

export async function apiJson(path: string, init?: RequestInit): Promise<any> {
  const response = await fetch(path, init);
  const text = await response.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(
      response.status === 524 || response.status === 504
        ? 'Upstream timed out while building this feed. Retry in a minute.'
        : `Request failed (${response.status || 'network'}).`,
    );
  }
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
