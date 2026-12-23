import { renderAccuracy } from './accuracy';
import { fetchCalendar } from './feed';
import { eventKind } from './event-day';
import { currencyFilterChoices, currencyFlag, currencyMark } from './flags';
import { eventInPeriod, formatLiveCountdown, matchesCurrency, nextHighImpact, phnomPenhStamp, postReleaseGold } from './filters';
import { getSavedEventResearch, hasSavedEventResearch, updateResearchCell } from './research';
import { activeEventResearch, calendarState, eventResearchCache } from './state';
import { calendarSurprise } from './surprise';
import { $ } from '../../core/dom';
import { escape, formatTimestamp } from '../../core/format';
import { showToast } from '../../core/notifications';
import { state } from '../../core/state';
import { every } from '../../core/timers';
import { apiJson } from '../../data/api';
import { switchView } from '../../shell/navigation';

function renderCalendarSummary(events: any[] | null, nowMs = Date.now()) {
  const total = $('cal-stat-total');
  if (!total) return;
  const released = (ev: any) => ev.timeKnown && new Date(ev.date).getTime() <= nowMs && String(ev.actual ?? '').trim() !== '';
  total.textContent = events ? String(events.length) : '—';
  $('cal-stat-impact').textContent = events ? String(events.filter(ev => ev.impact === 'High').length) : '—';
  $('cal-stat-released').textContent = events ? String(events.filter(released).length) : '—';
  const next = events?.filter(ev => ev.timeKnown && new Date(ev.date).getTime() > nowMs)
    .sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime())[0];
  $('cal-stat-next').textContent = next
    ? new Date(next.date).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })
    : '—';
  $('cal-stat-next-label').textContent = next
    ? `${new Date(next.date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} · ${next.title}`
    : events ? 'No upcoming releases in this selection' : 'Calendar unavailable';
}

