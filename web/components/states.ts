// Shared empty / error states. A Retry button re-clicks the panel's own Refresh control (data-retry="<selector>").
import { escape } from '../core/format';

export function errorState(message: string, retrySelector?: string): string {
  return `<div class="state-error" role="status"><span class="state-error-icon" aria-hidden="true">!</span><p>${escape(message)}</p>${retrySelector ? `<button type="button" class="btn-secondary btn-sm" data-retry="${escape(retrySelector)}">Retry</button>` : ''}</div>`;
}

export function initRetryButtons(): void {
  document.addEventListener('click', e => {
    const btn = (e.target as HTMLElement).closest?.('[data-retry]') as HTMLElement | null;
    if (!btn) return;
    btn.setAttribute('disabled', '');
    (document.querySelector(btn.dataset.retry || '') as HTMLElement | null)?.click();
  });
}
