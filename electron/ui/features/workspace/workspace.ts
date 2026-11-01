// @ts-nocheck
import { RELEASE_REMINDERS } from '../../core/config';
import { every } from '../../core/timers';
import { calendarState } from '../calendar/state';
import { $ } from '../../core/dom';
import { dateLabel, escape, fmt, formatTimestamp, number } from '../../core/format';
import { showToast } from '../../core/notifications';
import { sourceBadge } from '../../core/sources';
import { state, terminalInsights } from '../../core/state';
import { deltaLabel, summary } from '../macro/calculations';
import { switchView } from '../../shell/navigation';
import { INTERVALS_MS } from '../../core/config';

let workspaceData = null;

let pendingJournalSnapshot = '';

let workspaceSnapshots = [];

const remindedReleases = new Set();

async function workspaceRequest(payload?) {
  const result = window.electronAPI
    ? await (payload ? window.electronAPI.saveWorkspace(payload) : window.electronAPI.getWorkspace())
    : payload ? await (await fetch('/api/workspace', { method:'POST',headers:{'Content-Type':'application/json','X-Macro-Token':(await (await fetch('/api/status')).json()).csrf},body:JSON.stringify(payload) })).json()
    : await (await fetch('/api/workspace')).json();
  if (result.error) throw new Error(result.error);
  return result;
}

function renderWatchlist() {
  const container = $('watchlist-content');
  if (!container) return;
  if (!workspaceData) { container.textContent = 'Loading your saved watchlist…'; return; }
  const preferences = workspaceData.preferences;
  const rows = preferences.indicators.map(id => DATA.series.find(s => s.id === id)).filter(Boolean);
  const gold = terminalInsights.gold;
  container.innerHTML = `<div class="watchlist-grid">${rows.map(s => { const r=summary(s); return `<button class="watchlist-card" data-watch-indicator="${escape(s.id)}"><span>${escape(s.name)}</span><strong>${r.last ? escape(fmt(s,r.last[1])) : '—'}</strong><small>${r.last ? escape(dateLabel(r.last[0])) : 'No data at cutoff'} · ${r.delta === null || r.delta === undefined ? 'No comparison' : escape(deltaLabel(s,r.delta))}</small>${sourceBadge(s)}</button>`; }).join('')}<button class="watchlist-card" id="watch-gold"><span>Gold · XAU/USD</span><strong>${gold && gold.timeframe === preferences.goldTimeframe ? number(gold.candles.at(-1)?.close) : 'Open chart'}</strong><small>Saved timeframe ${escape(preferences.goldTimeframe)} · indicative USD / oz</small><span class="source-status">${gold && gold.timeframe === preferences.goldTimeframe ? gold.stale ? 'Stale feed' : 'Latest received candle' : 'Chart opens on saved timeframe'}</span></button></div><p class="accuracy-note">Macro readings follow cutoff ${escape(state.cutoff)}. Gold uses the connected feed. Release reminders: ${preferences.releaseAlertMinutes ? `${preferences.releaseAlertMinutes} minutes before high-impact releases while the app is open` : 'off'}.</p><button id="configure-watchlist" class="btn-secondary">Manage watchlist & journal</button>`;
  container.querySelectorAll('[data-watch-indicator]').forEach(button => button.addEventListener('click', () => { state.selected=button.dataset.watchIndicator; switchView('observatory'); }));
  $('watch-gold').addEventListener('click', () => { if ($('ta-timeframe').value !== preferences.goldTimeframe) { $('ta-timeframe').value=preferences.goldTimeframe; $('ta-timeframe').dispatchEvent(new Event('change')); } switchView('technical'); });
  $('configure-watchlist').addEventListener('click', () => switchView('workspace'));
}

function checkReleaseReminders() {
  const minutes=workspaceData?.preferences.releaseAlertMinutes;
  if (!minutes || !calendarState.data?.events || calendarState.data.stale || calendarState.data.error) return;
  if (Date.now()-Date.parse(calendarState.data.fetchedAt) > 60*60000) return;
  for (const event of calendarState.data.events) {
    const remaining=Date.parse(event.date)-Date.now();
    if (!event.timeKnown || event.impact !== 'High' || remaining<=0 || remaining>minutes*60000 || remindedReleases.has(event.id)) continue;
    remindedReleases.add(event.id);
    showToast(`${event.title} · in ${Math.ceil(remaining/60000)} minutes`, 'info', 'Release reminder');
    try { localStorage.setItem(RELEASE_REMINDERS.storageKey,JSON.stringify([...remindedReleases].slice(-RELEASE_REMINDERS.maxItems))); } catch {}
  }
}

async function loadWorkspace() {
  try { workspaceData=await workspaceRequest(); renderWatchlist(); checkReleaseReminders(); }
  catch (error) { $('watchlist-content').textContent=`Watchlist unavailable: ${error.message}`; }
}

