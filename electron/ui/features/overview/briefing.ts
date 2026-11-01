// @ts-nocheck
import { calendarState } from '../calendar/state';
import { $ } from '../../core/dom';
import { dateLabel, escape, formatTimestamp, number } from '../../core/format';
import { renderSourceStatus, sourceHealth } from '../../core/sources';
import { state, terminalInsights } from '../../core/state';
import { computeMacroCalculations, deltaLabel, scoreContribution, summary } from '../macro/calculations';
import { switchView } from '../../shell/navigation';
import { liveGoldBias } from '../gold/live';
import { checkReleaseReminders, renderWatchlist } from '../workspace/workspace';

function goldLiveLine() {
  const g = liveGoldBias();
  if (g.bias === 'unavailable') return `<p class="accuracy-note">Gold bias v2: ${escape(g.desc)}</p>`;
  return `<p><span class="kpi-pill ${g.pill}">${escape(g.label)}</span> <strong>Gold bias v2</strong> for ${escape(g.month || '')} · ${escape(g.ruleLabel || '')}<br><span class="accuracy-note">${escape(g.reason)}</span></p>`;
}

function renderDailyBriefing() {
  const container = $('daily-briefing-content');
  if (!container) return;
  const calc = computeMacroCalculations();
  const now = Date.now();
  const events = (calendarState.data?.events || []).filter(e => e.timeKnown && Date.parse(e.date) > now && Date.parse(e.date) <= now + 7 * 86400000).sort((a,b) => Date.parse(a.date) - Date.parse(b.date));
  const high = events.filter(e => /high/i.test(e.impact || ''));
  const upcoming = (high.length ? high : events).slice(0, 3);
  const contributors = calc.indicators.map(i => ({ ...i, contribution: scoreContribution(calc,i) })).sort((a,b) => Math.abs(b.contribution) - Math.abs(a.contribution)).slice(0,3);
  const health = DATA.series.filter(s => sourceHealth(s).state === 'warning');
  const gold = terminalInsights.gold;
  const technical = terminalInsights.technical;
  const goldAge = gold ? Date.now() - Date.parse(gold.fetchedAt) : Infinity;
  const goldCurrent = gold && !gold.stale && goldAge >= 0 && goldAge < 2 * 60000;
  const techCurrent = technical && goldCurrent && technical.timeframe === gold.timeframe && technical.asOf === gold.closedCandles?.at(-1)?.time;
  const conflicts = [];
  if (calendarState.data?.stale) conflicts.push('The calendar schedule is cached after a failed refresh; release times may have changed.');
  if (calc.growthAvg * calc.inflAvg < 0) conflicts.push('Growth and inflation scores point in opposite directions.');
  if (technical?.higherTimeframes?.some(c => !c.unavailable && c.bias !== 'neutral' && technical.bias !== 'neutral' && c.bias !== technical.bias)) conflicts.push('Gold analysis conflicts with at least one higher-timeframe structure.');
  if (technical?.higherTimeframes?.some(c => c.unavailable)) conflicts.push('Some higher-timeframe gold context was unavailable during analysis.');
  if (health.length) conflicts.push(`${health.length} macro inputs need attention; inspect Data sources before interpreting the score.`);
  container.innerHTML = `<div class="briefing-context">${escape(new Intl.DateTimeFormat('en-US', {dateStyle:'medium',timeZone:'Asia/Phnom_Penh'}).format(new Date()))} · Macro cutoff ${escape(state.cutoff)}${state.simActive ? ' · SIMULATED growth / inflation' : ''} · Calculated from available data</div><div class="briefing-grid">
    <article><h3>Macro direction</h3><p><strong>${escape(calc.regimeName)}</strong></p><p>${calc.indicators.length ? `${escape(calc.stance)} · USD score ${number(calc.netScore,1)} / 100` : 'Insufficient macro observations at this cutoff.'}</p><p class="accuracy-note">${calc.indicators.length} scored inputs at this cutoff. Rule-based score; directional market performance has not been measured.</p></article>
    <article><h3>What changed</h3>${contributors.map(i => { const s=DATA.series.find(s=>s.id===i.id);const r=s && summary(s);return `<p><strong>${escape(i.name)}</strong> · ${number(i.contribution,1)} score points${r?.last ? `<br><span class="accuracy-note">${escape(dateLabel(r.last[0]))} · ${r.delta === null || r.delta === undefined ? 'No prior comparison' : escape(deltaLabel(s,r.delta))}</span>` : ''}</p>`;}).join('') || '<p>No indicator contributions available.</p>'}</article>
    <article><h3>Upcoming releases · 7 days</h3>${upcoming.map(e=>`<p><strong>${escape(e.title)}</strong><br>${escape(formatTimestamp(e.date))} · ${escape(e.impact || 'Impact unspecified')}<br><span class="accuracy-note">Consensus ${escape(e.consensus || 'Unavailable')}</span></p>`).join('') || `<p>${calendarState.data?.error ? 'Calendar unavailable.' : calendarState.data ? 'No scheduled releases in the available feed for this window.' : 'Loading calendar…'}</p>`}</article>
    <article><h3>Gold context</h3>${goldLiveLine()}<p>${gold ? `${escape(gold.timeframe)} gold feed · ${goldCurrent ? 'recently received' : 'stale / unavailable'}` : (terminalInsights.goldError ? escape(terminalInsights.goldError) : 'Gold feed loading…')}</p><p>${technical ? `${escape(technical.bias.toUpperCase())} gold analysis · ${escape(technical.timeframe)} · ${techCurrent ? 'matches latest closed candle' : 'earlier candle snapshot'}<br><span class="accuracy-note">Analyzed ${escape(formatTimestamp(technical.analyzedAt))}</span>` : 'Gold analysis starts when you click Analyze & mark POI.'}</p><p class="accuracy-note">Gold bias v2 is the app's live gold call (long or cash). XAU/USD relative value also shows observed US macro drivers. Macro readings and chart analysis can cover different periods.</p></article>
    </div>${conflicts.length ? `<div class="briefing-alert"><strong>Signals to reconcile</strong><p>${conflicts.map(escape).join('<br>')}</p></div>` : `<p class="briefing-note accuracy-note">No explicit disagreement detected among the available rule-based signals. This does not establish predictive confidence.</p>`}`;
  const actions = $('briefing-actions');
  if (actions) {
    actions.innerHTML = '<button class="btn-secondary" data-open-view="calendar">View calendar</button><button class="btn-secondary" data-open-view="technical">Open gold chart</button><button class="btn-secondary" data-open-view="accuracy">Review accuracy</button>';
    actions.querySelectorAll('[data-open-view]').forEach(button => button.addEventListener('click', () => switchView(button.dataset.openView)));
  }
  renderSourceStatus();
  renderWatchlist();
  checkReleaseReminders();
}

export { renderDailyBriefing };
