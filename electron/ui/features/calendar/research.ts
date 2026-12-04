import { extractActualValue, extractGoldDirection, extractPredictedValue, extractPredictionOutcome, predictionOutcomeTone } from './research-format';
import { activeEventResearch, calendarState, eventResearchCache } from './state';
import { $ } from '../../core/dom';
import { escape } from '../../core/format';
import { showToast } from '../../core/notifications';
import { apiFetch } from '../../data/api';

function updateResearchCell(eventId: string, researchData: any, highlight: boolean = false) {
  const cell = $(`research-cell-${eventId}`);
  const predCell = $(`pred-cell-${eventId}`);
  const goldCell = $(`gold-cell-${eventId}`);
  const statusCell = $(`status-cell-${eventId}`);
  const r = (researchData && researchData.research) ? researchData.research : researchData;
  if (!r) return;
  if (!r.blocks && !r.prediction && !r.summary && !r.text && !r.predictedValue && !r.goldDirection && !r.actualValue && typeof r !== 'string') return;

  // Cache the research
  eventResearchCache.set(eventId, researchData);

  const predValue = extractPredictedValue(r);
  const goldDir = extractGoldDirection(r);
  const actualVal = extractActualValue(r);
  const isPostRelease = !!(r.isPostRelease || actualVal);

  if (statusCell) {
    const event = calendarState.data?.events?.find((ev: any) => ev.id === eventId);
    const released = event?.timeKnown
      ? Date.parse(event.date) <= Date.now()
      : !!event?.dateET && event.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date());
    const outcome = extractPredictionOutcome(r);
    const tone = isPostRelease && released ? predictionOutcomeTone(outcome) : 'unclear';
    statusCell.innerHTML = tone === 'unclear' ? ''
      : `<span class="cal-status-badge ${tone === 'correct' ? 'is-right' : 'is-wrong'}">${tone === 'correct' ? 'Right' : 'Wrong'}</span>`;
    statusCell.title = tone === 'unclear' ? 'Awaiting a clear post-release AI prediction outcome.' : `AI prediction outcome: ${outcome}`;
  }

  // 1. Update AI Prediction exact value column
  if (predCell) {
    if (actualVal) {
      predCell.innerHTML = `
        <div class="cal-pred-combo">
          <div class="ai-pred-badge">
            <i data-lucide="sparkles" style="width: 10px; height: 10px;"></i>
            <span>${escape(predValue || '—')}</span>
          </div>
          <div class="cal-act-badge" title="Research-reported actual; verify against the source. Calendar actuals appear in the Actual column.">
            <span class="cal-act-label">Research</span>
            <span class="cal-act-value">${escape(actualVal)}</span>
          </div>
          <small class="cal-actual-pending">Research-reported actual</small>
        </div>
      `;
      if (typeof lucide !== 'undefined') {
        try { lucide.createIcons({ root: predCell }); } catch(e) {}
      }
    } else if (predValue) {
      const isHawkish = /hawkish/i.test(predValue);
      const isDovish = /dovish/i.test(predValue);
      const toneClass = isHawkish ? 'tone-hawkish' : isDovish ? 'tone-dovish' : '';
      predCell.innerHTML = `
        <div class="ai-pred-badge ${toneClass}">
          <i data-lucide="sparkles" style="width: 11px; height: 11px;"></i>
          <span>${escape(predValue)}</span>
        </div>
      `;
      if (typeof lucide !== 'undefined') {
        try { lucide.createIcons({ root: predCell }); } catch(e) {}
      }
    } else {
      predCell.innerHTML = '<span class="cal-empty-dash">—</span>';
    }
  }

  if (predCell && isPostRelease && !actualVal) {
    predCell.insertAdjacentHTML('beforeend', '<small class="cal-actual-pending">Research actual: unavailable</small>');
  }

  // 2. Update Gold (XAU) Direction column
  if (goldCell) {
    if (goldDir) {
      const isBullish = /bullish|up/i.test(goldDir);
      const isBearish = /bearish|down/i.test(goldDir);
      const goldClass = isBullish ? 'bullish' : isBearish ? 'bearish' : 'neutral';
      const iconName = isBullish ? 'trending-up' : isBearish ? 'trending-down' : 'minus';
      // Rule-based calls follow the surprise: say what gold does either way, and which way the estimate leans.
      const conditional = r.goldIfAbove && r.goldIfBelow ? `Above consensus: ${r.goldIfAbove} · below: ${r.goldIfBelow}` : '';
      const lean = r.goldBasis === 'rule' && r.goldLean
        ? `<small class="gold-lean">${r.goldLean === 'in line' ? 'Estimate in line with consensus' : `Estimate ${escape(r.goldLean)} consensus`}</small>` : '';
      goldCell.innerHTML = `
        <span class="gold-badge ${goldClass}" title="${escape(conditional || 'The model\'s own call')}">
          <i data-lucide="${iconName}" style="width: 12px; height: 12px;"></i>
          <span>${escape(goldDir)}</span>
        </span>${lean}
      `;
      if (typeof lucide !== 'undefined') {
        try { lucide.createIcons({ root: goldCell }); } catch(e) {}
      }
    } else {
      goldCell.innerHTML = '<span class="cal-empty-dash">—</span>';
    }
  }

  if (predCell && r.groundingStatus !== 'grounded') {
    const inputs = Array.isArray(r.leadingInputs) ? r.leadingInputs.length : 0;
    const why = inputs ? ` · ${inputs} FRED input${inputs === 1 ? '' : 's'}`
      : r.searchUnavailable === 'quota' ? ' · no search quota' : r.searchUnavailable ? ' · search unavailable' : '';
    const title = inputs ? `Built on FRED leading indicators: ${r.leadingInputs.join(', ')}. ${r.evidenceWarning || ''}` : r.evidenceWarning || '';
    predCell.insertAdjacentHTML('beforeend', `<small style="display:block;color:var(--text-muted)" title="${escape(title)}">Unverified analysis${why}</small>`);
  }

  // 3. Update Action button column
  if (cell) {
    if (isPostRelease) {
      cell.innerHTML = `
        <button class="cal-action-btn cal-action-postmortem" onclick="window.viewEventAnalysis('${eventId}')" title="View post-mortem on why prediction succeeded or failed">
          <i data-lucide="alert-triangle"></i>
          <span>Post-Mortem</span>
        </button>
      `;
    } else {
      cell.innerHTML = `
        <button class="cal-action-btn cal-action-view" onclick="window.viewEventAnalysis('${eventId}')" title="View Intelligent Engine analysis details">
          <i data-lucide="file-text"></i>
          <span>View Details</span>
        </button>
      `;
    }
    if (typeof lucide !== 'undefined') {
      try { lucide.createIcons({ root: cell }); } catch(e) {}
    }
  }
}

