import { escape } from '../../core/format';

/** Compact qualitative / long forecasts for the calendar cell (full text stays in tooltips). */
function compactPredictedDisplay(value: string): string {
  const v = value.trim();
  if (!v) return '';
  if (/\bhawkish\b/i.test(v)) return 'Hawkish';
  if (/\bdovish\b/i.test(v)) return 'Dovish';
  if (v.length <= 28) return v;
  const token = v.match(/^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/);
  if (token?.[1]) return token[1].trim();
  return `${v.slice(0, 24).trimEnd()}…`;
}

function extractPredictedValue(r: any): string {
  if (!r) return '';
  if (r.predictedValue && typeof r.predictedValue === 'string') {
    return compactPredictedDisplay(r.predictedValue);
  }
  if (Array.isArray(r.blocks)) {
    for (let i = 0; i < r.blocks.length; i++) {
      const b = r.blocks[i];
      if (b && b.kind === 'heading' && /exact|prediction|forecast/i.test(b.text || '')) {
        const nextB = r.blocks[i + 1];
        if (nextB && nextB.kind === 'paragraph' && nextB.text) {
          const val = nextB.text.replace(/^(?:exact\s*(?:prediction|value|forecast)\s*:?\s*)/i, '').trim();
          const token = val.match(/^([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/);
          if (token && token[1]) return token[1].trim();
          if (val.length < 25) return compactPredictedDisplay(val);
        }
      }
    }
    for (const b of r.blocks) {
      if (b && b.kind === 'paragraph' && b.text) {
        const m = b.text.match(/(?:centers near|estimate of|estimate is|forecast of|forecast is|point estimate of|estimate centers near)\s+([+-]?\d+(?:\.\d+)?\s*(?:%|[KkMmBbTt]|B|M|K)?)/i);
        if (m && m[1]) return m[1].trim();
        if (/\bhawkish(?:\s+bias)?\b/i.test(b.text)) return 'Hawkish';
        if (/\bdovish(?:\s+bias)?\b/i.test(b.text)) return 'Dovish';
      }
    }
  }
  return '';
}

function extractGoldDirection(r: any): string {
  if (!r) return '';
  if (r.goldDirection && typeof r.goldDirection === 'string') {
    return r.goldDirection.trim();
  }
  if (Array.isArray(r.blocks)) {
    for (let i = 0; i < r.blocks.length; i++) {
      const b = r.blocks[i];
      if (b && b.kind === 'heading' && /gold/i.test(b.text || '')) {
        for (let j = i + 1; j < Math.min(i + 3, r.blocks.length); j++) {
          const nextB = r.blocks[j];
          if (nextB && nextB.kind === 'paragraph' && nextB.text) {
            const val = nextB.text.toLowerCase();
            if (/\b(?:bullish|up|rally|higher|gain)\b/i.test(val)) return 'Bullish (Up)';
            if (/\b(?:bearish|down|drop|lower|fall)\b/i.test(val)) return 'Bearish (Down)';
            if (/\b(?:neutral|sideways|range)\b/i.test(val)) return 'Neutral';
          }
        }
      }
    }
    for (const b of r.blocks) {
      if (b && b.kind === 'paragraph' && b.text) {
        const val = b.text.toLowerCase();
        if (/\b(?:weaker usd|weigh on the usd|pressuring the dollar|rate cuts|softer dollar|dovish)\b/i.test(val)) {
          return 'Bullish (Up)';
        }
        if (/\b(?:supportive catalyst for the us dollar|boost the usd|hawkish|pushing treasury yields higher|stronger dollar)\b/i.test(val)) {
          return 'Bearish (Down)';
        }
      }
    }
  }
  return '';
}

function formatResearchContent(data: any): string {
  if (!data) return 'No pre-release analysis generated yet.';
  if (typeof data === 'string') return escape(data);

  const r = (data && data.research) ? data.research : data;
  if (!r) return 'No pre-release analysis generated yet.';
  if (typeof r === 'string') return escape(r);
  if (r.prediction && typeof r.prediction === 'string') return escape(r.prediction);

  if (Array.isArray(r.blocks) && r.blocks.length > 0) {
    let scenario = '';
    let usdImpact = '';
    const otherPoints: string[] = [];

    let currentSection = '';
    for (const b of r.blocks) {
      if (!b) continue;
      if (b.kind === 'heading') {
        currentSection = (b.text || '').toLowerCase();
      } else if (b.kind === 'paragraph') {
        const t = (b.text || '').trim();
        if (!t) continue;
        if (currentSection.includes('likely') || currentSection.includes('outcome') || currentSection.includes('estimate') || currentSection.includes('forecast')) {
          scenario = scenario ? `${scenario} ${t}` : t;
        } else if (currentSection.includes('usd') || currentSection.includes('dollar') || currentSection.includes('impact') || currentSection.includes('mean')) {
          usdImpact = usdImpact ? `${usdImpact} ${t}` : t;
        } else {
          otherPoints.push(t);
        }
      }
    }

    if (scenario || usdImpact) {
      return `
        ${scenario ? `<div style="margin-bottom: var(--sp-2); line-height: var(--lh-body);"><strong style="color: var(--text-highlight);">Forecast:</strong> ${escape(scenario)}</div>` : ''}
        ${usdImpact ? `<div style="line-height: var(--lh-body);"><strong style="color: var(--accent-cyan);">USD Impact:</strong> ${escape(usdImpact)}</div>` : ''}
      `;
    }

    // Fallback: render first 2 paragraphs
    const paragraphs = r.blocks.filter((b: any) => b && b.kind === 'paragraph' && b.text).map((b: any) => b.text.trim());
    if (paragraphs.length > 0) {
      return `<div style="line-height: var(--lh-body); color: var(--text-main);">${escape(paragraphs.slice(0, 2).join(' '))}</div>`;
    }
  }

  const fallback = r.summary || r.text || '';
  if (fallback) return escape(fallback);
  return 'Analysis completed.';
}

function extractActualValue(r: any): string {
  if (!r) return '';
  const numericValue = (value: string): string => {
    const token = value.trim().replace(/^[*`"']+/, '').match(/^([+-]?\$?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|[KkMmBbTt])?)(?=\s|$|[.,;(])/);
    return token ? token[1].trim() : '';
  };
  if (typeof r.actualValue === 'string') {
    const value = numericValue(r.actualValue);
    if (value) return value;
  }
  if (Array.isArray(r.blocks)) {
    for (const b of r.blocks) {
      if (b && b.kind === 'paragraph' && b.text) {
        const m = b.text.match(/(?:Official Actual Value|Actual Released Value|Actual Value|Actual Result)[*]*\s*:\s*([^\n]+)/i);
        if (m && m[1]) {
          const value = numericValue(m[1]);
          if (value) return value;
        }
      }
    }
  }
  return '';
}

function extractPredictionOutcome(r: any): string {
  if (!r) return '';
  if (r.predictionOutcome && typeof r.predictionOutcome === 'string') return r.predictionOutcome.trim();
  if (Array.isArray(r.blocks)) {
    for (const b of r.blocks) {
      if (b && b.kind === 'paragraph' && b.text) {
        const m = b.text.match(/(?:Prediction Outcome|Outcome)\s*:\s*([^\n*]+)/i);
        if (m && m[1]) return m[1].trim().slice(0, 100);
      }
    }
  }
  return '';
}

function predictionOutcomeTone(outcome: string): 'correct' | 'incorrect' | 'unclear' {
  const verdict = outcome.trim().replace(/^[\s*`"'\[\]-]+/, '').toLowerCase();
  // Read the verdict, not later references to a missed consensus or another forecast.
  if (/^(?:partially|partly|mostly|mixed|directionally|close|insufficient|unknown|unverified|pending)\b/.test(verdict)
    || /^(?:accurate|correct|right|matched)\s+(?:but|only|directionally|in direction)\b/.test(verdict)) return 'unclear';
  if (/^(?:inaccurate|incorrect|wrong|missed|failed|not (?:accurate|correct|right|matched)|did not match|didn't match)\b/.test(verdict)) return 'incorrect';
  if (/^(?:accurate|correct|right|matched|exact match|exactly matched|on target|successful)\b/.test(verdict)) return 'correct';
  return 'unclear';
}

function extractWhyWrong(r: any): string {
  if (!r) return '';
  if (r.whyWrong && typeof r.whyWrong === 'string') return r.whyWrong.trim();
  if (Array.isArray(r.blocks)) {
    for (let i = 0; i < r.blocks.length; i++) {
      const b = r.blocks[i];
      if (b && b.kind === 'heading' && /why.*wrong|post-mortem/i.test(b.text || '')) {
        const paras: string[] = [];
        for (let j = i + 1; j < Math.min(i + 6, r.blocks.length); j++) {
          const nextB = r.blocks[j];
          if (nextB && nextB.kind === 'paragraph' && nextB.text) {
            paras.push(nextB.text.trim());
          } else if (nextB && nextB.kind === 'heading') {
            break;
          }
        }
        if (paras.length > 0) return paras.join(' ');
      }
    }
  }
  return '';
}

export { extractActualValue, extractGoldDirection, extractPredictedValue, extractPredictionOutcome, extractWhyWrong, predictionOutcomeTone };
