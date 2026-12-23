// Fed brief tab: documents crawled from federalreserve.gov and trusted Fed headlines (scripts/fed_brief.py), the
// word diff between the last two FOMC statements, and a Gemini brief written from those documents only. Every
// point cites one document and a verbatim quote; the app checks the quote and flags the points it cannot find.
import { setHtml } from '../../core/dom';
import { escape, formatTimestamp } from '../../core/format';
import { runFeed } from '../../data/feed';
import { errorState } from '../../components/states';
import { claimMark } from '../../components/claims';

let autoWritten = false;
let busy = false;
const KIND: Record<string, string> = { statement: 'FOMC statement', minutes: 'FOMC minutes', beige: 'Beige Book', speech: 'Speech', headline: 'Headline' };
const LEAN: Record<string, string> = { hawkish: 'Hawkish', balanced: 'Balanced', dovish: 'Dovish' };
const day = (iso: string) => {
  if (!iso) return '—';
  const d = new Date(`${iso.length === 7 ? `${iso}-01` : iso.slice(0, 10)}T12:00:00Z`);
  return d.toLocaleDateString(undefined, iso.length === 7 ? { month: 'short', year: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' });
};

function cite(id: string | null, docs: Map<string, any>) {
  const d = id ? docs.get(id) : null;
  if (!d) return '<span class="fb-cite fb-cite-missing" title="The model cited a document that was not provided">?</span>';
  return `<a class="fb-cite" href="${escape(d.url)}" target="_blank" rel="noopener noreferrer" title="${escape(`${d.title} · ${d.publisher} · ${day(d.date)}`)}">${escape(id || "")}</a>`;
}

function evidence(item: any, docs: Map<string, any>) {
  const d = item.docId ? docs.get(item.docId) : null;
  const where = d ? `${KIND[d.kind] || d.kind}${d.kind === 'speech' || d.kind === 'headline' ? `: ${d.title}` : ''}, ${day(d.date)}` : 'unknown document';
  if (item.verified) return `<blockquote class="fb-quote">“${escape(item.quote)}”<cite>${escape(where)}</cite></blockquote>`;
  return `<div class="fb-unverified">${claimMark('unchecked', 'Quote not found in the cited document.')} <strong>Quote not found in the cited source.</strong> The model's wording differs from ${escape(where)}, so check this point yourself.
    ${item.sourceSays ? `<blockquote class="fb-quote">The source says: “${escape(item.sourceSays)}”</blockquote>` : ''}</div>`;
}

function item(x: any, docs: Map<string, any>, label = '') {
  return `<li class="fb-item" data-verified="${x.verified ? 'true' : 'false'}">${label ? `<span class="fb-topic">${escape(label)}</span>` : ''}
    <p>${escape(x.text)} ${cite(x.docId, docs)}${x.verified ? ` ${claimMark('checked', x.why || 'Quote found word for word in the cited document.', 'quote found')}` : ''}</p>${evidence(x, docs)}</li>`;
}

function briefHtml(d: any, docs: Map<string, any>, writing: boolean) {
  const b = d.brief;
  const primary = d.docs.filter((x: any) => x.kind !== 'headline').length;
  const headlines = d.docs.length - primary;
  const actions = `<div class="fb-actions">
    <button type="button" class="btn-secondary" data-fb="write"${!d.hasKey || writing ? ' disabled' : ''}>${b ? 'Rewrite brief' : 'Write brief'}</button>
    <button type="button" class="btn-secondary" data-fb="crawl"${writing ? ' disabled' : ''}>Read sources again</button></div>`;
  const read = `Read ${primary} Fed document${primary === 1 ? '' : 's'} and ${headlines} headline${headlines === 1 ? '' : 's'} ${formatTimestamp(d.crawledAt)}`;
  const writingNote = writing ? ' · <span class="fb-busy">Writing the brief from these documents…</span>' : '';
  const notes = [d.briefError ? `<p class="fb-error">${escape(d.briefError)}</p>` : '',
    !d.hasKey ? '<p class="fb-note">Add a Gemini API key in Settings to write the brief. The statement changes and the sources below do not need one.</p>' : '',
    b && d.briefStale ? '<p class="fb-note">The Fed documents changed since this brief was written, or it is over a day old. Rewrite it to include them.</p>' : ''].join('');
  if (!b) return `<div class="fb-head"><p class="mc-meta">${escape(read)}${writingNote}</p>${actions}</div>${notes}`;
  const checked = `${b.verified} of ${b.total} quotes found word for word in their source`;
  return `<div class="fb-head"><p class="mc-meta">${escape(read)} · Brief written ${escape(formatTimestamp(b.generatedAt))} by ${escape(b.model)} · <span class="fb-check" data-all="${b.verified === b.total}">${escape(checked)}</span>${writingNote}</p>${actions}</div>${notes}
    <p class="fb-headline">${escape(b.headline)} ${claimMark('unchecked', b.headlineCheck?.why || 'A one-line summary by the model, not a quote. Check it against the quoted points below.')}</p>
    ${b.stance?.lean ? `<div class="fb-stance"><span class="fb-lean" data-lean="${escape(b.stance.lean)}">${escape(LEAN[b.stance.lean])}</span><ul class="fb-list">${item(b.stance, docs)}</ul></div>` : ''}
    <h4 class="section-subtitle">Key points</h4><ul class="fb-list">${b.points.map((x: any) => item(x, docs, x.topic)).join('')}</ul>
    ${b.watch.length ? `<h4 class="section-subtitle">What to watch</h4><ul class="fb-list">${b.watch.map((x: any) => item(x, docs)).join('')}</ul>` : ''}
    <p class="mc-meta">Written by AI from the documents listed below only, with web search off. A point whose quote is not in its source is flagged. Not advice.</p>`;
}

function diffHtml(diff: any) {
  if (!diff) return '';
  const vote = (s: string | null) => s?.match(/(\d+)\s*[–-]\s*(\d+)\s*vote/)?.slice(1).join('–') || '?';
  const changed = diff.segments.some((s: any) => s[0] !== 'same');
  const body = diff.segments.map(([op, text]: [string, string]) => op === 'del' ? `<del>${escape(text)}</del>` : op === 'add' ? `<ins>${escape(text)}</ins>` : escape(text)).join(' ');
  return `<h4 class="section-subtitle">What changed in the FOMC statement</h4>
    <p class="mc-meta">${escape(day(diff.from))} → ${escape(day(diff.to))} · vote ${escape(vote(diff.voteFrom))} → ${escape(vote(diff.voteTo))} · <del>removed</del> <ins>added</ins></p>
    <div class="fb-diff">${changed ? body : 'No change in wording.'}</div>`;
}

function sourcesHtml(d: any) {
  const row = (x: any) => `<tr><td>${escape(x.id)}</td><td><a href="${escape(x.url)}" target="_blank" rel="noopener noreferrer">${escape(x.title)}</a></td><td>${escape(KIND[x.kind] || x.kind)}</td><td>${escape(x.publisher)}</td><td>${escape(day(x.date))}</td></tr>`;
  const primary = d.docs.filter((x: any) => x.kind !== 'headline'), news = d.docs.filter((x: any) => x.kind === 'headline');
  return `<h4 class="section-subtitle">Sources read</h4>
    <div class="fx-table-wrap"><table class="fx-table fb-sources"><thead><tr><th>Id</th><th>Document</th><th>Type</th><th>Publisher</th><th>Date</th></tr></thead><tbody>${primary.map(row).join('')}${news.map(row).join('')}</tbody></table></div>
    <p class="mc-meta">Fed documents are read in full from federalreserve.gov (long minutes and speeches are cut at a length limit). Headlines come from Reuters, AP, CNBC, Bloomberg, WSJ and the FT through Google News, titles only.${d.errors?.length ? ` Could not read: ${escape(d.errors.join('; '))}.` : ''}</p>`;
}

function show(d: any, writing = false) {
  const docs = new Map<string, any>(d.docs.map((x: any) => [x.id, x]));
  setHtml('fed-brief-content', `${briefHtml(d, docs, writing)}${diffHtml(d.statementDiff)}${sourcesHtml(d)}`);
}

export async function renderFedBrief(force = false, write = false) {
  if (busy) return;
  busy = true;
  try {
    const args = [...(force ? ['--refresh'] : []), ...(write ? ['--write'] : [])];
    const r = await runFeed('fed-brief', args, undefined, { cacheKey: 'fed-brief', onCached: c => { if (c.data) show(c.data); } });
    const d = r.data;
    if (!d) { setHtml('fed-brief-content', errorState(`Unavailable · ${r.note || 'Fed documents could not be read.'}`, '#fed-refresh')); return; }
    if (write && (d.briefError || ((r.note || r.error) && (!d.brief || d.briefStale)))) {
      show({ ...d, briefError: d.briefError || r.note || 'The brief could not be written. The previous brief and the statement changes below are still available.' });
      return;
    }
    show(d);
    // One automatic write per session when the documents are new and a key is set; later rewrites are on request.
    if (!write && !autoWritten && d.hasKey && d.briefStale && !r.note) {
      autoWritten = true;
      show(d, true);
      const w = await runFeed('fed-brief', ['--write'], undefined, { cacheKey: 'fed-brief' });
      const written = w.data || d;
      const failed = !w.data || !!written.briefError || ((!!w.note || !!w.error) && (!written.brief || written.briefStale));
      show({
        ...written,
        briefError: written.briefError || (failed ? (w.note || 'The brief could not be written. The previous brief and the statement changes below are still available.') : undefined),
      });
    }
  } finally {
    busy = false;
  }
}

export function initFedBrief() {
  document.getElementById('fed-brief-content')?.addEventListener('click', event => {
    const action = (event.target as HTMLElement).closest<HTMLElement>('[data-fb]')?.dataset.fb;
    if (action === 'write') { autoWritten = true; void writeNow(); }
    if (action === 'crawl') void renderFedBrief(true);
  });
}

async function writeNow() {
  if (busy) return;
  const content = document.getElementById('fed-brief-content');
  content?.querySelectorAll<HTMLButtonElement>('[data-fb]').forEach(b => { b.disabled = true; });
  const busyNote = content?.querySelector('.fb-head .mc-meta');
  if (busyNote) busyNote.insertAdjacentHTML('beforeend', ' · <span class="fb-busy">Writing the brief…</span>');
  await renderFedBrief(false, true);
}
