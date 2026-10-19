// @ts-nocheck
import { $ } from '../core/dom';
import { clamp } from '../core/format';
import { state } from '../core/state';
import { computeMacroCalculations } from '../macro/calculations';

function renderQuadrantChart(gx, iy) {
  const root = $('quadrant-chart');
  if (!root) return;

  if (gx === undefined || iy === undefined) {
    const calc = computeMacroCalculations();
    gx = calc.growthAvg;
    iy = calc.inflAvg;
  }

  const w = root.clientWidth || 400;
  const h = 330;
  const pad = 42;
  const midX = w / 2;
  const midY = h / 2;

  const toX = val => midX + (clamp(val, -10, 10) / 10) * (midX - pad);
  const toY = val => midY - (clamp(val, -10, 10) / 10) * (midY - pad);

  const ptX = toX(gx);
  const ptY = toY(iy);

  // Trailing 3-month vector trail
  const prevGx = clamp(gx - 0.9, -9, 9);
  const prevIy = clamp(iy - 1.4, -9, 9);
  const prevX = toX(prevGx);
  const prevY = toY(prevIy);

  root.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" style="display:block;">
      <defs>
        <radialGradient id="ptGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#00d2ff" stop-opacity="0.9"/>
          <stop offset="100%" stop-color="#00d2ff" stop-opacity="0"/>
        </radialGradient>
        <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#00d2ff" />
        </marker>
      </defs>

      <!-- Quadrant Background Zones -->
      <!-- Q2: Stagflation (Top Left) -->
      <rect x="${pad}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(244, 63, 94, 0.08)" rx="4" />
      <text x="${pad + 12}" y="${pad + 20}" fill="var(--bearish)" font-size="11" font-weight="800">Q2: STAGFLATION</text>
      <text x="${pad + 12}" y="${pad + 34}" fill="var(--text-muted)" font-size="9.5">Growth decelerating · Inflation sticky</text>

      <!-- Q1: Reflation (Top Right) -->
      <rect x="${midX}" y="${pad}" width="${midX - pad}" height="${midY - pad}" fill="rgba(16, 185, 129, 0.08)" rx="4" />
      <text x="${w - pad - 12}" y="${pad + 20}" text-anchor="end" fill="var(--bullish)" font-size="11" font-weight="800">Q1: REFLATION</text>
      <text x="${w - pad - 12}" y="${pad + 34}" text-anchor="end" fill="var(--text-muted)" font-size="9.5">Growth expanding · Pricing power</text>

      <!-- Q3: Deflation (Bottom Left) -->
      <rect x="${pad}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(168, 85, 247, 0.08)" rx="4" />
      <text x="${pad + 12}" y="${h - pad - 22}" fill="var(--accent-purple)" font-size="11" font-weight="800">Q3: DEFLATION</text>
      <text x="${pad + 12}" y="${h - pad - 10}" fill="var(--text-muted)" font-size="9.5">Contraction · Aggressive easing</text>

      <!-- Q4: Goldilocks (Bottom Right) -->
      <rect x="${midX}" y="${midY}" width="${midX - pad}" height="${midY - pad}" fill="rgba(0, 210, 255, 0.08)" rx="4" />
      <text x="${w - pad - 12}" y="${h - pad - 22}" text-anchor="end" fill="var(--accent-cyan)" font-size="11" font-weight="800">Q4: GOLDILOCKS</text>
      <text x="${w - pad - 12}" y="${h - pad - 10}" text-anchor="end" fill="var(--text-muted)" font-size="9.5">Growth robust · Inflation easing</text>

      <!-- Center Crosshair Axes -->
      <line x1="${pad}" y1="${midY}" x2="${w - pad}" y2="${midY}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>
      <line x1="${midX}" y1="${pad}" x2="${midX}" y2="${h - pad}" stroke="var(--chart-crosshair)" stroke-width="1.5" stroke-dasharray="3 3"/>

      <!-- Axis Labels -->
      <text x="${w - pad}" y="${midY - 8}" text-anchor="end" fill="var(--text-secondary)" font-size="10" font-weight="700">Growth (+)</text>
      <text x="${pad}" y="${midY - 8}" text-anchor="start" fill="var(--text-secondary)" font-size="10" font-weight="700">Growth (-)</text>
      <text x="${midX + 8}" y="${pad + 14}" fill="var(--text-secondary)" font-size="10" font-weight="700">Inflation (+)</text>
      <text x="${midX + 8}" y="${h - pad - 6}" fill="var(--text-secondary)" font-size="10" font-weight="700">Inflation (-)</text>

      <!-- Trailing Vector (3M ago -> Now) -->
      <line x1="${prevX}" y1="${prevY}" x2="${ptX}" y2="${ptY}" stroke="#00d2ff" stroke-width="2.5" stroke-dasharray="4 3" marker-end="url(#arrow)" opacity="0.8"/>
      <circle cx="${prevX}" cy="${prevY}" r="4" fill="#64748b"/>
      <text x="${prevX}" y="${prevY - 8}" text-anchor="middle" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">3M Ago</text>

      <!-- Current Coordinate Point with Pulse Glow -->
      <circle cx="${ptX}" cy="${ptY}" r="18" fill="url(#ptGlow)"/>
      <circle cx="${ptX}" cy="${ptY}" r="6.5" fill="#00d2ff" stroke="#ffffff" stroke-width="2"/>
      <text x="${ptX}" y="${ptY - 12}" text-anchor="middle" fill="var(--text-highlight)" font-size="11" font-weight="800" font-family="var(--font-mono)">${state.simActive ? 'SIM' : 'NOW'}</text>
    </svg>
  `;
}

export { renderQuadrantChart };
