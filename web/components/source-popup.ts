import { $ } from '../core/dom';
import { showToast } from '../core/notifications';

interface SourcePopupMeta {
  title?: string;
  agency?: string;
}

let activeUrl = '';
let activeWebview: any = null;
let openRequestSeq = 0;
let webviewCapabilityPromise: Promise<boolean> | null = null;
let initialized = false;

function normalizeHttpUrl(raw: unknown): string {
  const value = String(raw || '').trim();
  if (!/^https?:\/\/[^\s]+$/i.test(value)) return '';
  if (typeof URL === 'function') {
    try {
      const parsed = new URL(value);
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return '';
      return parsed.href;
    } catch {
      return '';
    }
  }
  return value;
}

function formatHost(url: string): string {
  if (typeof URL === 'function') {
    try {
      return new URL(url).hostname.replace(/^www\./i, '');
    } catch {}
  }
  const m = url.match(/^https?:\/\/([^/?#]+)/i);
  return m ? m[1].replace(/^www\./i, '') : url;
}

function cleanBrowserUserAgent(): string {
  const ua = typeof navigator !== 'undefined' ? String(navigator.userAgent || '') : '';
  return ua.replace(/\s+(?:Electron|macro-terminal|MacroTerminal)\/[^\s]+/gi, '').trim();
}

async function supportsElectronWebview(): Promise<boolean> {
  if (!window.electronAPI?.isElectron) return false;
  if (!webviewCapabilityPromise) {
    webviewCapabilityPromise = (async () => {
      try {
        const caps = await window.electronAPI.getSetting?.('__quantra_runtime_capabilities__');
        return Boolean(caps?.sourcePopupWebview);
      } catch {
        return false;
      }
    })();
  }
  return webviewCapabilityPromise;
}

function getDialog(): HTMLDialogElement | null {
  return $('source-viewer-dialog') as HTMLDialogElement | null;
}

function isSourcePopupOpen(): boolean {
  const dialog = getDialog();
  return Boolean(dialog && (dialog.open || dialog.hasAttribute?.('open')));
}

function setLoading(loading: boolean, showOverlay = false) {
  const bar = $('source-popup-progress');
  bar?.classList?.toggle('is-loading', loading);
  const overlay = $('source-popup-loading');
  const overlayText = $('source-popup-loading-text');
  if (overlayText && loading && activeUrl) {
    overlayText.textContent = `Loading ${formatHost(activeUrl)}…`;
  }
  if (overlay) overlay.hidden = !(loading && showOverlay);
}

function updateNavButtons() {
  const backBtn = $('source-popup-back') as HTMLButtonElement | null;
  const forwardBtn = $('source-popup-forward') as HTMLButtonElement | null;
  const wv = activeWebview;
  if (backBtn) {
    let canBack = false;
    try { canBack = Boolean(wv && typeof wv.canGoBack === 'function' && wv.canGoBack()); } catch {}
    backBtn.disabled = !canBack;
  }
  if (forwardBtn) {
    let canForward = false;
    try { canForward = Boolean(wv && typeof wv.canGoForward === 'function' && wv.canGoForward()); } catch {}
    forwardBtn.disabled = !canForward;
  }
}

function showFallback(message: string, allowRetry = true) {
  const fallback = $('source-popup-fallback');
  const msgEl = $('source-popup-fallback-msg');
  const retryBtn = $('source-popup-retry') as HTMLButtonElement | null;
  if (msgEl) msgEl.textContent = message;
  if (retryBtn) retryBtn.hidden = !allowRetry;
  if (fallback) fallback.hidden = false;
}

function hideFallback() {
  const fallback = $('source-popup-fallback');
  if (fallback) fallback.hidden = true;
}

function updateHeader(url: string, meta?: SourcePopupMeta) {
  activeUrl = url;
  const titleEl = $('source-popup-title');
  const urlEl = $('source-popup-url');
  const agencyEl = $('source-popup-agency');
  const host = formatHost(url);
  if (titleEl && meta?.title !== undefined) {
    titleEl.textContent = meta.title.trim() || host || 'Source preview';
  }
  if (urlEl) {
    urlEl.textContent = url;
    urlEl.setAttribute?.('title', url);
  }
  if (agencyEl && meta?.agency !== undefined) {
    const cleanAgency = meta.agency.trim();
    agencyEl.textContent = cleanAgency;
    agencyEl.hidden = !cleanAgency;
  }
}

function openExternalUrl(url: string) {
  const safe = normalizeHttpUrl(url);
  if (!safe) return;
  if (window.electronAPI?.openExternal) {
    void window.electronAPI.openExternal(safe);
    return;
  }
  if (typeof window.open === 'function') {
    window.open(safe, '_blank', 'noopener,noreferrer');
  }
}

function clearStage() {
  const stage = $('source-popup-stage');
  activeWebview = null;
  if (stage) stage.innerHTML = '';
  setLoading(false);
  hideFallback();
  updateNavButtons();
}

function mountElectronWebview(url: string, seq: number) {
  const stage = $('source-popup-stage');
  if (!stage) return;
  const nav = $('source-popup-nav');
  if (nav) nav.hidden = false;
  const browserNote = $('source-popup-browser-note');
  if (browserNote) browserNote.hidden = true;

  clearStage();
  const wv: any = document.createElement('webview');
  wv.className = 'source-popup-webview';
  wv.setAttribute('partition', 'source-viewer');
  const cleanUa = cleanBrowserUserAgent();
  if (cleanUa) wv.setAttribute('useragent', cleanUa);
  wv.setAttribute('src', url);

  wv.addEventListener?.('did-start-loading', () => {
    if (seq !== openRequestSeq) return;
    hideFallback();
    setLoading(true, false);
    updateNavButtons();
  });

  wv.addEventListener?.('dom-ready', () => {
    if (seq !== openRequestSeq) return;
    const overlay = $('source-popup-loading');
    if (overlay) overlay.hidden = true;
    updateNavButtons();
  });

  wv.addEventListener?.('did-stop-loading', () => {
    if (seq !== openRequestSeq) return;
    setLoading(false, false);
    updateNavButtons();
  });

  const syncLocation = (ev: any) => {
    if (seq !== openRequestSeq) return;
    const nextUrl = normalizeHttpUrl(ev?.url || wv.getURL?.());
    if (nextUrl) updateHeader(nextUrl);
    updateNavButtons();
  };
  wv.addEventListener?.('did-navigate', syncLocation);
  wv.addEventListener?.('did-navigate-in-page', syncLocation);

  wv.addEventListener?.('page-title-updated', (ev: any) => {
    if (seq !== openRequestSeq) return;
    const nextTitle = String(ev?.title || '').trim();
    const titleEl = $('source-popup-title');
    if (nextTitle && titleEl) titleEl.textContent = nextTitle;
  });

  wv.addEventListener?.('did-fail-load', (ev: any) => {
    if (seq !== openRequestSeq) return;
    if (ev?.errorCode === -3 || ev?.isMainFrame === false) return;
    setLoading(false, false);
    const desc = String(ev?.errorDescription || 'The page could not be loaded inside the popup.');
    showFallback(`Unable to load ${formatHost(activeUrl)} (${desc}).`, true);
  });

  activeWebview = wv;
  stage.appendChild(wv);
  setLoading(true, true);
}

function mountBrowserIframe(url: string, seq: number, noteText?: string) {
  const stage = $('source-popup-stage');
  if (!stage) return;
  const nav = $('source-popup-nav');
  if (nav) nav.hidden = true;
  const browserNote = $('source-popup-browser-note');
  const browserNoteText = $('source-popup-browser-note-text');
  if (browserNoteText) {
    browserNoteText.textContent = noteText || 'If a publisher blocks embedded frames, click Browser above to open it in a new tab.';
  }
  if (browserNote) browserNote.hidden = false;

  clearStage();
  const iframe = document.createElement('iframe');
  iframe.className = 'source-popup-iframe';
  iframe.setAttribute('referrerpolicy', 'no-referrer');
  iframe.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-forms allow-popups');
  iframe.setAttribute('title', 'Source webpage preview');
  iframe.setAttribute('src', url);
  iframe.addEventListener?.('load', () => {
    if (seq !== openRequestSeq) return;
    setLoading(false, false);
  });
  iframe.addEventListener?.('error', () => {
    if (seq !== openRequestSeq) return;
    setLoading(false, false);
    showFallback(`Unable to embed ${formatHost(url)} in this preview. Open it in your browser instead.`, false);
  });
  stage.appendChild(iframe);
  setLoading(true, true);
}

async function openSourcePopup(rawUrl: string, meta?: SourcePopupMeta) {
  const url = normalizeHttpUrl(rawUrl);
  if (!url) return;
  const dialog = getDialog();
  if (!dialog) {
    openExternalUrl(url);
    return;
  }

  const seq = ++openRequestSeq;
  const initialTitle = (meta?.title || '').trim() || formatHost(url) || 'Source preview';
  const initialAgency = (meta?.agency || '').trim();
  updateHeader(url, { title: initialTitle, agency: initialAgency });

  if (!isSourcePopupOpen()) {
    if (typeof dialog.showModal === 'function') {
      dialog.showModal();
    } else {
      dialog.setAttribute?.('open', '');
      (dialog as any).open = true;
    }
  }

  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: dialog }); } catch {}
  }

  if (window.electronAPI?.isElectron) {
    const canWebview = await supportsElectronWebview();
    if (seq !== openRequestSeq || !isSourcePopupOpen()) return;
    if (canWebview) {
      mountElectronWebview(url, seq);
    } else {
      mountBrowserIframe(url, seq, 'Using basic frame preview until you restart Macro Terminal (Cmd+Q, then reopen) for full live webview previews.');
    }
  } else {
    mountBrowserIframe(url, seq);
  }
}

