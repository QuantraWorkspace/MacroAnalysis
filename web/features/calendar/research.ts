import { appendResearchLog, completeResearchTerminal, failResearchTerminal, openResearchTerminal, startResearchTerminal } from '../../components/research-terminal';
import { extractActualValue, extractGoldDirection, extractPredictedValue, extractPredictionOutcome, predictionOutcomeTone } from './research-format';
import { activeEventResearch, calendarState, eventResearchCache } from './state';
import { $ } from '../../core/dom';
import { escape } from '../../core/format';
import { showToast } from '../../core/notifications';
import { apiFetch, apiPost } from '../../data/api';
import { waitForJob } from '../../data/jobs';
import { service } from '../../core/state';

function predictionSummaryTooltip(r: any): string {
  const notes: string[] = [];
  if (r.frozenPrediction && r.predictedValue && r.frozenPrediction !== r.predictedValue) {
    notes.push(`Frozen (scored): ${r.frozenPrediction} · Latest re-run: ${r.predictedValue}`);
  }
  if (r.quantBaseline !== null && r.quantBaseline !== undefined) {
    const adj = Number(r.appliedAdjustment || 0);
    const adjText = adj !== 0 ? `${adj > 0 ? '+' : ''}${adj}${r.shockCategory ? ` (${r.shockCategory})` : ''}` : '0 adj';
    notes.push(`Quant baseline: ${r.quantBaseline}${r.unit || ''} (${adjText})`);
  }
  if (r.crawlUsed && Array.isArray(r.sources) && r.sources.length) {
    notes.push(`Crawled sources: ${r.sources.length}`);
  }
  if (Array.isArray(r.leadingInputs) && r.leadingInputs.length) {
    notes.push(`FRED inputs: ${r.leadingInputs.join(', ')}`);
  }
  if (r.confidenceCapReason) notes.push(String(r.confidenceCapReason));
  if (r.abstentionReason) notes.push(String(r.abstentionReason));
  else if (r.evidenceWarning && r.groundingStatus !== 'grounded') notes.push(String(r.evidenceWarning));
  return notes.join(' · ');
}

function sourceBadgeHtml(r: any): string {
  const hasQuant = r.quantBaseline !== null && r.quantBaseline !== undefined;
  const inputs = Array.isArray(r.leadingInputs) ? r.leadingInputs.length : 0;
  const isCrawled = !!(r.crawlUsed || (Array.isArray(r.sources) && r.sources.some((s: any) => s?.evidence === 'crawled source')));
  if (hasQuant) return `<span class="cal-src-pill" data-kind="quant">Quant</span>`;
  if (r.groundingStatus === 'grounded') return `<span class="cal-src-pill" data-kind="grounded">${isCrawled ? 'Crawled' : 'Web'}</span>`;
  if (inputs > 0) return `<span class="cal-src-pill" data-kind="grounded">${inputs} FRED</span>`;
  return `<span class="cal-src-pill" data-kind="unverified">Unverified</span>`;
}

function confidencePipHtml(conf: any): string {
  const c = String(conf || '').toLowerCase();
  if (!c || c === 'abstain') return '';
  const label = c === 'high' ? 'H' : c === 'medium' ? 'M' : c === 'low' ? 'L' : c.slice(0, 1).toUpperCase();
  return `<span class="cal-conf-pip" data-conf="${escape(c)}" title="${escape(`${c} confidence`)}">${escape(label)}</span>`;
}

function predictionSubLineHtml(r: any): string {
  const hasRange = r.rangeLow !== null && r.rangeLow !== undefined && r.rangeHigh !== null && r.rangeHigh !== undefined;
  const subParts: string[] = [];
  if (hasRange) subParts.push(`${r.rangeLow}–${r.rangeHigh}${r.unit || ''}`);
  if (r.frozenPrediction && r.predictedValue && r.frozenPrediction !== r.predictedValue) {
    subParts.push(`Frozen ${r.frozenPrediction}`);
  }
  if (!subParts.length && r.quantBaseline !== null && r.quantBaseline !== undefined) {
    const adj = Number(r.appliedAdjustment || 0);
    subParts.push(`Quant ${r.quantBaseline}${r.unit || ''}${adj !== 0 ? ` (${adj > 0 ? '+' : ''}${adj})` : ''}`);
  }
  return subParts.length ? `<small class="cal-pred-sub">${escape(subParts.join(' · '))}</small>` : '';
}

function goldSubLabel(r: any): string {
  if (r.goldBasis === 'abstained') return 'Abstained';
  if (r.goldBasis === 'non-tier1') return 'Non-Tier-1';
  if (r.goldBasis === 'no-consensus') return 'No consensus';
  if (r.withinDeadZone) return `In dead-zone${r.deadZone ? ` (±${r.deadZone})` : ''}`;
  if (r.goldBasis === 'bundle-composite') {
    return r.goldLean && r.goldLean !== 'in line' ? `Bundle · ${r.goldLean} cons` : 'Bundle composite';
  }
  if (r.goldBasis === 'bundle-sibling') return 'Via bundle composite';
  if (r.goldBasis === 'rule' && r.goldLean) {
    return r.goldLean === 'in line' ? 'In line with consensus' : `Est. ${r.goldLean} consensus`;
  }
  return '';
}

