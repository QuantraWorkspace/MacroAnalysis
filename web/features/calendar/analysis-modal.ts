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

let lastFocusedBeforeModal: HTMLElement | null = null;

function closeAnalysisModal() {
  const m = $('analysis-detail-modal');
  if (m) {
    m.classList.remove('open');
    m.setAttribute?.('aria-hidden', 'true');
  }
  activeAnalysisEventId = null;
  activeAnalysisHasResearch = false;
  analysisModalRequest++;
  updateAnalysisExportButtons();
  if (lastFocusedBeforeModal && typeof lastFocusedBeforeModal.focus === 'function') {
    try { lastFocusedBeforeModal.focus(); } catch {}
  }
  lastFocusedBeforeModal = null;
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

function forecastMetaHtml(r: any): string {
  if (!r || typeof r !== 'object') return '';
  const chips: string[] = [];
  if (r.confidence && String(r.confidence).toLowerCase() !== 'abstain') {
    chips.push(`<span class="cal-conf-pip" data-conf="${escape(String(r.confidence).toLowerCase())}">${escape(String(r.confidence))} conf</span>`);
  }
  if (r.quantBaseline !== null && r.quantBaseline !== undefined) {
    const adj = Number(r.appliedAdjustment || 0);
    const adjText = adj !== 0 ? ` (${adj > 0 ? '+' : ''}${adj}${r.shockCategory ? ` ${r.shockCategory}` : ''})` : ' (0 adj)';
    chips.push(`<span class="cal-src-pill" data-kind="quant">Quant: ${escape(String(r.quantBaseline))}${escape(r.unit || '')}${escape(adjText)}</span>`);
  }
  const lines: string[] = [];
  if (chips.length) lines.push(`<div class="modal-meta-row">${chips.join('')}</div>`);
  const hasRange = r.rangeLow !== null && r.rangeLow !== undefined && r.rangeHigh !== null && r.rangeHigh !== undefined;
  if (hasRange) lines.push(`<small>Range ${escape(String(r.rangeLow))}–${escape(String(r.rangeHigh))}${escape(r.unit || '')}</small>`);
  if (r.frozenPrediction && r.predictedValue && r.frozenPrediction !== r.predictedValue) {
    lines.push(`<small>Frozen (scored): ${escape(r.frozenPrediction)} · Latest: ${escape(r.predictedValue)}</small>`);
  }
  if (r.hoursBeforeRelease !== null && r.hoursBeforeRelease !== undefined) {
    lines.push(`<small>${Number(r.hoursBeforeRelease).toFixed(1)}h before release</small>`);
  }
  return lines.join('');
}

function parseComparableValue(raw: any): { value: number; unit: string } | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number' && Number.isFinite(raw)) return { value: raw, unit: '' };
  const s = String(raw).trim();
  const m = s.match(/^([+-]?\$?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|[KkMmBbTt])?$/);
  if (!m) return null;
  const num = Number(m[1].replace(/[$,]/g, ''));
  if (!Number.isFinite(num)) return null;
  return { value: num, unit: (m[2] || '').toUpperCase() };
}

