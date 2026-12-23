import { $ } from '../../core/dom';
import { clamp } from '../../core/format';
import { state } from '../../core/state';
import { computeMacroCalculations } from '../macro/calculations';
import { CHART_COLORS } from '../../core/config';

let resizeObserver: ResizeObserver | undefined;

function renderQuadrantChart(gx: any, iy: any) {
  const root = $('quadrant-chart');
  if (!root) return;

  if (gx === undefined || iy === undefined) {
    const calc = computeMacroCalculations();
    gx = calc.growthAvg;
    iy = calc.inflAvg;
  }

  const w = root.clientWidth || 400;
  if (!resizeObserver && typeof ResizeObserver !== 'undefined') {
    let lastWidth = root.clientWidth;
    resizeObserver = new ResizeObserver(() => {
      const width = root.clientWidth;
      if (width === lastWidth) return;
      lastWidth = width;
      if (width > 0) renderQuadrantChart(state.simActive ? state.simGrowth : undefined, state.simActive ? state.simInfl : undefined);
    });
    resizeObserver.observe(root);
  }
  const compact = w < 560;
  const h = 320;
  const pad = w < 360 ? 18 : compact ? 30 : 38;
  const labelSize = w < 360 ? 10 : compact ? 12 : 14;
  const midX = w / 2;
  const midY = h / 2;

  const toX = (val: any) => midX + (clamp(val, -10, 10) / 10) * (midX - pad);
  const toY = (val: any) => midY - (clamp(val, -10, 10) / 10) * (midY - pad);

  const ptX = toX(gx);
  const ptY = toY(iy);

  // Trailing 3-month vector trail
  const prevGx = clamp(gx - 0.9, -9, 9);
  const prevIy = clamp(iy - 1.4, -9, 9);
  const prevX = toX(prevGx);
  const prevY = toY(prevIy);

  root.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" role="img" aria-label="Growth and inflation regime matrix. Growth score ${gx.toFixed(1)}, inflation score ${iy.toFixed(1)}${state.simActive ? ', simulated scenario' : ''}." style="display:block;">
      <defs>
        <radialGradient id="ptGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="${CHART_COLORS.accent}" stop-opacity="0.9"/>
          <stop offset="100%" stop-color="${CHART_COLORS.accent}" stop-opacity="0"/>
        </radialGradient>
        <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="${CHART_COLORS.accent}" />
        </marker>
      </defs>

      <!-- Quadrant Background Zones -->
      <!-- Q2: Stagflation (Top Left) -->
      <rect x="${pad}" y="${pad}" width="${midX - pad}" height="${midY - pad}" style="fill:var(--bearish-bg)" rx="4" />
      <text x="${pad + 12}" y="${pad + 20}" fill="var(--bearish)" font-size="${labelSize}" font-weight="600">Q2 · Stagflation</text>
      ${compact ? '' : `<text x="${pad + 12}" y="${pad + 38}" fill="var(--text-muted)" font-size="11">Growth cooling · Inflation rising</text>`}

      <!-- Q1: Reflation (Top Right) -->
      <rect x="${midX}" y="${pad}" width="${midX - pad}" height="${midY - pad}" style="fill:var(--bullish-bg)" rx="4" />
      <text x="${w - pad - 12}" y="${pad + 20}" text-anchor="end" fill="var(--bullish)" font-size="${labelSize}" font-weight="600">Q1 · Reflation</text>
      ${compact ? '' : `<text x="${w - pad - 12}" y="${pad + 38}" text-anchor="end" fill="var(--text-muted)" font-size="11">Growth expanding · Pricing power</text>`}

      <!-- Q3: Deflation (Bottom Left) -->
      <rect x="${pad}" y="${midY}" width="${midX - pad}" height="${midY - pad}" style="fill:var(--overlay-2)" rx="4" />
      <text x="${pad + 12}" y="${h - pad - 26}" fill="var(--accent-purple)" font-size="${labelSize}" font-weight="600">Q3 · Deflation</text>
      ${compact ? '' : `<text x="${pad + 12}" y="${h - pad - 10}" fill="var(--text-muted)" font-size="11">Contraction · Inflation easing</text>`}

      <!-- Q4: Goldilocks (Bottom Right) -->
      <rect x="${midX}" y="${midY}" width="${midX - pad}" height="${midY - pad}" style="fill:var(--accent-tint-2)" rx="4" />
      <text x="${w - pad - 12}" y="${h - pad - 26}" text-anchor="end" fill="var(--accent-cyan)" font-size="${labelSize}" font-weight="600">Q4 · Goldilocks</text>
      ${compact ? '' : `<text x="${w - pad - 12}" y="${h - pad - 10}" text-anchor="end" fill="var(--text-muted)" font-size="11">Growth robust · Inflation easing</text>`}

      <!-- Center Crosshair Axes -->
      <line x1="${pad}" y1="${midY}" x2="${w - pad}" y2="${midY}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>
      <line x1="${midX}" y1="${pad}" x2="${midX}" y2="${h - pad}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>

      <!-- Axis Labels -->
      <text x="${w - pad}" y="${midY - 8}" text-anchor="end" fill="var(--text-secondary)" font-size="12" font-weight="700">Growth (+)</text>
      <text x="${pad}" y="${midY - 8}" text-anchor="start" fill="var(--text-secondary)" font-size="12" font-weight="700">Growth (-)</text>
      <text x="${midX}" y="${pad - 8}" text-anchor="middle" fill="var(--text-secondary)" font-size="13" font-weight="700">Inflation (+)</text>
      <text x="${midX}" y="${h - pad + 18}" text-anchor="middle" fill="var(--text-secondary)" font-size="13" font-weight="700">Inflation (-)</text>

      <!-- Trailing Vector (3M ago -> Now) -->
      <line x1="${prevX}" y1="${prevY}" x2="${ptX}" y2="${ptY}" stroke="${CHART_COLORS.accent}" stroke-width="2.5" stroke-dasharray="4 3" marker-end="url(#arrow)" opacity="0.8"/>
      <circle cx="${prevX}" cy="${prevY}" r="4" fill="${CHART_COLORS.pastPoint}"/>
      <text x="${prevX}" y="${prevY - 8}" text-anchor="middle" fill="${CHART_COLORS.label}" font-size="12" font-family="var(--font-mono)">3M Ago</text>

      <!-- Current Coordinate Point with Pulse Glow -->
      <circle cx="${ptX}" cy="${ptY}" r="18" fill="url(#ptGlow)"/>
      <circle cx="${ptX}" cy="${ptY}" r="6.5" fill="${CHART_COLORS.accent}" stroke="${CHART_COLORS.outline}" stroke-width="2"/>
      <text x="${ptX}" y="${ptY - 12}" text-anchor="middle" fill="var(--text-highlight)" font-size="13" font-weight="800" font-family="var(--font-mono)">${state.simActive ? 'SIM' : 'NOW'}</text>
    </svg>
  `;
}

export { renderQuadrantChart };