async function renderCalendar(refresh = false) {
  const tbody = $('calendar-rows');
  if (!tbody) return false;

  let refreshed = true;
  if (refresh || !calendarState.data) {
    if (!calendarState.data) tbody.innerHTML = '<tr><td colspan="11" style="text-align: center; color: var(--text-muted); padding: var(--sp-6);"><i data-lucide="refresh-cw" class="spin" style="width: 14px; height: 14px; vertical-align: middle; margin-right: var(--sp-2);"></i> Fetching economic calendar...</td></tr>';
    if (typeof lucide !== 'undefined') {
      try { lucide.createIcons({ root: tbody }); } catch(e) {}
    }

    refreshed = await fetchCalendar();
  }
  if (!$('accuracy-form')?.contains?.(document.activeElement)) renderAccuracy();

  if (calendarState.data.error) {
    renderCalendarSummary(null);
    tbody.innerHTML = `<tr><td colspan="11" style="text-align: center; color: var(--bearish); padding: var(--sp-6);">Error: ${escape(calendarState.data.error)}</td></tr>`;
    return false;
  }
  // Keep the analysis controls stable while an explicit research request is running.
  if (activeEventResearch.size) {
    calendarState.renderPending = true;
    return refreshed;
  }
  calendarState.renderPending = false;

  let events = calendarState.data.events || [];
  let fallbackNotice = '';

  // Filter by period and release status.
  const now = new Date();
  const nowMs = now.getTime();
  const todayET = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(now);

  // Upcoming only is optional; the default view keeps released values visible.
  if (state.calUpcomingOnly) {
    events = events.filter((ev: any) => {
      if (ev.timeKnown) {
        return new Date(ev.date).getTime() > nowMs;
      }
      const evDateET = ev.dateET || ev.date.slice(0, 10);
      return evDateET >= todayET;
    });
  }
  if (state.calReleasedOnly) {
    events = events.filter((ev: any) => ev.timeKnown
      && new Date(ev.date).getTime() <= nowMs
      && String(ev.actual ?? '').trim() !== '');
  }

  // Filter by Impact
  if (state.calImpact === 'high') {
    events = events.filter((ev: any) => ev.impact === 'High');
  } else if (state.calImpact === 'med-high') {
    events = events.filter((ev: any) => ev.impact === 'High' || ev.impact === 'Medium');
  } else if (state.calImpact === 'low') {
    events = events.filter((ev: any) => ev.impact === 'Low');
  }

  if (state.calCurrency && state.calCurrency !== 'all') {
    events = events.filter((ev: any) => matchesCurrency(ev, state.calCurrency));
  }

  // Filter by Search Query
  const q = state.calSearch.trim().toLowerCase();
  if (q) {
    events = events.filter((ev: any) => ev.title.toLowerCase().includes(q) || ev.impact.toLowerCase().includes(q) || String(ev.currency || '').toLowerCase().includes(q));
  }

  const matchingEvents = events;
  const coverageStart = calendarState.data.coverageStart;
  const coverageEnd = calendarState.data.coverageEnd;
  if (state.calPeriod === 'today') {
    const todayEvents = events.filter((ev: any) => eventInPeriod(ev, 'today', nowMs, coverageStart, coverageEnd));
    const noExtraFilters = !state.calSearch.trim() && !state.calUpcomingOnly && !state.calReleasedOnly && (!state.calCurrency || state.calCurrency === 'all');
    if (!todayEvents.length && noExtraFilters && matchingEvents.length) {
      events = matchingEvents;
      fallbackNotice = 'No matching releases today — showing this week instead.';
    } else {
      events = todayEvents;
    }
  } else if (state.calPeriod === 'tomorrow' || state.calPeriod === 'week') {
    events = events.filter((ev: any) => eventInPeriod(ev, state.calPeriod, nowMs, coverageStart, coverageEnd));
  }

  renderNextHighBanner(nowMs);

  const fallbackEl = $('calendar-fallback-banner');
  if (fallbackEl) {
    if (fallbackNotice) {
      const nextHigh = events.find((ev: any) => ev.impact === 'High' && ev.timeKnown && new Date(ev.date).getTime() > nowMs);
      fallbackEl.innerHTML = `<span>${escape(fallbackNotice)}</span>${nextHigh ? `<button type="button" class="news-filter-btn" id="cal-jump-next-high">Next High-Impact: ${escape(nextHigh.title)}</button>` : ''}`;
      const jumpBtn = $('cal-jump-next-high');
      if (jumpBtn && nextHigh) {
        jumpBtn.addEventListener('click', () => {
          const row = tbody.querySelector(`tr[data-event-id="${nextHigh.id}"]`);
          row?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        });
      }
    } else {
      fallbackEl.innerHTML = '';
    }
  }

  renderCalendarSummary(events, nowMs);

  if (!events.length) {
    tbody.innerHTML = '<tr><td colspan="11" style="text-align: center; color: var(--text-muted); padding: var(--sp-6);">No scheduled events matching current filters.</td></tr>';
    return refreshed;
  }

  // Identify simultaneous release bundles (same exact release timestamp).
  const bundleCounts = new Map<string, number>();
  for (const ev of events) {
    if (ev.timeKnown && ev.date) {
      bundleCounts.set(ev.date, (bundleCounts.get(ev.date) || 0) + 1);
    }
  }
  const seenBundleStart = new Set<string>();

  const html = events.map((ev: any) => {
    const d = new Date(ev.date);
    const actual = String(ev.actual ?? '').trim();
    const actualSourceUrl = ev.actualSourceUrl || ev.sourceUrl || '';
    const actualTitle = `${ev.actualSource || calendarState.data.source || 'Calendar provider'}${ev.actualFetchedAt ? ` · received ${formatTimestamp(ev.actualFetchedAt)}` : ''}`;
    const actualContent = actual && /^https:\/\//i.test(actualSourceUrl)
      ? `<a href="${escape(actualSourceUrl)}" target="_blank" rel="noopener noreferrer" title="${escape(actualTitle)}">${escape(actual)}</a>`
      : escape(actual);
    const day = d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
    const timeLocal = ev.timeKnown ? d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' }) : 'Tentative';
    let countdown = '';
    if (ev.timeKnown) {
      const diffMs = d.getTime() - nowMs;
      if (diffMs > 0) {
        const diffMins = Math.floor(diffMs / 60000);
        if (diffMins < 60) {
          countdown = `<span class="cal-countdown-soon">in ${diffMins}m</span>`;
        } else if (diffMins < 1440) {
          const diffHours = Math.floor(diffMins / 60);
          countdown = `<span class="cal-countdown-later">in ${diffHours}h</span>`;
        }
      } else {
        countdown = `<span class="cal-countdown-released">${actual ? 'Released' : 'Scheduled time passed'}</span>`;
      }
    }
    const impactClass = ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low';
    const isPast = ev.timeKnown ? (d.getTime() <= nowMs) : (ev.dateET ? ev.dateET < todayET : false);
    const bundleSize = ev.timeKnown && ev.date ? (bundleCounts.get(ev.date) || 0) : 0;
    const isBundled = bundleSize >= 2;
    const isBundleStart = isBundled && !seenBundleStart.has(ev.date);
    if (isBundleStart) seenBundleStart.add(ev.date);
    const rowClasses = ['cal-row', isBundled ? 'is-bundled' : '', isBundleStart ? 'is-bundle-start' : ''].filter(Boolean).join(' ');

    return `
      <tr class="${rowClasses}" data-event-id="${escape(ev.id)}">
        <td class="cal-cell-datetime">
          <div class="cal-date-label">${day}</div>
          <div class="cal-time-sub">
            <span>${timeLocal}</span>
            ${countdown}
          </div>
        </td>
        <td class="cal-cell-event">
          <a href="${escape(ev.sourceUrl)}" target="_blank" class="cal-event-title">${escape(ev.title)}</a>
          ${ev.currency === 'USD' && ev.impact === 'High' && eventKind(ev.title) ? `<button type="button" class="ed-open" data-event-day="${escape(ev.id)}">Event-day view</button>` : ''}
          <div class="cal-event-meta">
            ${currencyMark(ev.currency || 'USD')}
            ${isBundled ? `<span class="cal-bundle-tag" title="Same-timestamp release bundle (${bundleSize} events) — predicting forecasts linked releases jointly with one composite Gold call">Bundle · ${bundleSize}</span>` : ''}
          </div>
          ${postReleaseGold(calendarState.tape?.events?.[ev.id]) ? `<div class="cal-tape-move">${escape(postReleaseGold(calendarState.tape.events[ev.id]))}</div>` : ''}
        </td>
        <td class="cal-cell-impact"><span class="${impactClass}">${escape(ev.impact)}</span></td>
        <td class="cal-cell-mono cal-cell-prev">${escape(ev.previous || '—')}</td>
        <td class="cal-cell-mono cal-cell-forecast">${escape(ev.consensus || '—')}</td>
        <td class="cal-cell-mono" title="${escape(actual ? actualTitle : isPast ? 'The scheduled time has passed; a released value has not been received from the source.' : 'Awaiting the scheduled release.')}">${actualContent || (isPast ? 'Pending' : '—')}</td>
        <td class="cal-cell-mono">${escape(calendarSurprise(ev.actual,ev.consensus))}</td>
        <td id="pred-cell-${ev.id}" class="cal-cell-pred">
          <span class="cal-empty-dash">—</span>
        </td>
        <td id="status-cell-${ev.id}" class="cal-cell-status" title="Awaiting a clear post-release AI prediction outcome."></td>
        <td id="gold-cell-${ev.id}" class="cal-cell-gold">
          <span class="cal-empty-dash">—</span>
        </td>
        <td id="research-cell-${ev.id}" class="cal-cell-action" style="text-align: right;">
          ${ev.currency === 'USD' ? `<button class="cal-action-btn ${isPast ? 'cal-action-why' : 'cal-action-predict'}" onclick="window.analyzeEvent('${ev.id}')" title="${isPast ? 'Run post-release review comparing forecast against the released outcome' : isBundled ? `Predict ${bundleSize}-event release bundle jointly` : 'Analyze release with Intelligent Engine'}">
            <i data-lucide="${isPast ? 'help-circle' : isBundled ? 'layers' : 'sparkles'}"></i>
            <span>${isPast ? 'Review' : isBundled ? 'Predict' : 'Predict'}</span>
          </button>` : '<span class="cal-empty-dash" title="Research is available for USD releases.">—</span>'}
        </td>
      </tr>
    `;
  }).join('');

  tbody.innerHTML = html;

  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: tbody }); } catch(e) {}
  }

  // Check cached event research
  events.forEach(async (ev: any) => {
    if (eventResearchCache.has(ev.id)) {
      updateResearchCell(ev.id, eventResearchCache.get(ev.id), false);
      return;
    }
    try {
      const saved = await getSavedEventResearch(ev.id);
      if (!activeEventResearch.has(ev.id) && !eventResearchCache.has(ev.id) && hasSavedEventResearch(saved)) {
        updateResearchCell(ev.id, saved, false);
      }
    } catch {}
  });
  void fillReleaseTape();
  return refreshed;
}

