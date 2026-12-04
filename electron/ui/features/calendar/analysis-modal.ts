import { getSavedEventResearch, hasSavedEventResearch } from './research';
import { extractActualValue, extractGoldDirection, extractPredictedValue, extractPredictionOutcome, extractWhyWrong, predictionOutcomeTone } from './research-format';
import { calendarState, eventResearchCache } from './state';
import { $ } from '../../core/dom';
import { escape, sanitizeEngineText } from '../../core/format';
import { showToast } from '../../core/notifications';
import { service } from '../../core/state';
import { apiFetch, apiPost } from '../../data/api';
import { checkSummary, claimMark, claimTail } from '../../components/claims';

let activeAnalysisEventId: string | null = null;

let activeAnalysisHasResearch = false;

let analysisModalRequest = 0;

let exportingAnalysisFormat: 'xlsx' | 'pdf' | null = null;

function closeAnalysisModal() {
  const m = $('analysis-detail-modal');
  if (m) m.classList.remove('open');
  activeAnalysisEventId = null;
  activeAnalysisHasResearch = false;
  analysisModalRequest++;
  updateAnalysisExportButtons();
}

function updateAnalysisExportButtons() {
  const ready = !!activeAnalysisEventId && activeAnalysisHasResearch;
  const busy = !!exportingAnalysisFormat;
  for (const [format, id, label] of [
    ['xlsx', 'modal-export-excel-btn', 'Export Excel'],
    ['pdf', 'modal-export-pdf-btn', 'Export PDF']
  ]) {
    const button = $(id);
    if (!button) continue;
    button.disabled = !ready || busy;
    button.title = ready ? 'Export this saved analysis' : 'Run an analysis before exporting';
    button.setAttribute('aria-busy', exportingAnalysisFormat === format ? 'true' : 'false');
    button.innerHTML = `<i data-lucide="${exportingAnalysisFormat === format ? 'loader-circle' : format === 'xlsx' ? 'file-spreadsheet' : 'file-text'}"${exportingAnalysisFormat === format ? ' class="spin"' : ''}></i> ${exportingAnalysisFormat === format ? 'Exporting…' : label}`;
  }
  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: $('analysis-detail-modal') }); } catch {}
  }
}

function analysisExportFilename(disposition: string, eventId: string, format: string): string {
  let filename = '';
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const plain = disposition.match(/filename=(?:"([^"]+)"|([^;]+))/i);
  try { filename = encoded ? decodeURIComponent(encoded[1]) : plain ? (plain[1] || plain[2]).trim() : ''; } catch {}
  // biome-ignore lint/suspicious/noControlCharactersInRegex: strips control characters from a download file name
  filename = filename.replace(/[\\/\x00-\x1f\x7f]/g, '_').replace(/^\.+/, '').trim().slice(0, 180);
  return filename && filename.toLowerCase().endsWith(`.${format}`) ? filename : `economic-analysis-${eventId}.${format}`;
}

async function exportAnalysis(format: 'xlsx' | 'pdf') {
  // Capture the selected event before asynchronous work, even if the modal changes.
  const eventId = activeAnalysisEventId;
  if (!eventId || !activeAnalysisHasResearch || exportingAnalysisFormat) return;
  exportingAnalysisFormat = format;
  updateAnalysisExportButtons();
  try {
    if (window.electronAPI) {
      if (!window.electronAPI.exportEventAnalysis) throw new Error('Restart the terminal to enable analysis exports.');
      const result = await window.electronAPI.exportEventAnalysis(eventId, format);
      if (result?.canceled) return;
      if (result?.error || !result?.success) throw new Error(result?.error || 'The analysis could not be exported.');
      showToast(`Saved ${result.filename || `analysis.${format}`}`, 'success', 'Analysis exported');
    } else {
      if (!service.csrf) {
        const statusResponse = await apiFetch('/api/status');
        if (!statusResponse.ok) throw new Error('The local server is unavailable.');
        service.csrf = (await statusResponse.json()).csrf || '';
      }
      const response = await apiPost('/api/event-analysis/export', service.csrf, { eventId, format });
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.error || 'The analysis could not be exported.');
      }
      const filename = analysisExportFilename(response.headers.get('Content-Disposition') || '', eventId, format);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      try {
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
      } finally {
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      }
      showToast(`Download started: ${filename}`, 'success', 'Analysis exported');
    }
  } catch (error: any) {
    showToast(error.message || 'The analysis could not be exported.', 'error', 'Export failed');
  } finally {
    exportingAnalysisFormat = null;
    updateAnalysisExportButtons();
  }
}

