// Collapsible icon sidebar. The choice is remembered per machine.
const KEY = 'macroTerminal.sidebar.collapsed';

function setSidebarCollapsed(collapsed: boolean): void {
  document.body?.classList?.toggle('sidebar-collapsed', collapsed);
  const btn = document.getElementById('side-collapse');
  btn?.setAttribute('aria-pressed', String(collapsed));
  btn?.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
  try { localStorage.setItem(KEY, collapsed ? '1' : '0'); } catch { /* storage unavailable */ }
}

export function initSidebar(): void {
  let saved = false;
  try { saved = localStorage.getItem(KEY) === '1'; } catch { /* storage unavailable */ }
  setSidebarCollapsed(saved);
  document.getElementById('side-collapse')?.addEventListener('click', () => setSidebarCollapsed(!document.body?.classList?.contains('sidebar-collapsed')));
  document.addEventListener('keydown', e => {
    const t = e.target as HTMLElement;
    if (e.key === '[' && !e.metaKey && !e.ctrlKey && !/INPUT|TEXTAREA|SELECT/.test(t?.tagName || '')) setSidebarCollapsed(!document.body?.classList?.contains('sidebar-collapsed'));
  });
}