function renderNextHighBanner(nowMs = Date.now()) {
  const root = $('cal-next-high');
  if (!root) return;
  const ev = nextHighImpact(calendarState.data?.events, nowMs);
  if (!ev) {
    root.hidden = true;
    root.innerHTML = '';
    return;
  }
  root.hidden = false;
  root.innerHTML = `<div><span class="calendar-stat-label">Next high impact</span><strong>${currencyMark(ev.currency || '')} ${escape(ev.title)}</strong><small>${escape(phnomPenhStamp(ev.date, ev.timeKnown))}</small></div><div class="cal-next-high-count">${escape(formatLiveCountdown(Date.parse(ev.date) - nowMs))}</div>`;
}

async function fillReleaseTape() {
  try {
    const result = await apiJson('/api/release-tape');
    if (result?.events) calendarState.tape = result;
  } catch {
    return;
  }
  for (const [id, row] of Object.entries(calendarState.tape?.events || {})) {
    const cell = document.querySelector(`tr[data-event-id="${id}"] .cal-cell-event`);
    const label = postReleaseGold(row);
    if (!cell || !label || cell.querySelector('.cal-tape-move')) continue;
    cell.insertAdjacentHTML('beforeend', `<div class="cal-tape-move">${escape(label)}</div>`);
  }
}