const datetimeInput = iso => {
  const date = iso ? new Date(iso) : new Date();
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,23);
};

async function renderWorkspace() {
  const container=$('workspace-content');
  container.textContent='Loading saved preferences and paper trades…';
  try {
    workspaceData=await workspaceRequest();
    const analytics=window.electronAPI ? await window.electronAPI.getAnalytics() : await (await fetch('/api/analytics')).json();
    workspaceSnapshots=analytics.error ? [] : analytics.technical.events;
    const preferences=workspaceData.preferences;
    container.innerHTML=`<section class="workspace-section"><h3>Saved watchlist</h3><form id="watchlist-form"><fieldset class="watchlist-picker"><legend>Macro indicators</legend>${DATA.series.map(s=>`<label><input type="checkbox" name="watchIndicator" value="${escape(s.id)}" ${preferences.indicators.includes(s.id) ? 'checked' : ''}>${escape(s.name)}</label>`).join('')}</fieldset><div class="workspace-fields"><label>Gold chart timeframe<select id="workspace-gold-timeframe">${['5m','15m','1h','4h','1d'].map(tf=>`<option value="${tf}" ${tf===preferences.goldTimeframe ? 'selected' : ''}>${tf}</option>`).join('')}</select></label><label>High-impact release reminders<select id="workspace-release-alert">${[0,5,15,30,60].map(minutes=>`<option value="${minutes}" ${minutes===preferences.releaseAlertMinutes ? 'selected' : ''}>${minutes ? `${minutes} minutes before` : 'Off'}</option>`).join('')}</select></label></div><p class="accuracy-note">Reminders appear inside the app while it is open, using the available calendar schedule. They pause when the schedule is stale. No background notification service is enabled.</p><button class="btn-secondary" type="submit">Save preferences</button><p id="watchlist-save-status" role="status"></p></form></section>
    <section class="workspace-section"><h3>New paper trade · XAU/USD</h3><p class="accuracy-note">Record a simulated decision and its outcome. Quantity is in troy ounces; prices are USD per ounce. Enter execution prices including spread/slippage, then add only costs not already reflected in those prices.</p><form id="journal-open-form"><div class="workspace-fields"><label>Direction<select id="journal-side"><option value="long">Long</option><option value="short">Short</option></select></label><label>Entry time<input id="journal-opened" type="datetime-local" step="0.001" value="${datetimeInput()}" required></label><label>Entry · USD / oz<input id="journal-entry" type="number" min="0.000001" step="any" required></label><label>Quantity · oz<input id="journal-quantity" type="number" min="0.000001" step="any" value="1" required></label><label class="workspace-wide">Decision snapshot<select id="journal-snapshot"><option value="">Manual decision · no linked analysis</option>${workspaceSnapshots.map(r=>`<option value="${escape(r.id)}" ${pendingJournalSnapshot===r.id ? 'selected' : ''}>${escape(formatTimestamp(r.analyzedAt))} · ${escape(r.timeframe)} · ${escape(r.bias)}</option>`).join('')}</select></label><label class="workspace-wide">Reason for entry<textarea id="journal-notes" maxlength="2000" required placeholder="Setup, evidence, and what would invalidate it"></textarea></label></div>${analytics.error ? '<p class="accuracy-note">Saved analysis snapshots are unavailable. You can record a manual decision.</p>' : ''}<button type="submit" class="btn-secondary">Record paper entry</button><p id="journal-open-status" role="status"></p></form></section>
    <section class="workspace-section"><div class="workspace-section-heading"><h3>Paper-trading journal</h3><button id="journal-export" class="btn-secondary">Export CSV</button></div><div class="analytics-summary"><article><span>Open paper trades</span><strong>${workspaceData.summary.open}</strong></article><article><span>Closed paper trades</span><strong>${workspaceData.summary.closed}</strong></article><article><span>Recorded net result</span><strong>${number(workspaceData.summary.netPnl)} USD</strong><small>Closed manual entries only</small></article></div><div id="journal-trades"></div></section>`;
    renderJournalTrades();
    $('watchlist-form').addEventListener('submit',async event=>{
      event.preventDefault();const button=event.currentTarget.querySelector('button');button.disabled=true;
      try { workspaceData=await workspaceRequest({action:'preferences',indicators:[...container.querySelectorAll('input[name="watchIndicator"]:checked')].map(input=>input.value),goldTimeframe:$('workspace-gold-timeframe').value,releaseAlertMinutes:Number($('workspace-release-alert').value)});renderWatchlist();checkReleaseReminders();$('watchlist-save-status').textContent='Preferences saved.'; }
      catch(error){$('watchlist-save-status').textContent=error.message;}finally{button.disabled=false;}
    });
    $('journal-open-form').addEventListener('submit',async event=>{
      event.preventDefault();const button=event.currentTarget.querySelector('button');button.disabled=true;
      try { workspaceData=await workspaceRequest({action:'open',side:$('journal-side').value,openedAt:new Date($('journal-opened').value).toISOString(),entry:Number($('journal-entry').value),quantity:Number($('journal-quantity').value),snapshotId:$('journal-snapshot').value,notes:$('journal-notes').value});pendingJournalSnapshot='';await renderWorkspace();$('journal-open-status').textContent='Paper entry saved.'; }
      catch(error){$('journal-open-status').textContent=error.message;}finally{button.disabled=false;}
    });
    $('journal-export').addEventListener('click',exportJournal);
    renderWatchlist();
  } catch(error){container.textContent=`Workspace unavailable: ${error.message}`;}
}

