import { closeAnalysisModal } from '../features/calendar/analysis-modal';
import { $ } from '../core/dom';
import { renderSourceStatus } from '../core/sources';
import { state } from '../core/state';
import { revealTab } from './tabs';

let viewRenderers: Record<string, () => void> = {};

function registerViews(renderers: Record<string, () => void>) {
  viewRenderers = renderers;
}

const VIEW_META = {
  cockpit:     { group: 'Macro',  label: 'Overview',           key: '1' },
  observatory: { group: 'Macro',  label: 'Indicators',         key: '2' },
  calendar:    { group: 'Macro',  label: 'Calendar',           key: '3' },
  fx:          { group: 'Macro',  label: 'FX & central banks', key: '8' },
  fed:         { group: 'Macro',  label: 'Fed',                key: '=' },
  markets:     { group: 'Macro',  label: 'Markets & news',     key: '9' },
  trading:     { group: 'Macro',  label: 'Trading desk',       key: '0' },
  exogenous:   { group: 'Gold',   label: 'XAU/USD value',      key: '4' },
  technical:   { group: 'Gold',   label: 'Technical analysis', key: '5' },
  accuracy:    { group: 'Review', label: 'Accuracy',           key: '6' },
  pro:         { group: 'Review', label: 'Risk & models',      key: '-' },
  workspace:   { group: 'Review', label: 'My workspace',       key: '7' }
};

function switchView(targetView: any) {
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

  viewRenderers[targetView]?.();
  renderSourceStatus();

  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons(); } catch(e) {}
  }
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

function openShortcutsModal() {
  const m = $('shortcuts-modal');
  if (m) m.classList.add('open');
}

function closeShortcutsModal() {
  const m = $('shortcuts-modal');
  if (m) m.classList.remove('open');
}

function initShortcuts() {
  $('shortcuts-btn').addEventListener('click', openShortcutsModal);
  $('close-shortcuts-modal').addEventListener('click', closeShortcutsModal);
  $('shortcuts-modal').addEventListener('click', (e: any) => {
    if (e.target === $('shortcuts-modal')) closeShortcutsModal();
  });
}

export { initNavigation, initShortcuts, registerViews, switchView };