function forecastRangeStripHtml(ev: any, r: any, predValue: string): string {
  if (!r || typeof r !== 'object' || r.abstained) return '';
  const unit = String(r.unit || parseComparableValue(predValue)?.unit || parseComparableValue(ev?.consensus)?.unit || '').toUpperCase();
  const pick = (raw: any) => {
    const parsed = parseComparableValue(raw);
    if (!parsed) return null;
    if (unit && parsed.unit && parsed.unit !== unit) return null;
    return parsed.value;
  };
  const predNum = pick(predValue);
  const consNum = pick(ev?.consensus);
  const prevNum = pick(ev?.previous);
  const quantNum = typeof r.quantBaseline === 'number' && Number.isFinite(r.quantBaseline) ? r.quantBaseline : pick(r.quantBaseline);
  const lowNum = typeof r.rangeLow === 'number' && Number.isFinite(r.rangeLow) ? r.rangeLow : pick(r.rangeLow);
  const highNum = typeof r.rangeHigh === 'number' && Number.isFinite(r.rangeHigh) ? r.rangeHigh : pick(r.rangeHigh);
  const actNum = pick(ev?.actual);
  const dz = typeof r.deadZone === 'number' && Number.isFinite(r.deadZone) && r.deadZone > 0 ? r.deadZone : null;

  const vals = [predNum, consNum, prevNum, quantNum, lowNum, highNum, actNum].filter((v): v is number => v !== null);
  if (dz !== null && consNum !== null) vals.push(consNum - dz, consNum + dz);
  if (vals.length < 2) return '';

  const minRaw = Math.min(...vals);
  const maxRaw = Math.max(...vals);
  const span = Math.max(maxRaw - minRaw, Math.abs(maxRaw || 1) * 0.1, 0.2);
  const lo = minRaw - span * 0.12;
  const hi = maxRaw + span * 0.12;
  const xOf = (v: number) => 24 + ((v - lo) / (hi - lo)) * 552;
  const fmt = (v: number) => `${Number(v.toFixed(2))}${unit}`;

  const dzRect = dz !== null && consNum !== null
    ? `<rect x="${xOf(consNum - dz).toFixed(1)}" y="18" width="${Math.max(4, xOf(consNum + dz) - xOf(consNum - dz)).toFixed(1)}" height="20" rx="3" fill="var(--overlay-3)" stroke="var(--border-hover)" stroke-dasharray="3 2" />`
    : '';
  const rangeBar = lowNum !== null && highNum !== null && highNum >= lowNum
    ? `<rect x="${xOf(lowNum).toFixed(1)}" y="24" width="${Math.max(4, xOf(highNum) - xOf(lowNum)).toFixed(1)}" height="8" rx="4" fill="var(--accent-cyan-bg)" stroke="var(--accent-cyan-border)" />`
    : '';
  const markers: string[] = [];
  const legend: string[] = [];
  if (prevNum !== null) {
    const x = xOf(prevNum).toFixed(1);
    markers.push(`<circle cx="${x}" cy="28" r="4.5" fill="var(--text-muted)" />`);
    legend.push(`<span><i class="range-dot" style="background:var(--text-muted)"></i>Prev ${escape(fmt(prevNum))}</span>`);
  }
  if (consNum !== null) {
    const x = Number(xOf(consNum).toFixed(1));
    markers.push(`<polygon points="${x},21 ${x + 6},28 ${x},35 ${x - 6},28" fill="var(--text-highlight)" />`);
    legend.push(`<span><i class="range-dot" style="background:var(--text-highlight)"></i>Cons ${escape(fmt(consNum))}${dz !== null ? ` (±${dz} dead-zone)` : ''}</span>`);
  }
  if (quantNum !== null) {
    const x = Number(xOf(quantNum).toFixed(1));
    markers.push(`<rect x="${(x - 4.5).toFixed(1)}" y="23.5" width="9" height="9" rx="1.5" fill="var(--bullish)" />`);
    legend.push(`<span><i class="range-dot" style="background:var(--bullish)"></i>Quant ${escape(fmt(quantNum))}</span>`);
  }
  if (predNum !== null) {
    const x = xOf(predNum).toFixed(1);
    markers.push(`<circle cx="${x}" cy="28" r="6" fill="var(--accent-cyan)" stroke="var(--bg-card-solid)" stroke-width="1.5" />`);
    legend.push(`<span><i class="range-dot" style="background:var(--accent-cyan)"></i>Est ${escape(fmt(predNum))}</span>`);
  }
  if (actNum !== null) {
    const x = xOf(actNum).toFixed(1);
    markers.push(`<line x1="${x}" y1="12" x2="${x}" y2="44" stroke="var(--warn-dot, var(--neutral))" stroke-width="2" /><circle cx="${x}" cy="12" r="3.5" fill="var(--warn-dot, var(--neutral))" />`);
    legend.push(`<span><i class="range-dot" style="background:var(--warn-dot, var(--neutral))"></i>Actual ${escape(fmt(actNum))}</span>`);
  }

  const labelSummary = `Forecast scale from ${fmt(lo)} to ${fmt(hi)}`;
  return `
    <div class="modal-range-card">
      <div class="modal-range-head">
        <strong>Forecast positioning vs consensus</strong>
        <span>${lowNum !== null && highNum !== null ? `Scenario range ${escape(fmt(lowNum))} – ${escape(fmt(highNum))}` : 'Point positioning'}</span>
      </div>
      <svg class="modal-range-svg" viewBox="0 0 600 56" role="img" aria-label="${escape(labelSummary)}">
        <title>${escape(labelSummary)}</title>
        <line x1="24" y1="28" x2="576" y2="28" stroke="var(--border-hover)" stroke-width="2" stroke-linecap="round" />
        ${dzRect}
        ${rangeBar}
        ${markers.join('')}
        <text x="24" y="51" fill="var(--text-muted)" font-size="10">${escape(fmt(minRaw))}</text>
        <text x="576" y="51" text-anchor="end" fill="var(--text-muted)" font-size="10">${escape(fmt(maxRaw))}</text>
      </svg>
      <div class="modal-range-legend">${legend.join('')}</div>
    </div>
  `;
}