function initCalendarControls() {
    // Economic Calendar Filters
    document.querySelectorAll('#cal-period-filters button').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#cal-period-filters button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.calPeriod = (btn as any).dataset.period;
        renderCalendar();
      });
    });
  
    const impactSelect = $('cal-impact-select') as HTMLSelectElement | null;
    if (impactSelect) {
      impactSelect.addEventListener('change', () => {
        state.calImpact = impactSelect.value;
        renderCalendar();
      });
    }

    const currencySelect = $('cal-currency-select') as HTMLSelectElement | null;
    const currencyButton = $('cal-currency-button');
    const currencyMenu = $('cal-currency-menu');
    const currencyFlagSlot = $('cal-currency-flag');
    const currencyLabel = $('cal-currency-label');
    const paintCurrencyFilter = (value: string) => {
      if (currencyFlagSlot) currencyFlagSlot.innerHTML = value === 'all' ? '' : currencyFlag(value);
      if (currencyLabel) currencyLabel.textContent = value === 'all' ? 'All currencies' : value;
    };
    const closeCurrencyMenu = () => {
      if (!currencyMenu || !currencyButton) return;
      currencyMenu.hidden = true;
      currencyButton.setAttribute('aria-expanded', 'false');
    };
    if (currencyMenu) {
      currencyMenu.innerHTML = currencyFilterChoices().map(choice => `
        <button type="button" class="cal-currency-option" role="option" data-currency="${escape(choice.value)}" aria-selected="${choice.value === (state.calCurrency || 'all')}">
          ${choice.value === 'all' ? '' : currencyFlag(choice.value)}
          <span>${escape(choice.label)}</span>
        </button>`).join('');
    }
    paintCurrencyFilter(state.calCurrency || 'all');
    if (currencySelect) {
      currencySelect.addEventListener('change', () => {
        state.calCurrency = currencySelect.value;
        paintCurrencyFilter(currencySelect.value);
        currencyMenu?.querySelectorAll('[data-currency]').forEach((option: Element) => {
          const item = option as HTMLElement;
          item.setAttribute('aria-selected', item.dataset.currency === currencySelect.value ? 'true' : 'false');
        });
        renderCalendar();
      });
    }
    currencyButton?.addEventListener('click', () => {
      if (!currencyMenu || !currencyButton) return;
      const open = currencyMenu.hidden;
      currencyMenu.hidden = !open;
      currencyButton.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    currencyMenu?.addEventListener('click', (event: any) => {
      const option = (event.target as HTMLElement).closest('[data-currency]') as HTMLElement | null;
      if (!option || !currencySelect) return;
      currencySelect.value = option.dataset.currency || 'all';
      currencySelect.dispatchEvent(new Event('change'));
      closeCurrencyMenu();
    });
    document.addEventListener('click', (event: any) => {
      if (!(event.target as HTMLElement).closest('.cal-currency-control')) closeCurrencyMenu();
    });
    document.addEventListener('keydown', (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeCurrencyMenu();
    });
    every(() => renderNextHighBanner(), 1000);
  
    const upcomingToggle = $('cal-upcoming-only') as HTMLInputElement | null;
    const releasedToggle = $('cal-released-only') as HTMLInputElement | null;
    if (upcomingToggle) {
      upcomingToggle.addEventListener('change', () => {
        state.calUpcomingOnly = upcomingToggle.checked;
        if (upcomingToggle.checked) {
          state.calReleasedOnly = false;
          if (releasedToggle) releasedToggle.checked = false;
        }
        renderCalendar();
      });
    }
    if (releasedToggle) {
      releasedToggle.addEventListener('change', () => {
        state.calReleasedOnly = releasedToggle.checked;
        if (releasedToggle.checked) {
          state.calUpcomingOnly = false;
          if (upcomingToggle) upcomingToggle.checked = false;
        }
        renderCalendar();
      });
    }
  
    $('calendar-search').addEventListener('input', (e: any) => {
      state.calSearch = e.target.value;
      renderCalendar();
    });
    $('calendar-rows')?.addEventListener('click', (event: any) => {
      const target = event.target as HTMLElement;
      if (target.closest('a, button, input, select')) return;
      const row = target.closest('tr[data-event-id]') as HTMLElement | null;
      if (!row?.dataset.eventId) return;
      const ev = (calendarState.data?.events || []).find((item: any) => item.id === row.dataset.eventId);
      if (ev?.currency && ev.currency !== 'USD') return;
      void window.analyzeEvent(row.dataset.eventId);
    });
    $('calendar-open-accuracy')?.addEventListener('click', () => switchView('accuracy'));
    $('refresh-calendar').addEventListener('click', async () => {
      const button = $('refresh-calendar');
      button.disabled = true;
      $('cal-refresh-icon')?.classList.add('spin');
      try {
        const refreshed = await renderCalendar(true);
        if (!refreshed) throw new Error(calendarState.refreshError || calendarState.data?.error || 'Calendar refresh failed.');
        showToast(calendarState.data.stale || calendarState.data.actualsWarning ? 'Calendar checked. Some source data is delayed or unavailable; see the source status.' : 'Calendar checked for available release values.', 'info', 'Economic calendar');
      } catch (err: any) {
        showToast(err.message, 'error', 'Economic calendar');
      } finally {
        button.disabled = false;
        $('cal-refresh-icon')?.classList.remove('spin');
      }
    });
}

export { initCalendarControls, renderCalendar };
