import Toastify from 'toastify-js';
import { $ } from './dom';
import { escape, sanitizeEngineText } from './format';

function getToastSvg(iconType: string): string {
  switch (iconType) {
    case 'success':
    case 'check-circle':
    case 'check':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--bullish)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>`;
    case 'error':
    case 'alert-circle':
    case 'alert':
    case 'alert-triangle':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--bearish)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>`;
    case 'warning':
    case 'warn':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--neutral)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>`;
    case 'sparkles':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-purple)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"></path></svg>`;
    case 'refresh-cw':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>`;
    case 'download':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>`;
    case 'sun':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--neutral)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"></circle><line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line><line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line></svg>`;
    case 'moon':
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path></svg>`;
    default:
      return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>`;
  }
}

type ProgressToast = {
  update: (message: string, pct?: number) => void;
  close: () => void;
};

let activeProgress: { el: HTMLElement; toast?: { hideToast?: () => void } } | null = null;

function showToast(message: string, typeOrIcon: string = 'info', title?: string) {
  message = sanitizeEngineText(message);
  if (title) title = sanitizeEngineText(title);
  let category: 'success' | 'error' | 'warning' | 'info' = 'info';
  const low = (typeOrIcon || '').toLowerCase();
  const msgLow = (message || '').toLowerCase();

  if (low === 'success' || low === 'check-circle' || low === 'check') {
    category = 'success';
  } else if (low === 'error' || low === 'alert-circle' || low === 'alert' || low === 'alert-triangle') {
    category = 'error';
  } else if (low === 'warning' || low === 'warn') {
    category = 'warning';
  } else if (msgLow.includes('error') || msgLow.includes('fail') || msgLow.includes('reject') || msgLow.includes('denied')) {
    category = 'error';
  } else if (msgLow.includes('success') || msgLow.includes('updated') || msgLow.includes('exported') || msgLow.includes('completed')) {
    category = 'success';
  }

  const header = title || (
    category === 'error' ? 'System Error' :
    category === 'success' ? 'Success' :
    category === 'warning' ? 'Notice' : 'Terminal Update'
  );

  const iconSvg = getToastSvg(typeOrIcon || category);
  const duration = category === 'error' ? 5500 : 3500;

  const toastifyFn = (window as any).Toastify ?? (typeof screen !== 'undefined' ? Toastify : undefined);
  if (typeof toastifyFn === 'function') {
    const toastHtml = `
      <div class="quantra-toast-inner">
        <div class="quantra-toast-icon">${iconSvg}</div>
        <div class="quantra-toast-body">
          <div class="quantra-toast-title">${escape(header)}</div>
          <div class="quantra-toast-msg">${escape(message)}</div>
        </div>
      </div>
    `;

    toastifyFn({
      text: toastHtml,
      duration: duration,
      gravity: 'top',
      position: 'right',
      stopOnFocus: true,
      close: true,
      escapeMarkup: false,
      className: `quantra-toast quantra-toast-${category}`,
      offset: { x: 20, y: 56 }
    }).showToast();
    return;
  }

  // Fallback if Toastify is not loaded yet
  const container = $('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = `toast quantra-toast quantra-toast-${category}`;
  toast.innerHTML = `
    <div class="quantra-toast-inner">
      <div class="quantra-toast-icon">${iconSvg}</div>
      <div class="quantra-toast-body">
        <div class="quantra-toast-title">${escape(header)}</div>
        <div class="quantra-toast-msg">${escape(message)}</div>
      </div>
    </div>
  `;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(-10px) scale(0.95)';
    toast.style.transition = 'all 0.25s ease';
    setTimeout(() => toast.remove(), 250);
  }, duration);
}

/** One sticky toast that updates in place — use for long jobs instead of spamming showToast. */
function showProgressToast(title: string, message: string, iconType: string = 'refresh-cw'): ProgressToast {
  title = sanitizeEngineText(title);
  message = sanitizeEngineText(message);
  if (activeProgress?.toast?.hideToast) {
    try { activeProgress.toast.hideToast(); } catch {}
  } else if (activeProgress?.el) {
    activeProgress.el.remove();
  }
  activeProgress = null;

  const iconSvg = getToastSvg(iconType);
  const toastHtml = `
    <div class="quantra-toast-inner">
      <div class="quantra-toast-icon">${iconSvg}</div>
      <div class="quantra-toast-body">
        <div class="quantra-toast-title">${escape(title)}</div>
        <div class="quantra-toast-msg" data-progress-msg>${escape(message)}</div>
        <div class="quantra-toast-progress" aria-hidden="true"><span data-progress-bar style="width:0%"></span></div>
      </div>
    </div>
  `;

  const toastifyFn = (window as any).Toastify ?? (typeof screen !== 'undefined' ? Toastify : undefined);
  let toastApi: { hideToast?: () => void } | undefined;
  let el: HTMLElement | null = null;

  if (typeof toastifyFn === 'function') {
    toastApi = toastifyFn({
      text: toastHtml,
      duration: -1,
      gravity: 'top',
      position: 'right',
      stopOnFocus: true,
      close: false,
      escapeMarkup: false,
      className: 'quantra-toast quantra-toast-info quantra-toast-progressing',
      offset: { x: 20, y: 56 }
    });
    (toastApi as { showToast?: () => void }).showToast?.();
    const nodes = document.querySelectorAll('.toastify.quantra-toast-progressing');
    el = (nodes[nodes.length - 1] as HTMLElement) || null;
  } else {
    const container = $('toast-container');
    if (container) {
      el = document.createElement('div');
      el.className = 'toast quantra-toast quantra-toast-info quantra-toast-progressing';
      el.innerHTML = toastHtml;
      container.appendChild(el);
    }
  }

  if (el) activeProgress = { el, toast: toastApi };

  return {
    update(nextMessage: string, pct?: number) {
      const host = activeProgress?.el;
      if (!host) return;
      const msg = host.querySelector('[data-progress-msg]');
      if (msg) msg.textContent = sanitizeEngineText(nextMessage);
      if (typeof pct === 'number') {
        const bar = host.querySelector('[data-progress-bar]') as HTMLElement | null;
        if (bar) bar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
      }
    },
    close() {
      if (activeProgress?.toast?.hideToast) {
        try { activeProgress.toast.hideToast(); } catch {}
      } else if (activeProgress?.el) {
        activeProgress.el.remove();
      }
      activeProgress = null;
    }
  };
}

const logToMain = (level: any, scope: any, message: any) => { try { window.electronAPI?.log?.(level, scope, message); } catch {} };

function initErrorHandlers() {
  window.addEventListener('error', (event) => {
    logToMain('error', 'window.error', `${event.message || 'error'} at ${event.filename || '?'}:${event.lineno || 0}\n${event.error?.stack || ''}`);
    showToast(event.message || 'An unexpected runtime error occurred', 'error', 'System Runtime Error');
  });
  
  window.addEventListener('unhandledrejection', (event) => {
    const reason = event.reason?.message || (typeof event.reason === 'string' ? event.reason : 'Async operation rejected');
    logToMain('error', 'unhandledrejection', `${reason}\n${event.reason?.stack || ''}`);
    showToast(reason, 'error', 'Promise Rejection');
  });
}

export { initErrorHandlers, showToast, showProgressToast };
export type { ProgressToast };
