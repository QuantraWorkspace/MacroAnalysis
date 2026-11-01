// @ts-nocheck
// Cmd/Ctrl-K command bar: fuzzy-jump to views, tabs and actions.
import { $ } from '../core/dom';
import { COMMAND_BAR_MAX_RESULTS } from '../core/config';
import { escape } from '../core/format';
import { liveGoldBias } from '../features/gold/live';

let commands = [];
let active = 0;

export function score(query, label) {
  const q = query.toLowerCase().trim(), l = label.toLowerCase();
  if (!q) return 1;
  if (l.includes(q)) return 100 - l.indexOf(q);
  let i = 0;
  for (const ch of l) if (ch === q[i]) i++;
  return i === q.length ? 10 : 0;
}

export function matches(query, list, max = COMMAND_BAR_MAX_RESULTS) {
  return list.map(c => ({ c, s: Math.max(score(query, c.label), score(query, c.keywords || '') - 1) })).filter(x => x.s > 0).sort((a, b) => b.s - a.s).slice(0, max).map(x => x.c);
}

function buildCommands(switchView, selectTab) {
  const list = [];
  document.querySelectorAll('.nav-item[data-view]').forEach(b => list.push({ group: 'Go to', label: b.querySelector('.nav-label')?.textContent.trim() || b.dataset.view, keywords: `${b.closest('.nav-group')?.querySelector('.nav-group-label')?.textContent || ''} ${b.dataset.view}`, run: () => switchView(b.dataset.view) }));
  document.querySelectorAll('section.view-section[data-tabs]').forEach(sec => {
    const view = sec.id.replace('view-', '');
    sec.dataset.tabs.split(',').forEach(pair => {
      const [id, label] = pair.split(':');
      list.push({ group: 'Tab', label: `${label} (${view})`, run: () => { switchView(view); selectTab(view, id); } });
    });
  });
  const click = id => () => $(id)?.click();
  const g = liveGoldBias();
  list.push({ group: 'Gold', label: `Gold bias v2: ${g.label}${g.ruleLabel ? ` · ${g.ruleLabel}` : ''}`, keywords: 'gold bias live v2 xau long cash', run: () => switchView('exogenous') },
    { group: 'Gold', label: 'Compare gold bias v1 and v2 (Risk & models)', keywords: 'gold bias v1 backtest compare', run: () => { switchView('pro'); selectTab('pro', 'backtest'); } });
  list.push({ group: 'Action', label: 'Refresh macro data', run: click('refresh') },
    { group: 'Action', label: 'Refresh FX data', run: () => { switchView('fx'); click('fx-refresh')(); } },
    { group: 'Action', label: 'Refresh markets & news', run: () => { switchView('markets'); click('mk-refresh')(); } },
    { group: 'Action', label: 'Open alerts', run: click('alerts-btn') },
    { group: 'Action', label: 'Toggle theme', run: click('theme-toggle') },
    { group: 'Action', label: 'Position size calculator', run: () => { switchView('trading'); selectTab('trading', 'sizer'); } },
    { group: 'Action', label: 'Add journal trade', run: () => { switchView('trading'); selectTab('trading', 'journal'); setTimeout(() => document.querySelector('#jr-form input')?.focus(), 50); } });
  return list;
}

function render(query) {
  const results = matches(query, commands);
  active = Math.min(active, Math.max(0, results.length - 1));
  $('cmdk-list').innerHTML = results.map((c, i) => `<li role="option" data-i="${i}" aria-selected="${i === active}"><small>${escape(c.group)}</small> ${escape(c.label)}</li>`).join('') || '<li class="cmdk-empty">No matches</li>';
  return results;
}

export function initCommandBar(switchView, selectTab) {
  const dlg = $('cmdk'), input = $('cmdk-input');
  if (!dlg || !input) return;
  let results = [];
  const open = () => { commands = buildCommands(switchView, selectTab); active = 0; input.value = ''; results = render(''); dlg.hidden = false; input.focus(); };
  const close = () => { dlg.hidden = true; };
  const runAt = i => { const c = results[i]; close(); c?.run(); };
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); dlg.hidden ? open() : close(); }
    else if (!dlg.hidden && e.key === 'Escape') close();
  });
  input.addEventListener('input', () => { active = 0; results = render(input.value); });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); active = Math.min(active + 1, results.length - 1); results = render(input.value); }
    if (e.key === 'ArrowUp') { e.preventDefault(); active = Math.max(active - 1, 0); results = render(input.value); }
    if (e.key === 'Enter') { e.preventDefault(); runAt(active); }
  });
  $('cmdk-list').addEventListener('click', e => { const li = e.target.closest('li[data-i]'); if (li) runAt(Number(li.dataset.i)); });
  dlg.addEventListener('click', e => { if (e.target === dlg) close(); });
  $('cmdk-open')?.addEventListener('click', open);
}