function formatInlineCitations(text: string, sourceById: Map<number, any>, crawlGrounded: boolean): string {
  const escaped = escape(text);
  if (!sourceById.size) return escaped;
  return escaped.replace(/\[(\d+)\]/g, (match, numStr) => {
    const id = Number(numStr);
    const src = sourceById.get(id);
    if (!src) return match;
    const agencyLabel = `[${id}] ${src.agency || (crawlGrounded ? 'Crawled source' : 'Search source')}`;
    return `<a href="${escape(src.url)}" target="_blank" rel="noopener noreferrer" class="citation-inline-badge" data-source-title="${escape(src.title || src.url)}" data-source-agency="${escape(agencyLabel)}" title="${escape(src.title || src.url)}">[${id}]</a>`;
  });
}

function whyEstimateCardHtml(ev: any, r: any, predValue: string, isPostRelease: boolean, sourceById: Map<number, any>, crawlGrounded: boolean): { html: string; shownWhyText: string } {
  if (isPostRelease || !r || typeof r !== 'object' || r.abstained) return { html: '', shownWhyText: '' };
  const hasQuant = r.quantBaseline !== null && r.quantBaseline !== undefined;
  const unit = String(r.unit || '');
  const rationale = String(r.estimateRationale || '').trim();
  const compRaw = String(r.componentBuildUp || '').trim();
  const adjVal = Number(r.appliedAdjustment || 0);
  const shockCat = String(r.shockCategory || 'none');
  const adjRationale = String(r.adjustmentRationale || '').trim();
  const drivers = Array.isArray(r.drivers) ? r.drivers.map((d: any) => String(d || '').trim()).filter(Boolean) : [];
  const quantDrivers = Array.isArray(r.quantDrivers) ? r.quantDrivers.filter((d: any) => d && (d.label || d.id)) : [];

  let fallbackText = '';
  if (!rationale) {
    if (compRaw && !/^Quant baseline:/i.test(compRaw)) {
      fallbackText = compRaw;
    } else if (Array.isArray(r.blocks)) {
      let inWhy = false;
      for (const b of r.blocks) {
        if (b?.kind === 'heading') {
          const h = String(b.text || '').toLowerCase();
          inWhy = h.includes('why this estimate') || h.includes('likely outcome');
          continue;
        }
        if (inWhy && b?.kind === 'paragraph' && String(b.text || '').trim()) {
          fallbackText = String(b.text).trim();
          break;
        }
      }
    }
  }
  const mainWhy = rationale || fallbackText;
  if (!mainWhy && !hasQuant && !drivers.length) return { html: '', shownWhyText: '' };

  const badgeText = hasQuant
    ? (adjVal !== 0 ? `Quant + ${shockCat} overlay` : 'Quant baseline · 0 shock adj')
    : 'Primary data + AI synthesis';

  const formulaHtml = hasQuant ? `
    <div class="why-formula-strip">
      <div class="why-formula-step">
        <span class="why-formula-label">Quant baseline</span>
        <strong>${escape(String(r.quantBaseline))}${escape(unit)}</strong>
      </div>
      <span class="why-formula-op">+</span>
      <div class="why-formula-step">
        <span class="why-formula-label">Macro shock overlay (${escape(shockCat)})</span>
        <strong>${adjVal > 0 ? '+' : ''}${escape(String(adjVal))}${escape(unit)}</strong>
      </div>
      <span class="why-formula-op">=</span>
      <div class="why-formula-step is-final">
        <span class="why-formula-label">Final estimate</span>
        <strong>${escape(predValue || `${r.quantBaseline}${unit}`)}</strong>
      </div>
    </div>
    <p class="why-adj-note">${
      adjVal !== 0 && adjRationale
        ? `<strong>Overlay rationale:</strong> ${formatInlineCitations(adjRationale, sourceById, crawlGrounded)}`
        : 'No documented macro shock (strike, weather, shutdown, tariff) warranted deviating from the quantitative baseline.'
    }</p>
  ` : '';

  const modelMetaBits: string[] = [];
  if (r.quantModelType) modelMetaBits.push(String(r.quantModelType).replace(/_/g, ' '));
  if (r.quantBaselineMean !== null && r.quantBaselineMean !== undefined) modelMetaBits.push(`Anchor ${r.quantBaselineMean}${unit}`);
  if (r.quantOosMae !== null && r.quantOosMae !== undefined) modelMetaBits.push(`OOS MAE ${Number(r.quantOosMae).toFixed(2)}${unit}`);

  const quantTableHtml = quantDrivers.length ? `
    <div class="why-quant-table-wrap">
      <div class="why-quant-table-head">
        <span>Quantitative model inputs</span>
        ${modelMetaBits.length ? `<small>${escape(modelMetaBits.join(' · '))}</small>` : ''}
      </div>
      <table class="why-quant-table">
        <thead>
          <tr><th>Input</th><th>Value</th><th>Weight</th><th>Impact</th></tr>
        </thead>
        <tbody>
          ${quantDrivers.map((d: any) => {
            const contrib = typeof d.contribution === 'number' && Number.isFinite(d.contribution) ? d.contribution : null;
            const tone = contrib === null || Math.abs(contrib) < 1e-6 ? 'neutral' : contrib > 0 ? 'up' : 'down';
            const contribStr = contrib === null ? '—' : `${contrib > 0 ? '+' : ''}${contrib.toFixed(3)}`;
            const betaStr = typeof d.beta === 'number' && Number.isFinite(d.beta) ? d.beta.toFixed(2) : '—';
            const valStr = d.value !== null && d.value !== undefined ? String(d.value) : '—';
            return `<tr>
              <td><span class="why-drv-label">${escape(d.label || d.id)}</span>${d.id ? ` <code class="why-drv-id">${escape(d.id)}</code>` : ''}</td>
              <td class="num">${escape(valStr)}</td>
              <td class="num">${escape(betaStr)}</td>
              <td class="num why-impact" data-tone="${tone}">${escape(contribStr)}</td>
            </tr>`;
          }).join('')}
        </tbody>
      </table>
    </div>
  ` : '';

  const driversPreviewHtml = (!mainWhy && drivers.length) ? `
    <ul class="why-driver-list">
      ${drivers.slice(0, 3).map((d: string) => `<li>${formatInlineCitations(d, sourceById, crawlGrounded)}</li>`).join('')}
    </ul>
  ` : '';

  const prevNote = (!mainWhy && !quantDrivers.length && hasQuant && ev?.previous)
    ? `<p class="why-estimate-copy">Anchored on the quantitative nowcaster baseline (${escape(String(r.quantBaseline))}${escape(unit)}) relative to the previous release (${escape(String(ev.previous))}). Re-run analysis to generate the full model driver breakdown and plain-English rationale.</p>`
    : '';

  const html = `
    <section class="analysis-section-card why-estimate-card">
      <div class="section-title">
        <i data-lucide="sparkles"></i>
        <span>Why this estimate${predValue ? ` · ${escape(predValue)}` : ''}</span>
        <span class="why-method-pill">${escape(badgeText)}</span>
      </div>
      ${mainWhy ? `<p class="why-estimate-copy">${formatInlineCitations(mainWhy, sourceById, crawlGrounded)}</p>` : prevNote}
      ${formulaHtml}
      ${quantTableHtml}
      ${driversPreviewHtml}
    </section>
  `;
  return { html, shownWhyText: mainWhy };
}

