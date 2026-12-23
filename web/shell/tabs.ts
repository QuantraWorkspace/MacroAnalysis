// Page-level tabs for long views. A view opts in with
//   <section class="view-section" data-tabs="id:Label,id2:Label 2"> ... <div data-tablist></div>
// and marks each block with data-tab="id". Blocks stay in the DOM (IDs and renderers keep
// working); CSS hides inactive ones. The selection is remembered per view in localStorage
// and deep-linkable as #<view>/<tab>.
const STORE = 'macroTerminal.tabs.';
const listeners: Array<(view: string, tab: string) => void> = [];

function viewId(section: Element) { return section.id.replace(/^view-/, ''); }

function tabsOf(section: HTMLElement) {
  return (section.dataset.tabs || '').split(',').map(pair => {
    const [id, ...label] = pair.split(':');
    return { id: id.trim(), label: label.join(':').trim() || id.trim() };
  }).filter(t => t.id);
}

// Older Markets bookmarks used one tab per panel. Map those ids onto Desk / Headlines / Context.
const TAB_ALIASES: Record<string, Record<string, string>> = {
  markets: { brief: 'desk', releases: 'context', cross: 'context', drivers: 'context', cot: 'context', liquidity: 'context', heatmap: 'context', surprise: 'context' },
};

function resolveTab(view: string, tab: string, tabs: Array<{ id: string }>) {
  const aliased = TAB_ALIASES[view]?.[tab] || tab;
  return tabs.some(t => t.id === aliased) ? aliased : tabs[0].id;
}

function tabForPanel(section: HTMLElement, panel: HTMLElement) {
  const view = viewId(section);
  const tabs = tabsOf(section);
  const own = panel.dataset.tab || '';
  if (tabs.some(t => t.id === own)) return own;
  const grouped = tabs.find(t => panel.hasAttribute(`data-tab-${t.id}`));
  return grouped ? grouped.id : resolveTab(view, own, tabs);
}

function remembered(view: string) {
  try { return localStorage.getItem(STORE + view); } catch { return null; }
}

export function selectTab(view: string, tab: string, { focus = false, persist = true } = {}) {
  const section = document.getElementById(`view-${view}`) as HTMLElement | null;
  if (!section || !section.dataset.tabs) return;
  const tabs = tabsOf(section);
  tab = resolveTab(viewId(section), tab, tabs);
  section.dataset.activeTab = tab;
  section.querySelectorAll<HTMLElement>('[role="tab"]').forEach(button => {
    const active = button.dataset.tabId === tab;
    button.setAttribute('aria-selected', String(active));
    button.tabIndex = active ? 0 : -1;
    button.classList.toggle('active', active);
    if (active && focus) button.focus();
  });
  section.querySelectorAll<HTMLElement>('[data-tab]').forEach(panel => {
    const visible = panel.dataset.tab === tab || panel.hasAttribute(`data-tab-${tab}`);
    panel.classList.toggle('tab-hidden', !visible);
    panel.setAttribute('aria-labelledby', `tab-${view}-${visible ? tab : panel.dataset.tab}`);
  });
  if (persist) {
    try { localStorage.setItem(STORE + view, tab); } catch {}
    if (typeof history !== 'undefined' && history.replaceState && typeof location !== 'undefined') {
      try { history.replaceState(null, '', `#${view}/${tab}`); } catch {}
    }
  }
  listeners.forEach(fn => fn(view, tab));
}

// Switch to the tab that contains `el` (used by links that jump to a block).
export function revealTab(el: Element | null) {
  const panel = el?.closest<HTMLElement>('[data-tab]');
  const section = el?.closest('.view-section');
  if (panel && section) selectTab(viewId(section), tabForPanel(section as HTMLElement, panel));
}

export function onTabChange(fn: (view: string, tab: string) => void) { listeners.push(fn); }

export function deepLink(): { view: string; tab?: string } | null {
  if (typeof location === 'undefined' || !location.hash) return null;
  const [view, tab] = decodeURIComponent(location.hash.slice(1)).split('/');
  return view ? { view, tab } : null;
}

export function initTabs() {
  if (typeof document.querySelectorAll !== 'function') return;
  const link = deepLink();
  document.querySelectorAll<HTMLElement>('.view-section[data-tabs]').forEach(section => {
    const view = viewId(section);
    const list = section.querySelector<HTMLElement>('[data-tablist]');
    if (!list) return;
    const tabs = tabsOf(section);
    list.setAttribute('role', 'tablist');
    list.setAttribute('aria-label', `${section.getAttribute('aria-label') || view} sections`);
    list.innerHTML = '';
    const panels = [...section.querySelectorAll<HTMLElement>('[data-tab]')];
    panels.forEach((panel, index) => {
      if (!panel.id) panel.id = `panel-${view}-${index}`;
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', `tab-${view}-${panel.dataset.tab}`);
    });
    tabs.forEach(t => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'view-tab';
      button.id = `tab-${view}-${t.id}`;
      button.dataset.tabId = t.id;
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', panels.filter(panel => panel.dataset.tab === t.id
        || panel.hasAttribute(`data-tab-${t.id}`)).map(panel => panel.id).join(' '));
      button.textContent = t.label;
      button.addEventListener('click', () => selectTab(view, t.id));
      list.appendChild(button);
    });
    list.addEventListener('keydown', (event: KeyboardEvent) => {
      const keys = ['ArrowRight', 'ArrowLeft', 'Home', 'End'];
      if (!keys.includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      const ids = tabs.map(t => t.id);
      const current = ids.indexOf(section.dataset.activeTab || ids[0]);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? ids.length - 1
        : (current + (event.key === 'ArrowRight' ? 1 : -1) + ids.length) % ids.length;
      selectTab(view, ids[next], { focus: true });
    });
    const initial = link?.view === view && link.tab ? link.tab : remembered(view) || tabs[0].id;
    selectTab(view, initial, { persist: link?.view === view });
  });
}