function formatAnalysisParagraph(text: string, citationsHtml: string = ''): string {
  const inline = (value: string) => escape(sanitizeEngineText(value)).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  const parts: { kind: 'paragraph' | 'ordered' | 'unordered'; text?: string; items?: string[] }[] = [];
  for (const paragraph of String(text || '').replace(/\r\n?/g, '\n').split(/\n\s*\n/)) {
    const value = paragraph.trim();
    if (!value) continue;
    const numbered = Array.from(value.matchAll(/(?:^|\s)(\d{1,2})[.)]\s+(?=[A-Za-z*])/g));
    if (numbered.length > 1 && numbered.every((match, index) => Number(match[1]) === index + 1)) {
      const intro = value.slice(0, numbered[0].index).trim();
      if (intro) parts.push({ kind: 'paragraph', text: intro });
      parts.push({
        kind: 'ordered',
        items: numbered.map((match, index) => value.slice(match.index + match[0].length, numbered[index + 1]?.index ?? value.length).trim())
      });
    } else {
      const lines = value.split('\n').map(line => line.trim()).filter(Boolean);
      if (lines.length > 1 && lines.every(line => /^[•*-]\s+/.test(line))) {
        parts.push({ kind: 'unordered', items: lines.map(line => line.replace(/^[•*-]\s+/, '')) });
      } else {
        parts.push({ kind: 'paragraph', text: value });
      }
    }
  }
  return parts.map((part, index) => {
    const references = index === parts.length - 1 ? citationsHtml : '';
    if (part.kind === 'paragraph') return `<p class="analysis-paragraph">${inline(part.text || '')}${references}</p>`;
    const tag = part.kind === 'ordered' ? 'ol' : 'ul';
    return `<${tag} class="analysis-text-list">${part.items!.map((item, itemIndex) => `<li>${inline(item)}${itemIndex === part.items!.length - 1 ? references : ''}</li>`).join('')}</${tag}>`;
  }).join('');
}

