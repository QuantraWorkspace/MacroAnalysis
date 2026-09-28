'use client';

import React from 'react';
import { Compass, Info } from 'lucide-react';
import { MacroRegimeResult } from '@/types/macro';

interface MacroRegimeChartProps {
  regime: MacroRegimeResult;
}

export default function MacroRegimeChart({ regime }: MacroRegimeChartProps) {
  const w = 360;
  const h = 300;
  const pad = 36;
  const midX = w / 2;
  const midY = h / 2;

  const clampVal = (v: number) => Math.max(-10, Math.min(10, v));
  const toX = (val: number) => midX + (clampVal(val) / 10) * (midX - pad);
  const toY = (val: number) => midY - (clampVal(val) / 10) * (midY - pad);

  const ptX = toX(regime.coordinates.growth);
  const ptY = toY(regime.coordinates.inflation);

  const prevX = toX(regime.prevCoordinates.growth);
  const prevY = toY(regime.prevCoordinates.inflation);

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      <div className="regime-svg-box">
        <svg viewBox={`0 0 ${w} ${h}`} width="100%" height="100%" style={{ display: 'block' }}>
          <defs>
            <radialGradient id="ptGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#06b6d4" stopOpacity="0.8" />
              <stop offset="100%" stopColor="#06b6d4" stopOpacity="0" />
            </radialGradient>
            <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#06b6d4" />
            </marker>
          </defs>

          {/* Quadrant Background Zones */}
          {/* Q2: Stagflation (Top Left) */}
          <rect x={pad} y={pad} width={midX - pad} height={midY - pad} fill="rgba(244, 63, 94, 0.05)" />
          <text x={pad + 10} y={pad + 18} fill="var(--color-bearish)" fontSize="11" fontWeight="700">Q2: STAGFLATION</text>
          <text x={pad + 10} y={pad + 32} fill="var(--text-muted)" fontSize="9">Growth (-) / Inflation (+)</text>

          {/* Q1: Reflation (Top Right) */}
          <rect x={midX} y={pad} width={midX - pad} height={midY - pad} fill="rgba(16, 185, 129, 0.05)" />
          <text x={w - pad - 10} y={pad + 18} textAnchor="end" fill="var(--color-bullish)" fontSize="11" fontWeight="700">Q1: REFLATION</text>
          <text x={w - pad - 10} y={pad + 32} textAnchor="end" fill="var(--text-muted)" fontSize="9">Growth (+) / Inflation (+)</text>

          {/* Q3: Deflation (Bottom Left) */}
          <rect x={pad} y={midY} width={midX - pad} height={midY - pad} fill="rgba(139, 92, 246, 0.05)" />
          <text x={pad + 10} y={h - pad - 20} fill="var(--color-purple)" fontSize="11" fontWeight="700">Q3: DEFLATION</text>
          <text x={pad + 10} y={h - pad - 8} fill="var(--text-muted)" fontSize="9">Growth (-) / Inflation (-)</text>

          {/* Q4: Goldilocks (Bottom Right) */}
          <rect x={midX} y={midY} width={midX - pad} height={midY - pad} fill="rgba(6, 182, 212, 0.05)" />
          <text x={w - pad - 10} y={h - pad - 20} textAnchor="end" fill="var(--color-cyan)" fontSize="11" fontWeight="700">Q4: GOLDILOCKS</text>
          <text x={w - pad - 10} y={h - pad - 8} textAnchor="end" fill="var(--text-muted)" fontSize="9">Growth (+) / Inflation (-)</text>

          {/* Crosshair Axes */}
          <line x1={pad} y1={midY} x2={w - pad} y2={midY} stroke="rgba(255,255,255,0.15)" strokeWidth="1.5" strokeDasharray="3 3" />
          <line x1={midX} y1={pad} x2={midX} y2={h - pad} stroke="rgba(255,255,255,0.15)" strokeWidth="1.5" strokeDasharray="3 3" />

          {/* Axis Labels */}
          <text x={w - pad} y={midY - 8} textAnchor="end" fill="var(--text-secondary)" fontSize="10" fontWeight="600">Growth (+)</text>
          <text x={pad} y={midY - 8} textAnchor="start" fill="var(--text-secondary)" fontSize="10" fontWeight="600">Growth (-)</text>
          <text x={midX + 8} y={pad + 12} fill="var(--text-secondary)" fontSize="10" fontWeight="600">Inflation (+)</text>
          <text x={midX + 8} y={h - pad - 4} fill="var(--text-secondary)" fontSize="10" fontWeight="600">Inflation (-)</text>

          {/* Trailing Vector Arrow (3-Month Trajectory) */}
          <line x1={prevX} y1={prevY} x2={ptX} y2={ptY} stroke="#06b6d4" strokeWidth="2" strokeDasharray="4 3" markerEnd="url(#arrow)" opacity="0.75" />
          <circle cx={prevX} cy={prevY} r={3} fill="#64748b" />
          <text x={prevX} y={prevY - 8} textAnchor="middle" fill="#94a3b8" fontSize="9">3M Prior</text>

          {/* Current Glowing Point */}
          <circle cx={ptX} cy={ptY} r={16} fill="url(#ptGlow)" />
          <circle cx={ptX} cy={ptY} r={6} fill="#06b6d4" stroke="#ffffff" strokeWidth="2" />
          <text x={ptX} y={ptY - 12} textAnchor="middle" fill="#ffffff" fontSize="11" fontWeight="700">NOW</text>
        </svg>
      </div>

      <div className="regime-info-card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
          <span className={`badge-tag ${regime.badgeType}`}>
            <Compass size={12} />
            <span>{regime.regimeCode}</span>
          </span>
          <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
            Growth: {regime.coordinates.growth >= 0 ? '+' : ''}{regime.coordinates.growth.toFixed(1)} · Inflation: {regime.coordinates.inflation >= 0 ? '+' : ''}{regime.coordinates.inflation.toFixed(1)}
          </span>
        </div>
        <p style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
          {regime.regimeDesc}
        </p>
      </div>
    </div>
  );
}
