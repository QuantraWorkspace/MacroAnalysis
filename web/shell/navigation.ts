import { closeAnalysisModal } from '../features/calendar/analysis-modal';
import { isResearchTerminalOpen } from '../components/research-terminal';
import { isSourcePopupOpen } from '../components/source-popup';
import { $ } from '../core/dom';
import { renderSourceStatus } from '../core/sources';
import { state } from '../core/state';
import { revealTab } from './tabs';

let viewRenderers: Record<string, () => void> = {};
let pendingEnter: number | null = null;

function registerViews(renderers: Record<string, () => void>) {
  viewRenderers = renderers;
}

const VIEW_META = {
  cockpit:     { group: 'Macro',  label: 'Overview',           key: '1' },
  observatory: { group: 'Macro',  label: 'Indicators',         key: '2' },
  calendar:    { group: 'Macro',  label: 'Calendar',           key: '3' },
  fx:          { group: 'Macro',  label: 'FX & central banks', key: '4' },
  fed:         { group: 'Macro',  label: 'Fed',                key: '5' },
  markets:     { group: 'Macro',  label: 'Markets & news',     key: '6' },
  trading:     { group: 'Macro',  label: 'Trading idea',       key: '7' },
  exogenous:   { group: 'Gold',   label: 'XAU/USD value',      key: '8' },
  technical:   { group: 'Gold',   label: 'Technical analysis', key: '9' },
  accuracy:    { group: 'Review', label: 'Accuracy',           key: '0' },
  pro:         { group: 'Review', label: 'Risk & models',      key: '-' },
  workspace:   { group: 'Review', label: 'My workspace',       key: '=' }
};

const GLOBAL_SHORTCUTS = [
  { label: 'Command Bar (Search Views & Actions)', key: '⌘K' },
  { label: 'Refresh Live FRED Data', key: 'R' },
  { label: 'Toggle Dark / Light Theme', key: 'T' },
  { label: 'Open Keyboard Help', key: '?' },
  { label: 'Close Modal', key: 'ESC' },
];

function iconifyView(targetView: string) {
  if (typeof lucide === 'undefined') return;
  const root = document.getElementById(`view-${targetView}`);
  try { lucide.createIcons({ root: root || undefined }); } catch (e) {}
}

function enterView(targetView: string) {
  viewRenderers[targetView]?.();
  renderSourceStatus({ light: true });
  iconifyView(targetView);
}

function switchView(targetView: any) {
  if (!targetView || state.view === targetView) return;

  state.view = targetView;
  document.querySelectorAll('.nav-item').forEach(b => {
    const active = (b as any).dataset.view === targetView;
    b.classList.toggle('active', active);
    if (active) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });
  document.querySelectorAll('.view-section').forEach(sec => sec.classList.toggle('active', sec.id === `view-${targetView}`));
  const meta = (VIEW_META as Record<string, any>)[targetView];
  if (meta) document.title = `${meta.label} · Macro Terminal`;

  // Paint the chrome + section first; defer heavy render/fetch work to the next frame.
  if (pendingEnter != null) cancelAnimationFrame(pendingEnter);
  pendingEnter = requestAnimationFrame(() => {
    pendingEnter = null;
    enterView(targetView);
  });
}

function initNavigation() {
  document.querySelectorAll('.nav-item').forEach(btn => {
    btn.addEventListener('click', () => switchView((btn as any).dataset.view));
  });

  // The data-status button in the tab bar opens the Data sources panel at the bottom of Overview.
  $('sidebar-status').addEventListener('click', () => {
    switchView('cockpit');
    const panel = document.querySelector('.source-health-panel');
    if (panel) {
      revealTab(panel);
      (panel as any).open = true;
      panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });

  // Keyboard Shortcuts (1-7 for views in sidebar order, R for refresh, T for theme, ? for help)
  document.addEventListener('keydown', e => {
    if (isSourcePopupOpen() || isResearchTerminalOpen()) return;
    if ((e.target as any).tagName === 'INPUT' || (e.target as any).tagName === 'SELECT' || (e.target as any).tagName === 'TEXTAREA') return;
    if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).isContentEditable) return;

    const shortcutView = Object.keys(VIEW_META).find(view => (VIEW_META as Record<string, any>)[view].key === e.key);
    if (shortcutView) { e.preventDefault(); switchView(shortcutView); }
    if (e.key === 'r' || e.key === 'R') {
      if (!e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        $('refresh').click();
      }
    }

    if (e.key === 't' || e.key === 'T') {
      if (!e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        $('theme-toggle').click();
      }
    }
    if (e.key === '?') {
      e.preventDefault();
      openShortcutsModal();
    }
    if (e.key === 'Escape') {
      closeShortcutsModal();
      closeAnalysisModal();
    }
  });
}

let lastFocusedBeforeShortcuts: HTMLElement | null = null;

function renderShortcutsModalList() {
  const list = $('shortcuts-modal-list');
  if (!list) return;
  const rows = [
    ...Object.values(VIEW_META).map(m => `<div class="shortcut-row"><span>${m.label}</span><span class="kbd">${m.key}</span></div>`),
    ...GLOBAL_SHORTCUTS.map(s => `<div class="shortcut-row"><span>${s.label}</span><span class="kbd">${s.key}</span></div>`),
  ];
  list.innerHTML = rows.join('');
}

function openShortcutsModal() {
  const m = $('shortcuts-modal');
  if (!m) return;
  renderShortcutsModalList();
  const activeEl = typeof document !== 'undefined' ? (document.activeElement as any) : null;
  lastFocusedBeforeShortcuts = activeEl && typeof activeEl.focus === 'function' ? activeEl : null;
  m.removeAttribute?.('aria-hidden');
  m.classList.add('open');
  const closeBtn = $('close-shortcuts-modal');
  if (closeBtn && typeof closeBtn.focus === 'function') {
    try { closeBtn.focus(); } catch {}
  }
}

function closeShortcutsModal() {
  const m = $('shortcuts-modal');
  if (m) {
    m.classList.remove('open');
    m.setAttribute?.('aria-hidden', 'true');
  }
  if (lastFocusedBeforeShortcuts && typeof lastFocusedBeforeShortcuts.focus === 'function') {
    try { lastFocusedBeforeShortcuts.focus(); } catch {}
  }
  lastFocusedBeforeShortcuts = null;
}

function initShortcuts() {
  renderShortcutsModalList();
  $('shortcuts-btn').addEventListener('click', openShortcutsModal);
  $('close-shortcuts-modal').addEventListener('click', closeShortcutsModal);
  $('shortcuts-modal').addEventListener('click', (e: any) => {
    if (e.target === $('shortcuts-modal')) closeShortcutsModal();
  });
}

export { initNavigation, initShortcuts, registerViews, switchView };