function goldPlaybookHtml(r: any): string {
  if (!r || typeof r !== 'object') return '';
  const gc = r.goldConditional && typeof r.goldConditional === 'object' ? r.goldConditional : {};
  const above = r.goldIfAbove || gc.ifAbove || '';
  const below = r.goldIfBelow || gc.ifBelow || '';
  const trans = gc.transmission || '';
  if (!above && !below) return '';
  const dirAttr = (val: string) => /bullish|up/i.test(val) ? 'bullish' : /bearish|down/i.test(val) ? 'bearish' : 'neutral';
  return `
    <section class="analysis-section-card">
      <div class="section-title">
        <i data-lucide="coins"></i>
        <span>Conditional Gold Playbook · XAU/USD</span>
      </div>
      <div class="gold-playbook-grid">
        <div class="gold-playbook-card" data-dir="${dirAttr(above)}">
          <div class="gold-playbook-label">If release prints above consensus</div>
          <div class="gold-playbook-call">${escape(above || '—')}</div>
        </div>
        <div class="gold-playbook-card" data-dir="${dirAttr(below)}">
          <div class="gold-playbook-label">If release prints below consensus</div>
          <div class="gold-playbook-call">${escape(below || '—')}</div>
        </div>
      </div>
      ${trans ? `<p class="gold-playbook-copy">${escape(trans)}</p>` : ''}
    </section>
  `;
}

