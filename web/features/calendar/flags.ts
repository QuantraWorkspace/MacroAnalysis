const REGIONS: Record<string, string> = {
  USD: 'United States',
  EUR: 'Euro area',
  GBP: 'United Kingdom',
  JPY: 'Japan',
  AUD: 'Australia',
  CAD: 'Canada',
  CHF: 'Switzerland',
};

const FLAGS: Record<string, string> = {
  USD: `
    <rect width="18" height="12" fill="#b22234"/>
    <rect y="1.71" width="18" height="1.72" fill="#fff"/>
    <rect y="5.14" width="18" height="1.72" fill="#fff"/>
    <rect y="8.57" width="18" height="1.72" fill="#fff"/>
    <rect width="7.6" height="6.4" fill="#3c3b6e"/>
    <circle cx="1.6" cy="1.4" r="0.45" fill="#fff"/>
    <circle cx="3.4" cy="1.4" r="0.45" fill="#fff"/>
    <circle cx="5.2" cy="1.4" r="0.45" fill="#fff"/>
    <circle cx="2.5" cy="3.1" r="0.45" fill="#fff"/>
    <circle cx="4.3" cy="3.1" r="0.45" fill="#fff"/>
    <circle cx="1.6" cy="4.8" r="0.45" fill="#fff"/>
    <circle cx="3.4" cy="4.8" r="0.45" fill="#fff"/>
    <circle cx="5.2" cy="4.8" r="0.45" fill="#fff"/>
  `,
  EUR: `
    <rect width="18" height="12" fill="#003399"/>
    <circle cx="9" cy="2.3" r="0.55" fill="#ffcc00"/>
    <circle cx="11.4" cy="3.1" r="0.55" fill="#ffcc00"/>
    <circle cx="12.8" cy="5.1" r="0.55" fill="#ffcc00"/>
    <circle cx="12.8" cy="7.4" r="0.55" fill="#ffcc00"/>
    <circle cx="11.4" cy="9.3" r="0.55" fill="#ffcc00"/>
    <circle cx="9" cy="10.1" r="0.55" fill="#ffcc00"/>
    <circle cx="6.6" cy="9.3" r="0.55" fill="#ffcc00"/>
    <circle cx="5.2" cy="7.4" r="0.55" fill="#ffcc00"/>
    <circle cx="5.2" cy="5.1" r="0.55" fill="#ffcc00"/>
    <circle cx="6.6" cy="3.1" r="0.55" fill="#ffcc00"/>
  `,
  GBP: `
    <rect width="18" height="12" fill="#012169"/>
    <path d="M0 0 L18 12 M18 0 L0 12" stroke="#fff" stroke-width="2.4"/>
    <path d="M0 0 L18 12 M18 0 L0 12" stroke="#c8102e" stroke-width="1.1"/>
    <path d="M9 0 V12 M0 6 H18" stroke="#fff" stroke-width="3.4"/>
    <path d="M9 0 V12 M0 6 H18" stroke="#c8102e" stroke-width="1.8"/>
  `,
  JPY: `
    <rect width="18" height="12" fill="#fff"/>
    <circle cx="9" cy="6" r="3.3" fill="#bc002d"/>
  `,
  AUD: `
    <rect width="18" height="12" fill="#012169"/>
    <rect width="8" height="6" fill="#012169"/>
    <path d="M0 0 L8 6 M8 0 L0 6" stroke="#fff" stroke-width="1.3"/>
    <path d="M4 0 V6 M0 3 H8" stroke="#fff" stroke-width="1.8"/>
    <path d="M4 0 V6 M0 3 H8" stroke="#c8102e" stroke-width="0.9"/>
    <circle cx="13.2" cy="3.2" r="0.7" fill="#fff"/>
    <circle cx="15.2" cy="6.1" r="0.55" fill="#fff"/>
    <circle cx="12.4" cy="7.6" r="0.55" fill="#fff"/>
    <circle cx="14.6" cy="9.4" r="0.5" fill="#fff"/>
    <circle cx="11.2" cy="5.4" r="0.4" fill="#fff"/>
  `,
  CAD: `
    <rect width="18" height="12" fill="#fff"/>
    <rect width="4.6" height="12" fill="#d52b1e"/>
    <rect x="13.4" width="4.6" height="12" fill="#d52b1e"/>
    <path d="M9 2.1 L9.7 4.1 L11.6 3.6 L10.7 5.3 L12.4 6.1 L10.6 6.8 L11.1 8.8 L9 7.7 L6.9 8.8 L7.4 6.8 L5.6 6.1 L7.3 5.3 L6.4 3.6 L8.3 4.1 Z" fill="#d52b1e"/>
  `,
  CHF: `
    <rect width="18" height="12" fill="#d52b1e"/>
    <rect x="7.5" y="2.2" width="3" height="7.6" fill="#fff"/>
    <rect x="5.1" y="4.5" width="7.8" height="3" fill="#fff"/>
  `,
};

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] || char));
}

function currencyRegion(currency: string) {
  return REGIONS[String(currency || '').toUpperCase()] || '';
}

function currencyFlag(currency: string) {
  const code = String(currency || '').toUpperCase();
  const art = FLAGS[code];
  if (!art) return '';
  return `<svg class="cal-flag" data-currency="${code}" viewBox="0 0 18 12" width="18" height="12" aria-hidden="true" focusable="false">${art}</svg>`;
}

function currencyMark(currency: string) {
  const code = String(currency || '').toUpperCase();
  const region = currencyRegion(code);
  const flag = currencyFlag(code);
  const tag = `<span class="cal-currency-tag">${escapeHtml(code)}</span>`;
  if (!flag) return tag;
  return `<span class="cal-ccy" title="${escapeHtml(region)}">${flag}${tag}</span>`;
}

function currencyFilterChoices() {
  return [
    { value: 'all', label: 'All currencies' },
    ...Object.keys(REGIONS).map(code => ({ value: code, label: code })),
  ];
}

export { currencyRegion, currencyFlag, currencyMark, currencyFilterChoices };