function renderJournalTrades() {
  const container=$('journal-trades');
  if (!workspaceData.trades.length){container.innerHTML='<p>No paper trades yet. Record an entry above to begin.</p>';return;}
  container.innerHTML=workspaceData.trades.map(trade=>`<article class="journal-trade"><div class="workspace-section-heading"><h4>${escape(trade.side.toUpperCase())} XAU/USD · ${escape(trade.status)}</h4><strong>${trade.status==='closed' ? `${number(trade.netPnl)} USD net` : 'Awaiting recorded exit'}</strong></div><p>Entry ${number(trade.entry)} USD / oz · ${number(trade.quantity,4)} oz · ${escape(formatTimestamp(trade.openedAt))}</p><p>${escape(trade.notes)}</p><p class="accuracy-note">${trade.snapshot ? `Analysis ${escape(formatTimestamp(trade.snapshot.analyzedAt))} · ${escape(trade.snapshot.timeframe)} · ${escape(trade.snapshot.bias)} · candle snapshot through ${escape(trade.snapshot.asOf)}` : 'Manual decision · no linked analysis'}</p>${trade.status==='closed' ? `<p>Exit ${number(trade.exit)} USD / oz · ${escape(formatTimestamp(trade.closedAt))}<br>Gross ${number(trade.grossPnl)} USD − extra costs ${number(trade.costs)} USD = net ${number(trade.netPnl)} USD</p><p>${escape(trade.closeNotes || '')}</p>` : `<details><summary>Record paper exit</summary><form class="journal-close-form" data-trade-id="${escape(trade.id)}"><div class="workspace-fields"><label>Exit · USD / oz<input name="exit" type="number" min="0.000001" step="any" required></label><label>Exit time<input name="closedAt" type="datetime-local" step="0.001" value="${datetimeInput()}" required></label><label>Total extra costs · USD<input name="costs" type="number" min="0" step="any" value="0" required></label><label class="workspace-wide">Exit notes<textarea name="closeNotes" maxlength="2000"></textarea></label></div><button class="btn-secondary" type="submit">Save paper exit</button><p class="journal-close-status" role="status"></p></form></details>`}</article>`).join('');
  container.querySelectorAll('.journal-close-form').forEach(form=>form.addEventListener('submit',async event=>{
    event.preventDefault();const button=form.querySelector('button');button.disabled=true;
    try {workspaceData=await workspaceRequest({action:'close',tradeId:form.dataset.tradeId,exit:Number(form.elements.exit.value),closedAt:new Date(form.elements.closedAt.value).toISOString(),costs:Number(form.elements.costs.value),closeNotes:form.elements.closeNotes.value});await renderWorkspace();}
    catch(error){form.querySelector('.journal-close-status').textContent=error.message;}finally{button.disabled=false;}
  }));
}

function exportJournal() {
  const keys=['id','symbol','side','status','openedAt','entry','quantity','closedAt','exit','costs','grossPnl','netPnl','notes','closeNotes'];
  const cell=value=> {
    let text=String(value ?? '');
    if (typeof value==='string' && /^[\s]*[=+\-@]/.test(text)) text="'"+text;
    return `"${text.replace(/"/g,'""')}"`;
  };
  const rows=[keys.concat('snapshotId'),...workspaceData.trades.map(trade=>keys.map(key=>trade[key]).concat(trade.snapshot?.id || ''))];
  const url=URL.createObjectURL(new Blob([rows.map(row=>row.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
  const link=document.createElement('a');link.href=url;link.download='quantra-paper-journal.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function initWorkspace() {
  try { JSON.parse(localStorage.getItem(RELEASE_REMINDERS.storageKey) || '[]').forEach(id => remindedReleases.add(id)); } catch {}
    $('refresh-workspace').addEventListener('click', renderWorkspace);
    $('ta-journal').addEventListener('click', () => { pendingJournalSnapshot=terminalInsights.technical?.snapshotId || ''; switchView('workspace'); });
  every(checkReleaseReminders, INTERVALS_MS.releaseReminders);
}

export { checkReleaseReminders, initWorkspace, loadWorkspace, renderWatchlist, renderWorkspace };
