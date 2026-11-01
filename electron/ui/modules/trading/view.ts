// @ts-nocheck
// Trading view: model trade ideas, position sizer, SQLite trade journal and the honest-backtest status.
import { $ } from '../core/dom';
import { runFeed } from '../core/feed';
import { errorState } from '../core/states';
import { escape, formatTimestamp, number, signed } from '../core/format';
import { liveGoldBias, loadGoldLive } from '../gold/live';
import { allScores, loadFx } from '../fx/view';
import { pairScores } from '../fx/pairs';
import { loadCross } from '../markets/view';
import { positionSize, tradeIdeas } from './sizing';

const set = (id, html) => { const el = $(id); if (el) el.innerHTML = html; };
const dp = sym => sym === 'XAUUSD' ? 2 : sym.endsWith('JPY') ? 3 : 5;
let journal = null;
let lastIdeas = [];

function goldBias() { try { return liveGoldBias(); } catch { return null; } }

function goldLine() {
  const g = goldBias();
  if (!g) return '';
  return `<p class="mc-meta"><span class="kpi-pill ${g.pill}">${escape(g.label)}</span> Gold bias v2${g.ruleLabel ? ` · ${escape(g.ruleLabel)}` : ''}: ${g.bias === 'long' ? 'XAUUSD long idea below.' : g.bias === 'cash' ? 'no XAUUSD idea this month (v2 never shorts).' : escape(g.desc)} <small>${escape(g.reason || '')}</small></p>`;
}

function ideasHtml(ideas) {
  if (!ideas.length) return `${goldLine()}<p class="accuracy-note">No idea passes the rules right now (gold bias v2 is in cash and no pair gap is large enough).</p>`;
  return `<p class="fx-warn"><strong>Model output, not advice.</strong> Ideas come from gold bias v2 and FX pair score gaps; levels use the mean daily move. Check live prices and your own analysis.</p>${goldLine()}
  <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Market</th><th>Direction</th><th>Basis</th><th>Entry / stop / target</th><th></th></tr></thead><tbody>
  ${ideas.map((i, n) => `<tr><td><strong>${escape(i.symbol)}</strong><small>${escape(i.conviction)} conviction</small></td>
    <td data-dir="${i.direction === 'long' ? 1 : -1}">${i.direction.toUpperCase()}</td><td>${escape(i.basis)}</td>
    <td>${i.levels ? `${number(i.levels.entry, dp(i.symbol))} / ${number(i.levels.stop, dp(i.symbol))} / ${number(i.levels.target, dp(i.symbol))}<small>ref ${escape(i.asOf || '')}${i.levelNote ? ` · ${escape(i.levelNote)}` : ''}</small>` : `<small>${escape(i.levelNote || 'Levels unavailable.')}</small>`}</td>
    <td>${i.levels ? `<button type="button" class="btn-secondary" data-idea-size="${n}">Size it</button>` : ''}</td></tr>`).join('')}
  </tbody></table></div>`;
}

function journalHtml(j, note) {
  if (!j) return errorState(note || 'Journal unavailable.', '#tr-refresh');
  const s = j.stats;
  return `${note ? `<p class="mc-meta">${escape(note)}</p>` : ''}
  <div class="fx-hero"><span>Journal</span><strong>${s.closed} closed · ${s.open} open</strong><small>Win rate ${s.winRate == null ? '—' : `${s.winRate}%`} · net P&amp;L ${signed(s.netPnl, 2)} · avg ${s.avgPnl == null ? '—' : signed(s.avgPnl, 2)} · ${escape(j.pnlNote)}</small></div>
  <form id="jr-form" class="jr-form">
    <input name="symbol" placeholder="XAUUSD" required maxlength="10"><select name="direction"><option value="long">Long</option><option value="short">Short</option></select>
    <input name="lots" type="number" step="0.01" min="0.01" placeholder="Lots" required><input name="entry" type="number" step="any" placeholder="Entry" required>
    <input name="stop" type="number" step="any" placeholder="Stop"><input name="target" type="number" step="any" placeholder="Target">
    <input name="notes" placeholder="Notes" maxlength="300"><button class="btn-secondary" type="submit">Add trade</button></form>
  <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Opened</th><th>Market</th><th>Side</th><th>Lots</th><th>Entry</th><th>Stop / target</th><th>Exit</th><th>P&amp;L</th><th>Bias at entry</th><th></th></tr></thead><tbody>
  ${j.trades.map(t => `<tr><td><small>${escape(formatTimestamp(t.openedAt))}</small></td><td><strong>${escape(t.symbol)}</strong></td><td>${escape(t.direction)}</td><td>${number(t.lots, 2)}</td>
    <td>${number(t.entry, dp(t.symbol))}</td><td><small>${t.stop == null ? '—' : number(t.stop, dp(t.symbol))} / ${t.target == null ? '—' : number(t.target, dp(t.symbol))}</small></td>
    <td>${t.exit == null ? `<input type="number" step="any" placeholder="Exit" data-close-input="${escape(t.id)}" class="jr-exit"><button class="btn-secondary" type="button" data-close="${escape(t.id)}">Close</button>` : number(t.exit, dp(t.symbol))}</td>
    <td class="fx-num" data-dir="${Math.sign(t.pnl || 0)}">${t.pnl == null ? '—' : signed(t.pnl, 2)}</td>
    <td><small>${escape(t.biasAtEntry?.gold || '—')}${t.biasAtEntry?.pair ? ` · ${escape(t.biasAtEntry.pair)}` : ''}</small></td>
    <td><button class="btn-link" type="button" data-edit-notes="${escape(t.id)}" title="${escape(t.notes || '')}">Notes</button> <button class="btn-link" type="button" data-delete="${escape(t.id)}">Delete</button></td></tr>`).join('') || '<tr><td colspan="10"><small>No trades yet.</small></td></tr>'}
  </tbody></table></div>`;
}

