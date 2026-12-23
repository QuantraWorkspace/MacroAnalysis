const sanitizeEngineText = (str: any): string => {
  if (typeof str !== 'string') return str || '';
  return str
    .replace(/\bgemini-[a-z0-9\.\-]+/gi, 'Intelligent Engine')
    .replace(/\bGoogle\s+Gemini\b/gi, 'Intelligent Engine')
    .replace(/\bGemini\s+AI\b/gi, 'Intelligent Engine')
    .replace(/\bGemini\b/gi, 'Intelligent Engine');
};

const dateLabel = (d: any) => {
  if (!d) return '—';
  try {
    return new Date(d + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
  } catch {
    return d;
  }
};

const number = (n: any, d = 2) => {
  if (n === null || n === undefined || isNaN(n)) return '—';
  return Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
};

const monthShift = (d: any, n: any) => {
  const t = new Date(d + 'T00:00:00Z');
  t.setUTCDate(1);
  t.setUTCMonth(t.getUTCMonth() + n);
  return t.toISOString().slice(0, 10);
};

const fmt = (s: any, v: any) => number(v, s.decimals) + (s.unit.startsWith('%') ? '%' : '');

const unitLabel = (s: any) => s.unit.startsWith('%') ? (s.unit === '%' ? 'rate' : s.unit.slice(2)) : s.unit;

const changeUnit = (s: any) => s.unit.startsWith('%') ? 'pp' : s.unit === 'index' ? 'pts' : s.unit === 'thousand jobs' ? 'k jobs' : s.unit === 'million jobs' ? 'm jobs' : s.unit === '$ trillion' ? 'tn' : 'k units';

const escape = (x: any) => String(x).replace(/[&<>"']/g, c => (({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' } as Record<string, string>)[c]));

// Signed number with a leading + for positives; em dash for missing values.
const signed = (v: any, decimals = 1) => (v == null || !Number.isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${number(v, decimals)}`);

const clamp = (v: any, min = -10, max = 10) => Math.max(min, Math.min(max, v));

const formatTimestamp = (isoOrDate: any): string => {
  if (!isoOrDate) return 'Not yet updated';
  try {
    const d = new Date(isoOrDate);
    if (isNaN(d.getTime())) return String(isoOrDate);
    return new Intl.DateTimeFormat('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false
    }).format(d);
  } catch {
    return String(isoOrDate);
  }
};

function monthName(ym: any) {
  if (!ym) return '—';
  try {
    return new Date(`${ym.slice(0, 7)}-01T00:00:00Z`).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  } catch {
    return ym;
  }
}

export { changeUnit, clamp, dateLabel, escape, fmt, formatTimestamp, monthName, monthShift, number, sanitizeEngineText, signed, unitLabel };

/** Shift a 'YYYY-MM' month by delta months. */
export function shiftYearMonth(month: string, delta: number) {
  const index = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + delta;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`;
}
