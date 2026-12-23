// Collapses long explanatory text (methodology notes, card descriptions) behind a
// "Show details" toggle so key numbers stay prominent. Works on re-rendered content.
const SELECTOR = '.kpi-desc, .accuracy-note, .ta-footnote, .panel-note, .briefing-grid article p.muted';
const MIN_CHARS = 140;

function attach(el: HTMLElement) {
  if (el.closest('details')) return;
  const text = el.textContent?.trim() ?? '';
  const toggle = el.nextElementSibling as HTMLElement | null;
  const hasToggle = toggle?.classList.contains('details-toggle');
  if (text.length < MIN_CHARS) {
    el.classList.remove('is-collapsible', 'is-open');
    if (hasToggle) toggle!.remove();
    return;
  }
  if (hasToggle) return;
  el.classList.add('is-collapsible');
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'details-toggle';
  button.textContent = 'Show details';
  button.setAttribute('aria-expanded', 'false');
  button.addEventListener('click', () => {
    const open = el.classList.toggle('is-open');
    button.textContent = open ? 'Hide details' : 'Show details';
    button.setAttribute('aria-expanded', String(open));
  });
  el.after(button);
}

function scan() {
  if (typeof document.querySelectorAll !== 'function') return;
  document.querySelectorAll<HTMLElement>(SELECTOR).forEach(attach);
}

export function initDetails() {
  let queued = false;
  const schedule = () => {
    if (queued) return;
    queued = true;
    setTimeout(() => { queued = false; scan(); }, 50);
  };
  try { scan(); } catch { return; }
  if (typeof MutationObserver === 'undefined' || !document.body) return;
  new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true, characterData: true });
}