function realizedGoldHtml(r: any): string {
  const mv = r?.realizedGoldMoves;
  if (!mv || typeof mv !== 'object') return '';
  const parts: string[] = [];
  for (const w of ['15m', '60m']) {
    const item = mv[w];
    if (item && item.pct !== null && item.pct !== undefined) {
      parts.push(`${w}: ${item.pct > 0 ? '+' : ''}${Number(item.pct).toFixed(2)}%`);
    }
  }
  return parts.length ? `<small class="gold-lean">${escape(parts.join(' · '))}</small>` : '';
}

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

  // 1. Update AI Prediction exact value column (compact 2-line layout with rich hover tooltip)
  const isAbstained = !!(r.abstained || /^insufficient evidence$/i.test(predValue));
  if (predCell) {
    const tip = predictionSummaryTooltip(r);
    const subHtml = predictionSubLineHtml(r);
    const srcHtml = sourceBadgeHtml(r);
    const confHtml = confidencePipHtml(r.confidence);
    if (actualVal) {
      predCell.innerHTML = `
        <div class="cal-pred-combo" title="${escape(tip)}">
          <div class="cal-pred-line">
            <div class="ai-pred-badge${isAbstained ? ' is-abstained' : ''}">
              ${isAbstained ? '' : '<i data-lucide="sparkles" style="width: 10px; height: 10px;"></i>'}
              <span>${escape(isAbstained ? 'Abstained' : predValue || '—')}</span>
            </div>
            ${confHtml}
          </div>
          <div class="cal-act-badge" title="Research-reported actual; verify against the source. Calendar actuals appear in the Actual column.">
            <span class="cal-act-label">Research</span>
            <span class="cal-act-value">${escape(actualVal)}</span>
          </div>
          <small class="cal-actual-pending">Research-reported actual</small>
          ${subHtml}
        </div>
      `;
      if (typeof lucide !== 'undefined') {
        try { lucide.createIcons({ root: predCell }); } catch(e) {}
      }
    } else if (isAbstained) {
      predCell.innerHTML = `
        <div class="cal-pred-stack" title="${escape(tip || 'Insufficient verified inputs to forecast this release.')}">
          <span class="ai-pred-badge is-abstained">Abstained</span>
          <small class="cal-pred-sub">No verified inputs</small>
        </div>
      `;
    } else if (predValue) {
      const isHawkish = /hawkish/i.test(predValue);
      const isDovish = /dovish/i.test(predValue);
      const toneClass = isHawkish ? 'tone-hawkish' : isDovish ? 'tone-dovish' : '';
      predCell.innerHTML = `
        <div class="cal-pred-stack" title="${escape(tip)}">
          <div class="cal-pred-line">
            <div class="ai-pred-badge ${toneClass}">
              <i data-lucide="sparkles" style="width: 11px; height: 11px;"></i>
              <span>${escape(predValue)}</span>
            </div>
            ${confHtml}${srcHtml}
          </div>
          ${subHtml}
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
      const conditional = r.goldIfAbove && r.goldIfBelow ? `Above consensus: ${r.goldIfAbove} · below: ${r.goldIfBelow}` : '';
      const subText = goldSubLabel(r);
      const lean = subText ? `<small class="gold-lean">${escape(subText)}</small>` : '';
      const realized = realizedGoldHtml(r);
      goldCell.innerHTML = `
        <span class="gold-badge ${goldClass}" title="${escape(conditional || subText || 'Gold call')}">
          <i data-lucide="${iconName}" style="width: 12px; height: 12px;"></i>
          <span>${escape(goldDir)}</span>
        </span>${lean}${realized}
      `;
      if (typeof lucide !== 'undefined') {
        try { lucide.createIcons({ root: goldCell }); } catch(e) {}
      }
    } else {
      goldCell.innerHTML = '<span class="cal-empty-dash">—</span>';
    }
  }

  // 3. Update Action button column
  if (cell) {
    if (isPostRelease) {
      cell.innerHTML = `
        <button class="cal-action-btn cal-action-postmortem" onclick="window.viewEventAnalysis('${eventId}')" title="Open the post-release review">
          <i data-lucide="file-text"></i>
          <span>Review</span>
        </button>
      `;
    } else {
      cell.innerHTML = `
        <button class="cal-action-btn cal-action-view" onclick="window.viewEventAnalysis('${eventId}')" title="Open the saved research">
          <i data-lucide="file-text"></i>
          <span>Open</span>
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
  const response = await apiFetch(`/api/event-research?eventId=${encodeURIComponent(eventId)}`);
  if (!response.ok) throw new Error('Saved analysis could not be loaded.');
  return response.json();
}

async function ensureCsrf(): Promise<string> {
  if (service.csrf) return service.csrf;
  const statusResponse = await apiFetch('/api/status');
  if (!statusResponse.ok) throw new Error('The local server is unavailable.');
  service.csrf = (await statusResponse.json()).csrf || '';
  if (!service.csrf) throw new Error('Missing session token.');
  return service.csrf;
}

async function analyzeEvent(eventId: any, opts?: { force?: boolean }) {
  if (activeEventResearch.has(eventId)) {
    openResearchTerminal(eventId);
    return;
  }
  activeEventResearch.add(eventId);
  const force = Boolean(opts?.force);
  const cell = $(`research-cell-${eventId}`);
  const predCell = $(`pred-cell-${eventId}`);
  const goldCell = $(`gold-cell-${eventId}`);

  let ev = null;
  if (calendarState.data && Array.isArray(calendarState.data.events)) {
    ev = calendarState.data.events.find((e: any) => e.id === eventId);
  }
  if (ev && ev.currency && ev.currency !== 'USD') {
    activeEventResearch.delete(eventId);
    showToast('Research is available for USD releases.', 'info', 'Economic calendar');
    return;
  }
  const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;

  startResearchTerminal(eventId, { title: ev?.title || 'USD Economic Event', isPast });

  if (predCell) {
    predCell.innerHTML = `<span style="color: var(--accent-cyan); font-size: var(--fs-meta); font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: var(--sp-1);"></i> ${isPast ? 'Researching release...' : 'Estimating...'}</span>`;
  }
  if (goldCell) {
    goldCell.innerHTML = '<span style="color: var(--text-muted); font-size: var(--fs-meta); font-family: var(--font-mono);"><i data-lucide="refresh-cw" class="spin" style="width: 10px; height: 10px; vertical-align: middle; margin-right: var(--sp-1);"></i> Forecasting...</span>';
  }
  if (cell) {
    cell.innerHTML = `<button type="button" class="cal-live-log-btn" onclick="window.openResearchTerminal('${eventId}')" title="Open live AI research terminal"><i data-lucide="terminal" style="width: 11px; height: 11px;"></i><span>${isPast ? 'Forensic log…' : 'Live log…'}</span></button>`;
  }
  if (typeof lucide !== 'undefined') {
    try {
      lucide.createIcons({ root: document.getElementById(`research-cell-${eventId}`)?.closest('tr') || undefined });
    } catch(e) {}
  }

  try {
    const csrf = await ensureCsrf();
    const raw = await apiPost('/api/event-research', csrf, { eventId, force });
    let res = await raw.json().catch(() => ({}));
    if (raw.status === 202 || res.accepted) {
      appendResearchLog({
        eventId,
        type: 'line',
        stage: 'engine',
        level: 'info',
        tag: 'WEB',
        msg: 'Research running on the server…',
      });
      let lastLogAt = 0;
      await waitForJob('Event research', {
        maxMs: 360000,
        onProgress: ({ text, secs }) => {
          if (secs - lastLogAt < 8 && secs > 2) return;
          lastLogAt = secs;
          appendResearchLog({
            eventId,
            type: 'line',
            stage: 'engine',
            level: 'info',
            tag: 'RUN',
            msg: `Still working… ${text || `${secs}s`}`,
          });
        },
      });
      res = await getSavedEventResearch(eventId);
      if (!hasSavedEventResearch(res)) {
        throw new Error('Research finished but no report was saved. Retry.');
      }
    }
    if (res?.error) throw new Error(res.error);
    if (!hasSavedEventResearch(res) && !res?.research && !res?.predictedValue && !res?.summary) {
      throw new Error(res?.error || 'Research failed.');
    }
    updateResearchCell(eventId, res, true);
    // If this event belongs to a same-timestamp release bundle, refresh sibling cells that the backend saved jointly.
    if (!isPast && ev?.timeKnown && ev?.date && Array.isArray(calendarState.data?.events)) {
      const siblings = calendarState.data.events.filter((other: any) => other.id !== eventId && other.timeKnown && other.date === ev.date);
      for (const sibling of siblings) {
        try {
          const sibSaved = await getSavedEventResearch(sibling.id);
          if (hasSavedEventResearch(sibSaved)) updateResearchCell(sibling.id, sibSaved, false);
        } catch {}
      }
    }
    researchCallbacks.refreshAccuracy();
    completeResearchTerminal(eventId, res);
    showToast(isPast ? 'Post-release error analysis completed' : 'Intelligent analysis completed', 'success', 'Intelligent Engine');
  } catch (err: any) {
    failResearchTerminal(eventId, err?.message || 'Analysis failed.');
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
  window.openResearchTerminal = openResearchTerminal;
}

export { getSavedEventResearch, hasSavedEventResearch, initResearch, updateResearchCell };
