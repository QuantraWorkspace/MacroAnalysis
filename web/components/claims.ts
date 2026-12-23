// How every AI feature shows its claims (py/macro_terminal/briefs/claim_check.py decides the status):
// checked: a ✓ and the source it was checked against; unchecked: ⚠️ and why, never presented as fact;
// estimate: ⚠️ Estimate, a prediction graded only after the release.
import { escape } from '../core/format';

export type Claim = { text: string; status: 'checked' | 'unchecked' | 'estimate' | 'label'; why: string };
export type Check = { claims?: Claim[]; checked: number; unchecked: number; estimates: number; total: number };

const INTERPRETATION = /^Interpretation/;

export function claimMark(status: string | undefined, why = '', source = '') {
  if (status === 'checked') return `<span class="claim-mark claim-ok" title="${escape(why)}">✓${source ? ` ${escape(source)}` : ''}</span>`;
  if (status === 'estimate') return `<span class="claim-mark claim-est" title="${escape(why)}">⚠️ Estimate</span>`;
  if (status === 'unchecked') return `<span class="claim-mark claim-warn" role="img" aria-label="${escape(`Not checked. ${why}`)}" title="${escape(`Not checked. ${why}`)}">⚠️</span>`;
  return `<span class="claim-mark claim-warn" title="Not checked: this was written before claims were checked.">⚠️</span>`;
}

/** A short reason shown beside an unchecked claim when it names something specific (a number not in the data). */
function reason(c: Claim) {
  return c.status === 'unchecked' && c.why && !INTERPRETATION.test(c.why) ? `<small class="claim-why">${escape(c.why)}</small>` : '';
}

/** The mark and, when specific, the reason, to append after a claim rendered elsewhere. */
export function claimTail(status: string | undefined, why = '', source = '') {
  return `${claimMark(status, why, status === 'checked' ? source : '')}${reason({ text: '', status: (status || 'unchecked') as Claim['status'], why })}`;
}

/** One AI text as a list of claims, each with its mark. format turns a claim's text into HTML (for [n] links). */
export function claimsHtml(check: Check | undefined, fallbackText: string, { format = escape, source = '' }: { format?: (t: string) => string; source?: string } = {}) {
  if (!check?.claims?.length) {
    return fallbackText ? `<p class="claim-line" data-status="unchecked">${format(fallbackText)} ${claimMark(undefined)}</p>` : '';
  }
  return `<ul class="claims">${check.claims.map(c => c.status === 'label'
    ? `<li class="claim-label">${format(c.text)}</li>`
    : `<li class="claim-line" data-status="${escape(c.status)}">${format(c.text)} ${claimMark(c.status, c.why, c.status === 'checked' ? source : '')}${reason(c)}</li>`).join('')}</ul>`;
}

/** 'n checked · n not checked · n estimates' for the head of an AI section. */
export function checkSummary(check: Check | undefined, what = 'statements') {
  if (!check) return '<span class="claim-summary" data-warn="true">⚠️ Not checked: written before claims were checked</span>';
  const parts = [`✓ ${check.checked} of ${check.total} ${what} checked against data or sources`];
  if (check.unchecked) parts.push(`⚠️ ${check.unchecked} not checked`);
  if (check.estimates) parts.push(`⚠️ ${check.estimates} estimate${check.estimates === 1 ? '' : 's'}`);
  return `<span class="claim-summary" data-warn="${check.unchecked > 0}">${parts.join(' · ')}</span>`;
}

/** The mark for a single short AI text, such as one headline's impact note. */
export function singleMark(check: Check | undefined) {
  const c = check?.claims?.[0];
  return claimMark(c?.status, c?.why);
}
