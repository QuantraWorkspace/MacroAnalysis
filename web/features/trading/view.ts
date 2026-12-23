// @ts-nocheck
// Trading view: model trade ideas only.
import { $, setHtml } from '../../core/dom';
import { escape, number } from '../../core/format';
import { liveGoldBias, loadGoldLive } from '../gold/live';
import { allScores, loadFx } from '../fx/view';
import { pairScores } from '../fx/pairs';
import { loadCross } from '../markets/view';
import { tradeIdeas } from './sizing';

const set = setHtml;
const dp = sym => sym === 'XAUUSD' ? 2 : sym.endsWith('JPY') ? 3 : 5;

function goldBias() { try { return liveGoldBias(); } catch { return null; } }

function goldLine() {
  const g = goldBias();
  if (!g) return '';
  return `<p class="mc-meta"><span class="kpi-pill ${g.pill}">${escape(g.label)}</span> ${g.bias === 'long' ? 'XAUUSD long idea below.' : g.bias === 'cash' ? 'No XAUUSD idea this month.' : escape(g.desc)}</p>`;
}

function convictionLine(conviction) {
  if (!conviction || conviction === 'weak') return '';
  return `<small>${escape(conviction)} conviction</small>`;
}

function ideasHtml(ideas) {
  if (!ideas.length) return `${goldLine()}<p class="accuracy-note">No idea passes the rules right now (gold bias v2 is in cash and no pair gap is large enough).</p>`;
  return `<p class="fx-warn"><strong>Model output, not advice.</strong> Levels use the mean daily move. Check live prices before acting.</p>${goldLine()}
  <div class="fx-table-wrap"><table class="fx-table trade-ideas-table"><thead><tr><th>Market</th><th>Direction</th><th>Entry</th><th>Stop</th><th>Target</th><th>Basis</th></tr></thead><tbody>
  ${ideas.map(i => `<tr><td><strong>${escape(i.symbol)}</strong>${convictionLine(i.conviction)}</td>
    <td data-dir="${i.direction === 'long' ? 1 : -1}">${i.direction.toUpperCase()}</td>
    ${i.levels ? `<td class="fx-num">${number(i.levels.entry, dp(i.symbol))}</td><td class="fx-num">${number(i.levels.stop, dp(i.symbol))}</td><td class="fx-num">${number(i.levels.target, dp(i.symbol))}<small>ref ${escape(i.asOf || '')}</small></td>` : `<td colspan="3"><small>${escape(i.levelNote || 'Levels unavailable.')}</small></td>`}
    <td>${escape(i.basis)}${i.levelNote && i.levels ? `<small>${escape(i.levelNote)}</small>` : ''}</td></tr>`).join('')}
  </tbody></table></div>`;
}

export async function renderTrading() {
  await Promise.all([loadFx(), loadCross(), loadGoldLive()]);
  const scores = allScores();
  const cross = await loadCross();
  set('tr-ideas-content', ideasHtml(tradeIdeas(goldBias(), scores ? pairScores(scores) : [], cross)));
}

export function initTrading() {
  $('tr-refresh')?.addEventListener('click', () => { void renderTrading(); });
}