async function journalCall(cmd, body) {
  const r = await runFeed('journal', [cmd], body);
  if (r.data) journal = r.data;
  set('tr-journal-content', journalHtml(journal, r.error ? r.note : ''));
}

function biasSnapshot(symbol) {
  const g = goldBias();
  const scores = allScores();
  const pair = scores ? pairScores(scores).find(p => p.pair === symbol) : null;
  return { gold: g?.label || null, goldNet: g?.net ?? null, pair: pair?.score != null ? `${symbol} ${signed(pair.score, 1)}` : null, at: new Date().toISOString() };
}

function sizerResult() {
  const v = id => $(id)?.value;
  const res = positionSize({ symbol: v('sz-symbol') || 'XAUUSD', account: Number(v('sz-account')), riskPct: Number(v('sz-risk')),
    entry: Number(v('sz-entry')), stop: Number(v('sz-stop')), quotePerUsd: Number(v('sz-quote')) || null });
  set('sz-result', res.error ? `<span class="fx-chip" data-state="error">${escape(res.error)}</span>`
    : `<div class="fx-hero"><span>Position size</span><strong>${number(res.lots, 2)} lots</strong><small>${res.units.toLocaleString()} units · risk $${number(res.riskUsd, 2)} · $${number(res.perLotAtStopUsd, 2)} per lot at the stop · contract ${res.contract.toLocaleString()} units/lot</small></div>`);
}

async function backtestHtml() {
  const r = await runFeed('alfred');
  const d = r.data;
  if (!d) return errorState(r.note || 'Backtest unavailable.', '#tr-refresh');
  if (!d.available) return `<div class="fx-hero"><span>Honest backtest</span><strong>Needs free FRED key</strong><small>${escape(d.notice)} <a href="${escape(d.keyUrl)}" target="_blank" rel="noopener noreferrer">Get a key</a></small></div>
    <p class="mc-meta">With the key, ALFRED vintages show what each release looked like when first published, so the backtest avoids look-ahead from later revisions. Current accuracy stats use revised data.</p>`;
  const v = await runFeed('alfred', ['PAYEMS']);
  const x = v.data;
  return x?.rows ? `<p class="mc-intro">ALFRED first-release vs revised values (payrolls). Mean absolute revision: ${number(x.meanAbsRevision, 1)}.</p>
    <div class="fx-table-wrap"><table class="fx-table"><thead><tr><th>Month</th><th>First release</th><th>Published</th><th>Latest</th></tr></thead><tbody>${x.rows.slice(-12).reverse().map(r => `<tr><td>${escape(r.date)}</td><td>${number(r.value, 0)}</td><td>${escape(r.realtime_start)}</td><td>${r.latest == null ? '—' : number(r.latest, 0)}</td></tr>`).join('')}</tbody></table></div>`
    : errorState(x?.error || v.note || 'ALFRED vintages unavailable.', '#tr-refresh');
}

export async function renderTrading() {
  await Promise.all([loadFx(), loadCross(), loadGoldLive()]);
  const scores = allScores();
  const cross = await loadCross();
  lastIdeas = tradeIdeas(goldBias(), scores ? pairScores(scores) : [], cross);
  set('tr-ideas-content', ideasHtml(lastIdeas));
  if (!$('sz-account')?.value) sizerDefaults();
  sizerResult();
  await journalCall('list');
  set('tr-backtest-content', await backtestHtml());
}

function sizerDefaults() {
  const s = (id, v) => { const el = $(id); if (el && !el.value) el.value = v; };
  s('sz-account', '10000'); s('sz-risk', '1');
}

export function initTrading() {
  $('tr-refresh')?.addEventListener('click', () => { void renderTrading(); });
  $('sz-form')?.addEventListener('input', sizerResult);
  document.addEventListener('click', async e => {
    const t = e.target.closest?.('[data-idea-size],[data-close],[data-delete],[data-edit-notes]');
    if (!t) return;
    if (t.dataset.ideaSize != null) {
      const i = lastIdeas[Number(t.dataset.ideaSize)];
      const s = (id, v) => { const el = $(id); if (el) el.value = v; };
      s('sz-symbol', i.symbol); s('sz-entry', i.levels.entry.toFixed(dp(i.symbol))); s('sz-stop', i.levels.stop.toFixed(dp(i.symbol)));
      sizerResult();
      window.quantraTerminal?.selectTab?.('trading', 'sizer');
    } else if (t.dataset.close) {
      const exit = document.querySelector(`[data-close-input="${CSS.escape(t.dataset.close)}"]`)?.value;
      if (exit) await journalCall('close', { id: t.dataset.close, exit: Number(exit) });
    } else if (t.dataset.delete) {
      if (confirm('Delete this trade from the journal?')) await journalCall('delete', { id: t.dataset.delete });
    } else if (t.dataset.editNotes) {
      const notes = prompt('Trade notes', t.title || '');
      if (notes != null) await journalCall('update', { id: t.dataset.editNotes, trade: { notes } });
    }
  });
  document.addEventListener('submit', async e => {
    if (e.target.id !== 'jr-form') return;
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    Object.keys(f).forEach(k => { if (f[k] === '') delete f[k]; });
    await journalCall('add', { trade: { ...f, biasAtEntry: biasSnapshot(String(f.symbol || '').toUpperCase()) } });
  });
}