function hasSavedEventResearch(data: any): boolean {
  const r = data && Object.prototype.hasOwnProperty.call(data, 'research') ? data.research : data;
  if (typeof r === 'string') return !!r.trim();
  return !!(r && !r.error && (
    (Array.isArray(r.blocks) && r.blocks.length) || r.prediction || r.summary || r.text
    || r.predictedValue || r.goldDirection || r.actualValue
  ));
}

async function getSavedEventResearch(eventId: string) {
  if (window.electronAPI) {
    return window.electronAPI.getEventResearch ? window.electronAPI.getEventResearch(eventId) : null;
  }
  const response = await apiFetch(`/api/event-research?eventId=${encodeURIComponent(eventId)}`);
  if (!response.ok) throw new Error('Saved analysis could not be loaded.');
  return response.json();
}

async function analyzeEvent(eventId: any) {
  if (activeEventResearch.has(eventId)) return;
  activeEventResearch.add(eventId);
  const cell = $(`research-cell-${eventId}`);
  const predCell = $(`pred-cell-${eventId}`);
  const goldCell = $(`gold-cell-${eventId}`);

  let ev = null;
  if (calendarState.data && Array.isArray(calendarState.data.events)) {
    ev = calendarState.data.events.find((e: any) => e.id === eventId);
  }
  const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;

  if (predCell) {
    predCell.innerHTML = `<span style="color: var(--accent-cyan); font-size: var(--fs-meta); font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: var(--sp-1);"></i> ${isPast ? 'Researching release...' : 'Estimating...'}</span>`;
  }
  if (goldCell) {
    goldCell.innerHTML = '<span style="color: var(--text-muted); font-size: var(--fs-meta); font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: var(--sp-1);"></i> Forecasting...</span>';
  }
  if (cell) {
    cell.innerHTML = `<span style="color: var(--text-muted); font-size: var(--fs-body);"><i data-lucide="refresh-cw" class="spin" style="width: 12px; height: 12px; vertical-align: middle; margin-right: var(--sp-1);"></i> ${isPast ? 'Forensic error analysis...' : 'Analyzing with Intelligent Engine...'}</span>`;
  }
  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons(); } catch(e) {}
  }

  try {
    if (!window.electronAPI) throw new Error('Event Research requires Electron environment.');
    const res = await window.electronAPI.researchEvent(eventId);
    if (res.error) throw new Error(res.error);
    updateResearchCell(eventId, res, true);
    researchCallbacks.refreshAccuracy();
    showToast(isPast ? 'Post-release error analysis completed' : 'Intelligent analysis completed', 'success', 'Intelligent Engine');
  } catch (err: any) {
    if (cell) cell.innerHTML = `<span style="color: var(--bearish); font-size: var(--fs-meta);">Error: ${escape(err.message)}</span>`;
    if (predCell) predCell.innerHTML = '<span style="color: var(--bearish); font-family: var(--font-mono); font-size: var(--fs-body);">—</span>';
    if (goldCell) goldCell.innerHTML = '<span style="color: var(--bearish); font-family: var(--font-mono); font-size: var(--fs-body);">—</span>';
    setTimeout(() => {
      if (cell) {
        cell.innerHTML = `<button class="btn-secondary" onclick="window.analyzeEvent('${eventId}')" style="font-size: var(--fs-meta); padding: var(--sp-1) var(--sp-2);"><i data-lucide="${isPast ? 'help-circle' : 'sparkles'}" style="width: 11px; height: 11px; vertical-align: middle;"></i> Retry</button>`;
        if (typeof lucide !== 'undefined') {
          try { lucide.createIcons({ root: cell }); } catch(e) {}
        }
      }
    }, 3000);
  } finally {
    activeEventResearch.delete(eventId);
    if (calendarState.renderPending && !activeEventResearch.size) researchCallbacks.renderPending();
  }
}

let researchCallbacks: { refreshAccuracy: () => void; renderPending: () => void };

function initResearch(callbacks: typeof researchCallbacks) {
  researchCallbacks = callbacks;
  window.analyzeEvent = analyzeEvent;
}

export { getSavedEventResearch, hasSavedEventResearch, initResearch, updateResearchCell };