async function openAnalysisModal(eventId: string) {
  const modal = $('analysis-detail-modal');
  if (!modal) return;
  const request = ++analysisModalRequest;
  activeAnalysisEventId = eventId;
  activeAnalysisHasResearch = false;
  updateAnalysisExportButtons();

  let ev = null;
  if (calendarState.data && Array.isArray(calendarState.data.events)) {
    ev = calendarState.data.events.find((e: any) => e.id === eventId);
  }

  const isPast = ev ? (ev.timeKnown ? (new Date(ev.date).getTime() <= Date.now()) : (ev.dateET ? ev.dateET < new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()) : false)) : false;

  let rData = eventResearchCache.get(eventId);
  if (!rData) {
    try {
      rData = await getSavedEventResearch(eventId);
      if (hasSavedEventResearch(rData)) eventResearchCache.set(eventId, rData);
    } catch (e) {}
  }
  if (request !== analysisModalRequest || activeAnalysisEventId !== eventId) return;
  activeAnalysisHasResearch = hasSavedEventResearch(rData);
  updateAnalysisExportButtons();

  const r = activeAnalysisHasResearch ? ((rData && rData.research) ? rData.research : rData) : null;
  const predValue = r ? extractPredictedValue(r) : '';
  const goldDir = r ? extractGoldDirection(r) : '';
  const actualVal = extractActualValue(r);
  const outcome = extractPredictionOutcome(r);
  const outcomeTone = predictionOutcomeTone(outcome);
  const outcomeIcon = outcomeTone === 'correct' ? 'check-circle' : outcomeTone === 'incorrect' ? 'x-circle' : 'help-circle';
  const outcomeHeading = outcomeTone === 'correct' ? 'Prediction right' : outcomeTone === 'incorrect' ? 'Prediction wrong' : 'Outcome review';
  const whyWrong = extractWhyWrong(r);
  const isPostRelease = !!(r && (r.isPostRelease || actualVal));

  const isGoldBull = /bullish|up/i.test(goldDir);
  const isGoldBear = /bearish|down/i.test(goldDir);
  const goldIcon = isGoldBull ? 'trending-up' : isGoldBear ? 'trending-down' : 'minus';

  const titleEl = $('modal-event-title');
  const metaEl = $('modal-event-meta');
  if (titleEl) titleEl.textContent = ev ? ev.title : 'Economic Event Analysis';
  if (metaEl) {
    const dateStr = ev ? (ev.date ? new Date(ev.date).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : ev.dateET) : '';
    metaEl.textContent = `${ev ? (ev.currency || 'USD') + ' · ' : ''}${dateStr}`;
  }

  const metricsEl = $('modal-metrics-bar');
  if (metricsEl) {
    const impactClass = ev ? (ev.impact === 'High' ? 'impact-badge-high' : ev.impact === 'Medium' ? 'impact-badge-med' : 'impact-badge-low') : 'impact-badge-low';
    if (isPostRelease) {
      metricsEl.className = 'modal-metrics-grid is-post-release';
      metricsEl.innerHTML = `
        <div class="modal-metric-box">
          <div class="metric-label">Impact</div>
          <div class="metric-val"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
        </div>
        <div class="modal-metric-box">
          <div class="metric-label">Previous</div>
          <div class="metric-val text-muted">${escape(ev ? ev.previous || '—' : '—')}</div>
        </div>
        <div class="modal-metric-box">
          <div class="metric-label">Consensus</div>
          <div class="metric-val text-highlight">${escape(ev ? ev.consensus || '—' : '—')}</div>
        </div>
        <div class="modal-metric-box highlight-cyan">
          <div class="metric-label text-cyan">AI forecast</div>
          <div class="metric-val text-cyan">${escape(predValue || '—')}</div>
        </div>
        <div class="modal-metric-box highlight-act">
          <div class="metric-label text-act" title="Calendar actual from the release source">Actual</div>
          <div class="metric-val text-act">${escape(ev?.actual || 'Pending')}</div>
          ${actualVal ? `<small>Research-reported: ${escape(actualVal)} · verify source</small>` : ''}
        </div>
        <div class="modal-metric-box highlight-gold">
          <div class="metric-label text-gold">Gold bias</div>
          <div class="metric-val text-gold">
            <i data-lucide="${goldIcon}"></i>
            <span>${escape(goldDir || 'Neutral')}</span>
          </div>
        </div>
      `;
    } else {
      metricsEl.className = 'modal-metrics-grid';
      metricsEl.innerHTML = `
        <div class="modal-metric-box">
          <div class="metric-label">Impact</div>
          <div class="metric-val"><span class="${impactClass}">${escape(ev ? ev.impact : '—')}</span></div>
        </div>
        <div class="modal-metric-box">
          <div class="metric-label">Previous</div>
          <div class="metric-val text-muted">${escape(ev ? ev.previous || '—' : '—')}</div>
        </div>
        <div class="modal-metric-box">
          <div class="metric-label">Consensus</div>
          <div class="metric-val text-highlight">${escape(ev ? ev.consensus || '—' : '—')}</div>
        </div>
        <div class="modal-metric-box highlight-cyan">
          <div class="metric-label text-cyan">AI forecast</div>
          <div class="metric-val text-cyan">
            <i data-lucide="sparkles"></i>
            <span>${escape(predValue || 'Pending')}</span>
          </div>
        </div>
        <div class="modal-metric-box highlight-gold">
          <div class="metric-label text-gold">Gold bias</div>
          <div class="metric-val text-gold">
            <i data-lucide="${goldIcon}"></i>
            <span>${escape(goldDir || 'Neutral')}</span>
          </div>
        </div>
      `;
    }
  }

  const bodyEl = $('modal-analysis-body');
  if (bodyEl) {
    let topHeroBanner = '';
    if (isPostRelease) {
      topHeroBanner = `
        <div class="modal-postmortem-banner" data-outcome="${outcomeTone}">
          <div class="banner-top-row">
            <span class="banner-title">
              <i data-lucide="${outcomeIcon}"></i> ${outcomeHeading}
            </span>
            ${outcomeTone !== 'unclear' ? `<span class="banner-outcome-badge">${outcomeTone === 'correct' ? 'Right' : 'Wrong'}</span>` : ''}
          </div>
          <div class="banner-text">${outcomeTone === 'unclear' ? 'A clear prediction outcome is not available yet.' : 'The post-release analysis marked this AI forecast as ' + (outcomeTone === 'correct' ? 'right.' : 'wrong.')} Review the assessment and supporting evidence below.</div>
        </div>
      `;
    } else if (isPast) {
      topHeroBanner = `
        <div class="modal-notice-banner">
          <div>
            <div class="notice-title">
              <i data-lucide="info"></i> Release time has passed
            </div>
            <div class="notice-desc">Review the AI forecast against the release. Actual values update from release sources when a matching result is available.</div>
          </div>
          <button class="cal-action-btn cal-action-postmortem" onclick="window.runPostMortem('${eventId}')">
            <i data-lucide="zap"></i>
            <span>Review outcome</span>
          </button>
        </div>
      `;
    }

    if (r && Array.isArray(r.blocks) && r.blocks.length > 0) {
      const reportText = r.blocks.filter((block: any) => block?.kind === 'paragraph').map((block: any) => String(block.text || '')).join(' ').replace(/\s+/g, ' ');
      const includesReportText = (text: string) => !!text && reportText.includes(text.replace(/\s+/g, ' '));
      let sectionsHtml = topHeroBanner + `<p class="mc-meta analysis-check">${checkSummary(r.check, 'paragraphs')}</p><div class="analysis-evidence-note"><i data-lucide="info"></i><p>${escape(r.evidenceWarning || (r.groundingStatus === 'grounded' ? 'Search-grounded references are attached only where the provider returned source support. Other claims remain unverified.' : 'Source support is unavailable. Treat this report as unverified analysis.'))}</p></div>`;
      if (outcome && !includesReportText(outcome)) {
        sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="${outcomeIcon}"></i><span>Prediction assessment</span></div>${formatAnalysisParagraph(outcome)}</section>`;
      }
      if (whyWrong && !includesReportText(whyWrong)) {
        sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="list-checks"></i><span>What drove the outcome</span></div>${formatAnalysisParagraph(whyWrong)}</section>`;
      }
      let currentSectionTitle = '';
      let currentSectionIcon = 'info';
      let currentParagraphs: { text: string; citations?: number[]; status?: string; why?: string }[] = [];

      const flushSection = () => {
        if (currentSectionTitle && currentParagraphs.length > 0) {
          const isSourceSection = currentSectionTitle.toLowerCase().includes('sources and indicators') || currentSectionTitle.toLowerCase().includes('indicators analyzed');
          const isMathSection = currentSectionTitle.toLowerCase().includes('quantitative component') || currentSectionTitle.toLowerCase().includes('component build-up') || currentSectionTitle.toLowerCase().includes('mathematical');
          sectionsHtml += `
            <section class="analysis-section-card${isSourceSection ? ' analysis-source-section' : isMathSection ? ' analysis-math-section' : ''}">
              <div class="section-title">
                <i data-lucide="${currentSectionIcon}"></i>
                <span>${escape(sanitizeEngineText(currentSectionTitle))}</span>
              </div>
              ${currentParagraphs.map(p => {
                const citationIds = Array.isArray(p.citations) ? p.citations.filter(c => Number.isInteger(c) && c > 0) : [];
                const cits = r.evidenceVersion === 1 && r.groundingStatus === 'grounded' && citationIds.length > 0
                  ? ` <span class="citation-inline-badge">${citationIds.map(c => `[${c}]`).join(' ')}</span>`
                  : '';
                const tail = ` ${claimTail(p.status, p.why || 'Not checked: this report was written before claims were checked.', citationIds.length ? 'web source' : 'figures: app data')}`;
                return formatAnalysisParagraph(p.text, cits + tail);
              }).join('')}
            </section>
          `;
        }
        currentParagraphs = [];
      };

      for (const b of r.blocks) {
        if (!b) continue;
        if (b.kind === 'heading') {
          flushSection();
          currentSectionTitle = b.text || 'Analysis';
          const lower = currentSectionTitle.toLowerCase();
          if (lower.includes('exact') || lower.includes('value vs prediction') || lower.includes('actual released')) {
            currentSectionIcon = 'check-circle';
          } else if (lower.includes('quantitative component') || lower.includes('component build-up') || lower.includes('mathematical')) {
            currentSectionIcon = 'calculator';
          } else if (lower.includes('why') || lower.includes('wrong') || lower.includes('post-mortem breakdown')) {
            currentSectionIcon = 'alert-triangle';
          } else if (lower.includes('sources and indicators') || lower.includes('indicators analyzed')) {
            currentSectionIcon = 'compass';
          } else if (lower.includes('likely') || lower.includes('outcome') || lower.includes('forecast')) {
            currentSectionIcon = 'target';
          } else if (lower.includes('indicator') || lower.includes('driving')) {
            currentSectionIcon = 'trending-up';
          } else if (lower.includes('gold') || lower.includes('xau')) {
            currentSectionIcon = 'coins';
          } else if (lower.includes('reaction') || lower.includes('realized')) {
            currentSectionIcon = 'activity';
          } else if (lower.includes('takeaway') || lower.includes('adjustment')) {
            currentSectionIcon = 'sliders';
          } else if (lower.includes('usd') || lower.includes('mean') || lower.includes('dollar')) {
            currentSectionIcon = 'dollar-sign';
          } else if (lower.includes('change') || lower.includes('uncertain') || lower.includes('risk')) {
            currentSectionIcon = 'alert-triangle';
          } else {
            currentSectionIcon = 'file-text';
          }
        } else if (b.kind === 'paragraph') {
          if (!currentSectionTitle) currentSectionTitle = 'Overview';
          currentParagraphs.push({ text: b.text || '', citations: b.citations, status: b.status, why: b.why });
        }
      }
      flushSection();

      // If goldDir was extracted or inferred and not yet in a section header, add transmission card
      if (goldDir && !r.blocks.some((block: any) => block?.kind === 'heading' && /gold|xau/i.test(block.text || ''))) {
        sectionsHtml += `
          <section class="analysis-section-card">
            <div class="section-title">
              <i data-lucide="coins"></i>
              <span>Gold transmission · XAU/USD</span>
            </div>
            <p class="analysis-paragraph">Based on macroeconomic transmission channels between US yield curves, USD strength, and real interest rate expectations, the event outcome implies a <strong>${escape(goldDir)}</strong> bias for Gold (XAU/USD). ${claimMark('estimate', 'A call about the market reaction: it cannot be checked until after the release.')}</p>
          </section>
        `;
      }

      if (Array.isArray(r.sources) && r.sources.length > 0) {
        sectionsHtml += `
          <section class="analysis-section-card">
            <div class="section-title">
              <i data-lucide="shield-check"></i>
              <span>Search references · ${r.sources.length}</span>
            </div>
            <div class="analysis-citation-list">
              ${r.sources.filter((s: any) => s && /^https?:\/\//i.test(s.url)).map((s: any) => `
                <a href="${escape(s.url)}" target="_blank" rel="noopener noreferrer" class="analysis-citation-link">
                  <div class="analysis-citation-copy">
                    <span class="citation-agency-badge">[${escape(s.id)}] ${escape(s.agency || 'Search source')}</span>
                    <span class="analysis-citation-title">${escape(s.title || s.url)}</span>
                    <span class="analysis-citation-url">${escape(s.url)}</span>
                  </div>
                  <i data-lucide="external-link"></i>
                </a>
              `).join('')}
            </div>
          </section>
        `;
      }

      if (Array.isArray(r.backgroundSources) && r.backgroundSources.length) {
        sectionsHtml += `<section class="analysis-section-card"><div class="section-title"><i data-lucide="book-open"></i><span>Background reading · not verified claim support</span></div><div class="analysis-citation-list">${r.backgroundSources.filter((s: any) => s && /^https:\/\//i.test(s.url)).map((s: any) => `<a class="analysis-citation-link" href="${escape(s.url)}" target="_blank" rel="noopener noreferrer"><span class="analysis-citation-copy"><span class="analysis-citation-title">${escape(s.title || s.url)}</span><span class="analysis-citation-url">${escape(s.url)}</span></span><i data-lucide="external-link"></i></a>`).join('')}</div></section>`;
      }

      bodyEl.innerHTML = sectionsHtml || '<p style="color: var(--text-muted);">No detailed report returned.</p>';
    } else if (r) {
      const reportText = typeof r === 'string' ? r : r.prediction || r.summary || r.text || 'Analysis completed.';
      bodyEl.innerHTML = topHeroBanner + `
        ${typeof r !== 'string' ? `<div class="analysis-evidence-note"><i data-lucide="info"></i><p>${escape(r.evidenceWarning || (r.groundingStatus === 'grounded' ? 'Search-grounded references are attached only where the provider returned source support. Other claims remain unverified.' : 'Source support is unavailable. Treat this report as unverified analysis.'))}</p></div>` : ''}
        <section class="analysis-section-card">
          <div class="section-title">
            <i data-lucide="file-text"></i>
            <span>Analysis report</span>
          </div>
          ${formatAnalysisParagraph(reportText)}
        </section>
        ${outcome && !reportText.includes(outcome) ? `<section class="analysis-section-card"><div class="section-title"><i data-lucide="${outcomeIcon}"></i><span>Prediction assessment</span></div>${formatAnalysisParagraph(outcome)}</section>` : ''}
        ${whyWrong && !reportText.includes(whyWrong) ? `<section class="analysis-section-card"><div class="section-title"><i data-lucide="list-checks"></i><span>What drove the outcome</span></div>${formatAnalysisParagraph(whyWrong)}</section>` : ''}
      `;
    } else {
      bodyEl.innerHTML = topHeroBanner || '<p style="color: var(--text-muted); text-align: center; padding: var(--sp-6);">No research available for this event yet.</p>';
    }
  }

  const modelEl = $('modal-model-name');
  if (modelEl) modelEl.textContent = 'AI research';

  const reanalyzeBtn = $('modal-reanalyze-btn');
  if (reanalyzeBtn) {
    reanalyzeBtn.innerHTML = `<i data-lucide="refresh-cw" style="width: 11px; height: 11px;"></i> ${isPast ? 'Re-run Post-Mortem' : 'Re-run Analysis'}`;
    reanalyzeBtn.onclick = async () => {
      closeAnalysisModal();
      await window.analyzeEvent(eventId);
      setTimeout(() => openAnalysisModal(eventId), 400);
    };
  }

  modal.classList.add('open');
  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: modal }); } catch (e) {}
  }
}

async function runPostMortem(eventId: string) {
  closeAnalysisModal();
  await window.analyzeEvent(eventId);
  setTimeout(() => openAnalysisModal(eventId), 400);
}

function initAnalysisModal() {
  const closeAnalysisBtn = $('close-analysis-modal');
  if (closeAnalysisBtn) closeAnalysisBtn.addEventListener('click', closeAnalysisModal);
  const modalCloseBtn = $('modal-close-btn');
  if (modalCloseBtn) modalCloseBtn.addEventListener('click', closeAnalysisModal);
  const analysisModal = $('analysis-detail-modal');
  if (analysisModal) {
    analysisModal.addEventListener('click', (e: any) => {
      if (e.target === analysisModal) closeAnalysisModal();
    });
  }
  $('modal-export-excel-btn')?.addEventListener('click', () => exportAnalysis('xlsx'));
  $('modal-export-pdf-btn')?.addEventListener('click', () => exportAnalysis('pdf'));
  window.viewEventAnalysis = openAnalysisModal;
  window.runPostMortem = runPostMortem;
}

export { closeAnalysisModal, initAnalysisModal };
