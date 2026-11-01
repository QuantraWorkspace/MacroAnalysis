// Right-align numeric table columns everywhere: a column whose body cells all read as numbers gets .is-num.
const NUMERIC = /^[+\-−]?[$€£¥]?\d[\d,]*(\.\d+)?\s*(%|pp|bps?|k|m|bn|x|lots?|oz|pts)?$/i;

function cellText(cell: Element) {
  // First visual line: the first element child when the cell stacks a value over a caption.
  const first = cell.firstElementChild && cell.firstElementChild.tagName !== 'BR' ? cell.firstElementChild : cell;
  return (first.textContent || '').trim();
}

export function alignNumericColumns(root: ParentNode = document) {
  root.querySelectorAll('table').forEach(table => {
    const rows = [...table.querySelectorAll('tbody tr')].map(r => [...r.children]);
    if (!rows.length) return;
    const width = Math.max(...rows.map(r => r.length));
    if (!Number.isFinite(width)) return;
    for (let c = 0; c < width; c++) {
      const texts = rows.map(r => r[c] ? cellText(r[c]) : '').filter(t => t && t !== '—' && t !== 'n/a');
      const numeric = texts.length > 0 && texts.every(t => NUMERIC.test(t.split(/\s·\s|\s{2,}/)[0]));
      rows.forEach(r => r[c]?.classList.toggle('is-num', numeric));
      const head = table.querySelector('thead tr');
      head?.children[c]?.classList.toggle('is-num', numeric);
    }
  });
}

let pending = false;
export function initTableAlign() {
  if (typeof MutationObserver === 'undefined') return; // non-DOM test harness
  alignNumericColumns();
  new MutationObserver(() => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; alignNumericColumns(); });
  }).observe(document.body, { childList: true, subtree: true });
}
