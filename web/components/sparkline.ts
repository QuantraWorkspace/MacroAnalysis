// Small inline trend charts and change arrows, styled entirely by design tokens (see .spark / .chg in style.css).
import { escape } from '../core/format';

export function sparkline(values: number[], opts: { width?: number; height?: number; label?: string } = {}): string {
  const pts = values.filter(v => Number.isFinite(v));
  if (pts.length < 2) return '<span class="spark spark-empty" aria-hidden="true"></span>';
  const w = opts.width ?? 96, h = opts.height ?? 28, pad = 2;
  const lo = Math.min(...pts), hi = Math.max(...pts), span = hi - lo || 1;
  const xy = pts.map((v, i) => [pad + (i * (w - 2 * pad)) / (pts.length - 1), h - pad - ((v - lo) / span) * (h - 2 * pad)]);
  const d = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
  const dir = pts.at(-1)! > pts[0] ? 'up' : pts.at(-1)! < pts[0] ? 'down' : 'flat';
  const [ex, ey] = xy.at(-1)!;
  return `<svg class="spark" data-dir="${dir}" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${escape(opts.label || 'Trend')}">
    <path class="spark-area" d="${d} L${ex.toFixed(1)} ${h} L${pad} ${h} Z"/><path class="spark-line" d="${d}"/><circle class="spark-dot" cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="2.2"/></svg>`;
}

// Arrow + signed change. Direction is shown by shape as well as colour (colour-blind safe).
export function changeArrow(delta: number | null | undefined, text: string): string {
  if (delta == null || !Number.isFinite(delta)) return '<span class="chg" data-dir="na">No prior reading</span>';
  const dir = delta > 0 ? 'up' : delta < 0 ? 'down' : 'flat';
  const glyph = dir === 'up' ? '▲' : dir === 'down' ? '▼' : '■';
  return `<span class="chg" data-dir="${dir}"><span aria-hidden="true">${glyph}</span> ${escape(text)}</span>`;
}
