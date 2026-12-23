// @ts-nocheck
import { calendarState } from '../calendar/state';
import { $ } from '../../core/dom';
import { dateLabel, escape, formatTimestamp, number } from '../../core/format';
import { renderSourceStatus, sourceHealth } from '../../core/sources';
import { state, terminalInsights } from '../../core/state';
import { computeMacroCalculations, deltaLabel, scoreContribution, summary } from '../macro/calculations';
import { switchView } from '../../shell/navigation';
import { checkReleaseReminders, renderWatchlist } from '../workspace/workspace';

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
  const technical = terminalInsights.technical;
  const conflicts = [];
  if (calendarState.data?.stale) conflicts.push('The calendar schedule is cached after a failed refresh; release times may have changed.');
  if (calc.growthAvg * calc.inflAvg < 0) conflicts.push('Growth and inflation scores point in opposite directions.');
  if (technical?.higherTimeframes?.some(c => !c.unavailable && c.bias !== 'neutral' && technical.bias !== 'neutral' && c.bias !== technical.bias)) conflicts.push('Gold analysis conflicts with at least one higher-timeframe structure.');
  if (technical?.higherTimeframes?.some(c => c.unavailable)) conflicts.push('Some higher-timeframe gold context was unavailable during analysis.');
  if (health.length) conflicts.push(`${health.length} macro inputs need attention; inspect Data sources before interpreting the score.`);
  container.innerHTML = `<div class="briefing-context">${escape(new Intl.DateTimeFormat('en-US', {dateStyle:'medium',timeZone:'Asia/Phnom_Penh'}).format(new Date()))} · Macro cutoff ${escape(state.cutoff)}${state.simActive ? ' · SIMULATED growth / inflation' : ''}</div><div class="briefing-grid">
    <article><h3>What changed</h3>${contributors.map(i => { const s=DATA.series.find(s=>s.id===i.id);const r=s && summary(s);return `<p><strong>${escape(i.name)}</strong> · ${number(i.contribution,1)} score points${r?.last ? `<br><span class="accuracy-note">${escape(dateLabel(r.last[0]))} · ${r.delta === null || r.delta === undefined ? 'No prior comparison' : escape(deltaLabel(s,r.delta))}</span>` : ''}</p>`;}).join('') || '<p>No indicator contributions available.</p>'}</article>
    <article><h3>Upcoming releases · 7 days</h3>${upcoming.map(e=>`<p><strong>${escape(e.title)}</strong><br>${escape(formatTimestamp(e.date))} · ${escape(e.impact || 'Impact unspecified')}<br><span class="accuracy-note">Consensus ${escape(e.consensus || 'Unavailable')}</span></p>`).join('') || `<p>${calendarState.data?.error ? 'Calendar unavailable.' : calendarState.data ? 'No scheduled releases in the available feed for this window.' : 'Loading calendar…'}</p>`}</article>
    </div>${conflicts.length ? `<div class="briefing-alert"><strong>Signals to reconcile</strong><p>${conflicts.map(escape).join('<br>')}</p></div>` : `<p class="briefing-note accuracy-note">No explicit disagreement detected among the available rule-based signals.</p>`}`;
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