function closeSourcePopup() {
  const dialog = getDialog();
  if (!dialog || !isSourcePopupOpen()) return;
  if (typeof dialog.close === 'function') {
    dialog.close();
  } else {
    dialog.removeAttribute?.('open');
    (dialog as any).open = false;
    openRequestSeq++;
    clearStage();
  }
}

function extractLinkMeta(link: HTMLAnchorElement): SourcePopupMeta {
  const agency = link.dataset?.sourceAgency
    || link.querySelector?.('.citation-agency-badge')?.textContent?.trim()
    || '';
  const title = link.dataset?.sourceTitle
    || link.querySelector?.('.analysis-citation-title')?.textContent?.trim()
    || link.getAttribute?.('aria-label')
    || link.getAttribute?.('title')
    || link.textContent?.trim()
    || '';
  return { title, agency };
}

function installLightDismissFallback(dialog: HTMLDialogElement) {
  if (typeof HTMLDialogElement === 'undefined' || 'closedBy' in HTMLDialogElement.prototype) return;
  const isOutside = (e: PointerEvent) => {
    const rect = dialog.getBoundingClientRect();
    return e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom;
  };
  let pressedOutside = false;
  dialog.addEventListener('pointerdown', (e: PointerEvent) => {
    pressedOutside = isOutside(e);
  });
  dialog.addEventListener('pointerup', (e: PointerEvent) => {
    if (pressedOutside && isOutside(e)) dialog.close();
    pressedOutside = false;
  });
}