function isCrawlGroundedReport(r: any): boolean {
  if (!r || typeof r !== 'object') return false;
  return !!(r.crawlUsed || (Array.isArray(r.sources) && r.sources.some((s: any) => s?.evidence === 'crawled source')));
}

function modalProvenanceText(r: any): string {
  if (!r || typeof r !== 'object') return 'AI research';
  const parts: string[] = [];
  if (r.quantBaseline !== null && r.quantBaseline !== undefined) parts.push('Quant nowcaster');
  if (r.model) parts.push(String(r.model));
  if (Number(r.ensembleN) > 1) parts.push(`${r.ensembleN}-run median`);
  if (isCrawlGroundedReport(r)) {
    const count = (Array.isArray(r.sources) && r.sources.length) ? r.sources.length : Number(r.crawledCount || 0);
    parts.push(count > 0 ? `${count} crawled source${count === 1 ? '' : 's'}` : 'Local crawl');
  }
  if (Array.isArray(r.leadingInputs) && r.leadingInputs.length) {
    parts.push(`${r.leadingInputs.length} FRED input${r.leadingInputs.length === 1 ? '' : 's'}`);
  }
  return parts.length ? parts.join(' · ') : 'AI research';
}

function realizedGoldModalHtml(r: any): string {
  const mv = r?.realizedGoldMoves;
  if (!mv || typeof mv !== 'object') return '';
  const parts: string[] = [];
  for (const w of ['15m', '60m']) {
    const item = mv[w];
    if (item && item.pct !== null && item.pct !== undefined) {
      parts.push(`${w}: ${item.pct > 0 ? '+' : ''}${Number(item.pct).toFixed(2)}%`);
    }
  }
  return parts.length ? `<small>Realized XAU/USD · ${escape(parts.join(' · '))}</small>` : '';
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
    const metaHtml = forecastMetaHtml(r);
    const goldMovesHtml = realizedGoldModalHtml(r);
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
          ${metaHtml}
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
          ${goldMovesHtml}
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
          ${metaHtml}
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
      const rangeVisualHtml = forecastRangeStripHtml(ev, r, predValue);
      const playbookHtml = goldPlaybookHtml(r);
      const crawlGrounded = isCrawlGroundedReport(r);
      const sourceById = new Map<number, any>(
        Array.isArray(r.sources)
          ? r.sources.filter((s: any) => s && Number.isInteger(Number(s.id)) && /^https?:\/\//i.test(s.url)).map((s: any) => [Number(s.id), s])
          : []
      );
      const whyCard = whyEstimateCardHtml(ev, r, predValue, isPostRelease, sourceById, crawlGrounded);
      let sectionsHtml = topHeroBanner + rangeVisualHtml + `<p class="mc-meta analysis-check">${checkSummary(r.check, 'paragraphs')}</p>` + whyCard.html + playbookHtml;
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
          // Avoid repeating the top "Why this estimate" hero card verbatim if already displayed above.
          const isDupWhySection = whyCard.shownWhyText
            && /^why this estimate$/i.test(currentSectionTitle.trim())
            && currentParagraphs.every(p => {
              const t = String(p.text || '').trim();
              return !t || t === whyCard.shownWhyText || /^Macro shock overlay|^No documented macro shock|^Quantitative baseline/i.test(t);
            });
          if (isDupWhySection) {
            currentParagraphs = [];
            return;
          }
          const isSourceSection = currentSectionTitle.toLowerCase().includes('sources and indicators') || currentSectionTitle.toLowerCase().includes('indicators analyzed');
          const isMathSection = currentSectionTitle.toLowerCase().includes('quantitative component') || currentSectionTitle.toLowerCase().includes('component build-up') || currentSectionTitle.toLowerCase().includes('mathematical');
          const checkedCount = currentParagraphs.filter(p => p.status === 'checked').length;
          const estimateCount = currentParagraphs.filter(p => p.status === 'estimate').length;
          const uncheckedCount = currentParagraphs.length - checkedCount - estimateCount;
          const sectionStatus = uncheckedCount === 0 && checkedCount > 0 ? 'checked' : estimateCount === currentParagraphs.length ? 'estimate' : 'mixed';
          const sectionBadgeLabel = sectionStatus === 'checked' ? `✓ ${checkedCount}/${currentParagraphs.length} verified`
            : sectionStatus === 'estimate' ? 'Estimate'
              : `${checkedCount}/${currentParagraphs.length} verified`;
          sectionsHtml += `
            <section class="analysis-section-card${isSourceSection ? ' analysis-source-section' : isMathSection ? ' analysis-math-section' : ''}">
              <div class="section-title">
                <i data-lucide="${currentSectionIcon}"></i>
                <span>${escape(sanitizeEngineText(currentSectionTitle))}</span>
                <span class="section-check-pill" data-status="${sectionStatus}">${escape(sectionBadgeLabel)}</span>
              </div>
              ${currentParagraphs.map(p => {
                const citationIds = Array.isArray(p.citations) ? p.citations.filter(c => Number.isInteger(c) && c > 0) : [];
                const cits = r.evidenceVersion === 1 && r.groundingStatus === 'grounded' && citationIds.length > 0
                  ? ` ${citationIds.map(c => {
                    const src = sourceById.get(c);
                    if (src) {
                      const agencyLabel = `[${c}] ${src.agency || (crawlGrounded ? 'Crawled source' : 'Search source')}`;
                      return `<a href="${escape(src.url)}" target="_blank" rel="noopener noreferrer" class="citation-inline-badge" data-source-title="${escape(src.title || src.url)}" data-source-agency="${escape(agencyLabel)}" title="${escape(src.title || src.url)}">[${c}]</a>`;
                    }
                    return `<span class="citation-inline-badge">[${c}]</span>`;
                  }).join(' ')}`
                  : '';
                const needsInlineMark = p.status === 'unchecked' && p.why && !/^Interpretation/i.test(p.why);
                const tail = needsInlineMark ? ` ${claimTail(p.status, p.why, citationIds.length ? (crawlGrounded ? 'crawled source' : 'web source') : 'figures: app data')}` : '';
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
              <span>${crawlGrounded ? 'Crawled sources' : 'Search references'} · ${r.sources.length}</span>
            </div>
            <div class="analysis-citation-list">
              ${r.sources.filter((s: any) => s && /^https?:\/\//i.test(s.url)).map((s: any) => `
                <a href="${escape(s.url)}" target="_blank" rel="noopener noreferrer" class="analysis-citation-link">
                  <div class="analysis-citation-copy">
                    <span class="citation-agency-badge">[${escape(s.id)}] ${escape(s.agency || (crawlGrounded ? 'Crawled source' : 'Search source'))}</span>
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
  if (modelEl) modelEl.textContent = modalProvenanceText(r);

  const reanalyzeBtn = $('modal-reanalyze-btn');
  if (reanalyzeBtn) {
    reanalyzeBtn.innerHTML = `<i data-lucide="refresh-cw" style="width: 11px; height: 11px;"></i> ${isPast ? 'Re-run Post-Mortem' : 'Re-run Analysis'}`;
    reanalyzeBtn.onclick = async () => {
      closeAnalysisModal();
      await window.analyzeEvent(eventId, { force: true });
    };
  }

  const activeEl = typeof document !== 'undefined' ? (document.activeElement as any) : null;
  lastFocusedBeforeModal = activeEl && typeof activeEl.focus === 'function' ? activeEl : null;
  modal.removeAttribute?.('aria-hidden');
  modal.classList.add('open');
  const closeBtn = $('close-analysis-modal');
  if (closeBtn && typeof closeBtn.focus === 'function') {
    try { closeBtn.focus(); } catch {}
  }
  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: modal }); } catch (e) {}
  }
}

async function runPostMortem(eventId: string) {
  closeAnalysisModal();
  await window.analyzeEvent(eventId, { force: true });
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