function initSourcePopup() {
  if (initialized) return;
  initialized = true;

  const dialog = getDialog();
  if (dialog) {
    installLightDismissFallback(dialog);
    dialog.addEventListener('close', () => {
      try { dialog.returnValue = ''; } catch {}
      openRequestSeq++;
      clearStage();
    });
  }

  $('source-popup-close')?.addEventListener('click', () => closeSourcePopup());
  $('source-popup-back')?.addEventListener('click', () => {
    try { if (activeWebview?.canGoBack?.()) activeWebview.goBack(); } catch {}
  });
  $('source-popup-forward')?.addEventListener('click', () => {
    try { if (activeWebview?.canGoForward?.()) activeWebview.goForward(); } catch {}
  });
  $('source-popup-reload')?.addEventListener('click', () => {
    if (activeWebview?.reload) {
      hideFallback();
      setLoading(true);
      try { activeWebview.reload(); } catch {}
    } else if (activeUrl) {
      void openSourcePopup(activeUrl);
    }
  });
  $('source-popup-retry')?.addEventListener('click', () => {
    if (activeUrl) void openSourcePopup(activeUrl);
  });
  $('source-popup-external')?.addEventListener('click', () => openExternalUrl(activeUrl));
  $('source-popup-fallback-external')?.addEventListener('click', () => openExternalUrl(activeUrl));
  $('source-popup-copy')?.addEventListener('click', async () => {
    if (!activeUrl) return;
    try {
      await navigator.clipboard?.writeText(activeUrl);
      showToast('Source URL copied to clipboard', 'success', 'Source Preview');
    } catch {
      showToast(activeUrl, 'info', 'Source URL');
    }
  });

  // Intercept any external HTTP(S) link click across the app and show it in the in-app popup instead of redirecting.
  document.addEventListener('click', (event: MouseEvent) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const target = event.target as Element | null;
    const link = target?.closest?.('a[href]') as HTMLAnchorElement | null;
    if (!link) return;
    if (link.hasAttribute?.('download') || link.dataset?.externalDirect === 'true') return;
    const href = normalizeHttpUrl(link.getAttribute?.('href'));
    if (!href) return;
    event.preventDefault();
    void openSourcePopup(href, extractLinkMeta(link));
  });

  // Also route any Electron main-process window-open / navigation fallback into the same popup.
  window.electronAPI?.onOpenSource?.((payload: { url?: string; title?: string }) => {
    if (payload?.url) void openSourcePopup(payload.url, { title: payload.title });
  });
}

export { closeSourcePopup, initSourcePopup, isSourcePopupOpen, openSourcePopup };
