'use client';

import React, { useState, useEffect } from 'react';
import { BarChart3, Sparkles, LineChart, Calendar, ExternalLink, Cpu, RotateCw } from 'lucide-react';
import { SeriesData } from '@/types/macro';
import { monthShift } from '@/lib/macroEngine';

interface ForecastItem {
  id: string;
  name: string;
  unit: string;
  target_date: string;
  estimate: number;
  low: number;
  high: number;
  baseline: number;
  reason: string;
}

interface ForecastData {
  model: string;
  generatedAt: string;
  outlook: string;
  predictions: ForecastItem[];
}

interface ObservatoryViewProps {
  series: SeriesData[];
  cutoff: string;
  historyWindow: 'all' | '10';
}

export default function ObservatoryView({ series, cutoff, historyWindow }: ObservatoryViewProps) {
  const [selectedId, setSelectedId] = useState<string>('cpi');
  const [selectedGroup, setSelectedGroup] = useState<string>('All');
  const [chartYears, setChartYears] = useState<'5' | '10' | 'all'>('5');
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  // Gemini Forecast state
  const [forecast, setForecast] = useState<ForecastData | null>(null);
  const [isGenerating, setIsGenerating] = useState<boolean>(false);

  useEffect(() => {
    async function loadForecast() {
      try {
        const res = await fetch('/api/forecast');
        if (res.ok) {
          const json = await res.json();
          if (json.forecast) {
            setForecast(json.forecast);
          }
        }
      } catch (err) {
        console.error('Error fetching forecast:', err);
      }
    }
    loadForecast();
  }, []);

  const handleGenerateForecast = async () => {
    setIsGenerating(true);
    try {
      const res = await fetch('/api/forecast', { method: 'POST' });
      if (res.ok) {
        const json = await res.json();
        if (json.forecast) {
          setForecast(json.forecast);
        }
      }
    } catch (e) {
      console.error('Forecast error:', e);
    } finally {
      setIsGenerating(false);
    }
  };

  const groups = ['Growth', 'Inflation', 'Employment', 'Monetary conditions'];
  const filteredSeries = selectedGroup === 'All' ? series : series.filter(s => s.group === selectedGroup);
  const selectedSeries = series.find(s => s.id === selectedId) || series[0];

  function getSeriesSummary(s: SeriesData) {
    const points = s.points.filter(p => p[0].slice(0, 7) <= cutoff);
    const last = points.length ? points[points.length - 1] : null;
    const prev = points.length > 1 ? points[points.length - 2] : null;
    const delta = prev && last && monthShift(prev[0], s.step).slice(0, 7) === last[0].slice(0, 7) ? last[1] - prev[1] : null;
    const history = historyWindow === 'all' || !last ? points : points.filter(p => p[0].slice(0, 7) > monthShift(last[0], -120).slice(0, 7));
    const percentile = last && history.length ? (100 * history.filter(p => p[1] <= last[1]).length) / history.length : null;
    return { points, last, delta, percentile, history };
  }

  const selectedSummary = selectedSeries ? getSeriesSummary(selectedSeries) : null;

  // Render SVG Sparkline
  function renderSparkline(points: SeriesData['points'], step: number) {
    const p = points.slice(-24);
    if (p.length < 2) return <span style={{ color: 'var(--text-muted)', fontSize: '10px' }}>Insufficient data</span>;
    const ys = p.map(x => x[1]);
    const lo = Math.min(...ys);
    const hi = Math.max(...ys);
    const span = hi - lo || 1;
    const t0 = Date.parse(p[0][0]);
    const dt = Date.parse(p[p.length - 1][0]) - t0 || 1;

    let path = '';
    p.forEach((a, i) => {
      const broken = i > 0 && monthShift(p[i - 1][0], step).slice(0, 7) !== a[0].slice(0, 7);
      const px = (2 + 96 * (Date.parse(a[0]) - t0) / dt).toFixed(1);
      const py = (26 - 22 * (a[1] - lo) / span).toFixed(1);
      path += `${i > 0 && !broken ? 'L' : 'M'}${px},${py} `;
    });

    return (
      <svg className="sparkline-svg" viewBox="0 0 100 28" preserveAspectRatio="none">
        <path d={path} fill="none" stroke="var(--color-cyan)" strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
      </svg>
    );
  }

  // Render Detailed Chart
  function renderDetailChart() {
    if (!selectedSummary || !selectedSummary.last) {
      return (
        <div style={{ padding: '40px 20px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '12px' }}>
          No published observations available prior to {cutoff}.
        </div>
      );
    }

    const pts = chartYears === 'all'
      ? selectedSummary.points
      : selectedSummary.points.filter(p => p[0] >= monthShift(selectedSummary.last![0], -12 * Number(chartYears)));

    const w = 400;
    const h = 220;
    const L = 46;
    const R = 12;
    const T = 14;
    const B = 28;
    const plotW = w - L - R;
    const plotH = h - T - B;

    let low = Math.min(...pts.map(p => p[1]));
    let high = Math.max(...pts.map(p => p[1]));
    const reference = ['ism', 'services'].includes(selectedSeries.id) ? 50 : null;
    if (reference !== null) {
      low = Math.min(low, reference);
      high = Math.max(high, reference);
    }
    const pad = (high - low || Math.abs(high) * 0.1 || 1) * 0.1;
    low -= pad;
    high += pad;

    const start = Date.parse(pts[0][0]);
    const end = Date.parse(pts[pts.length - 1][0]);
    const x = (d: string) => L + (end === start ? plotW / 2 : (Date.parse(d) - start) / (end - start) * plotW);
    const y = (v: number) => T + (high - v) / (high - low) * plotH;

    let path = '';
    pts.forEach((p, i) => {
      const gap = i > 0 && monthShift(pts[i - 1][0], selectedSeries.step).slice(0, 7) !== p[0].slice(0, 7);
      path += `${i > 0 && !gap ? 'L' : 'M'}${x(p[0]).toFixed(2)},${y(p[1]).toFixed(2)} `;
    });

    const activePoint = hoverIndex !== null && pts[hoverIndex] ? pts[hoverIndex] : pts[pts.length - 1];

    return (
      <div style={{ position: 'relative', width: '100%', height: '220px', background: 'var(--bg-inset)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-card)' }}>
        <svg viewBox={`0 0 ${w} ${h}`} width="100%" height="100%">
          {[0, 1, 2, 3].map(i => {
            const v = low + (high - low) * i / 3;
            return (
              <g key={i}>
                <line x1={L} x2={w - R} y1={y(v)} y2={y(v)} stroke="rgba(255,255,255,0.06)" />
                <text x={L - 6} y={y(v) + 3} textAnchor="end" fill="var(--text-muted)" fontSize="9">
                  {v.toFixed(Math.abs(high - low) < 2 ? 2 : 1)}
                </text>
              </g>
            );
          })}

          {reference !== null && (
            <g>
              <line x1={L} x2={w - R} y1={y(reference)} y2={y(reference)} stroke="var(--color-bearish)" strokeDasharray="3 3" />
              <text x={L + 6} y={y(reference) - 4} fill="var(--color-bearish)" fontSize="9">50 Threshold</text>
            </g>
          )}

          <path d={path} stroke="var(--color-cyan)" strokeWidth="2" fill="none" />
          <circle cx={x(pts[pts.length - 1][0])} cy={y(pts[pts.length - 1][1])} r="3.5" fill="var(--color-cyan)" />

          {activePoint && (
            <g>
              <line x1={x(activePoint[0])} x2={x(activePoint[0])} y1={T} y2={h - B} stroke="var(--text-secondary)" strokeDasharray="3 3" />
              <circle cx={x(activePoint[0])} cy={y(activePoint[1])} r="4" fill="var(--color-cyan)" stroke="#ffffff" strokeWidth="2" />
            </g>
          )}
        </svg>

        <div style={{ position: 'absolute', bottom: '6px', right: '12px', fontSize: '11px', fontFamily: 'var(--font-mono)', color: 'var(--color-cyan)' }}>
          {activePoint[0].slice(0, 7)}: {activePoint[1].toFixed(selectedSeries.decimals)} {selectedSeries.unit}
        </div>
      </div>
    );
  }

  return (
    <div style={{ animation: 'fadeIn 0.2s ease-in-out' }}>
      {/* Gemini AI Forecast Panel */}
      <div className="standard-panel" style={{ marginBottom: '24px' }}>
        <div className="panel-header-bar">
          <div>
            <div className="panel-title-text">
              <Cpu size={16} className="text-purple" />
              <span>Google Gemini AI Forward Nowcasting</span>
            </div>
            <div className="panel-desc-text">
              Econometric point estimates and scenario bounds using {forecast?.model || 'gemini-3.8-flash'}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="brand-tag">
              <Sparkles size={12} className="text-purple" />
              <span>{forecast ? `Generated ${forecast.generatedAt?.slice(0, 10)}` : 'Ready to Run'}</span>
            </span>
            <button
              className="btn-secondary"
              onClick={handleGenerateForecast}
              disabled={isGenerating}
              style={{ background: 'var(--color-purple-bg)', color: 'var(--color-purple)', borderColor: 'rgba(139, 92, 246, 0.3)' }}
            >
              <RotateCw size={13} className={isGenerating ? 'spin-icon' : ''} />
              <span>{isGenerating ? 'Forecasting…' : 'Generate Forecasts'}</span>
            </button>
          </div>
        </div>

        {forecast && (
          <div style={{ padding: '18px 20px', borderBottom: '1px solid var(--border-card)', background: 'rgba(139, 92, 246, 0.04)' }}>
            <p style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.6, margin: 0 }}>
              <strong style={{ color: 'var(--text-highlight)' }}>Macro Outlook: </strong>
              {forecast.outlook}
            </p>
          </div>
        )}

        {forecast && forecast.predictions && (
          <div className="data-table-wrapper" style={{ maxHeight: '280px', overflowY: 'auto' }}>
            <table className="modern-data-table">
              <thead>
                <tr>
                  <th>Indicator</th>
                  <th>Target Month</th>
                  <th>Gemini Estimate</th>
                  <th>Scenario Range</th>
                  <th>Persistence Baseline</th>
                  <th>Economic Thesis</th>
                </tr>
              </thead>
              <tbody>
                {forecast.predictions.slice(0, 8).map(p => (
                  <tr key={p.id}>
                    <td><strong>{p.name}</strong></td>
                    <td style={{ color: 'var(--text-secondary)' }}>{p.target_date?.slice(0, 7)}</td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--color-purple)' }}>
                      {typeof p.estimate === 'number' ? p.estimate.toFixed(2) : p.estimate} {p.unit}
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', color: 'var(--text-muted)' }}>
                      {typeof p.low === 'number' ? p.low.toFixed(2) : p.low} – {typeof p.high === 'number' ? p.high.toFixed(2) : p.high}
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                      {typeof p.baseline === 'number' ? p.baseline.toFixed(2) : p.baseline}
                    </td>
                    <td style={{ fontSize: '11px', color: 'var(--text-secondary)', maxWidth: '320px' }}>
                      {p.reason}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Group Filters */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '12px' }}>
        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
          {['All', ...groups].map(g => (
            <button
              key={g}
              className={`btn-secondary ${selectedGroup === g ? 'active' : ''}`}
              style={{
                background: selectedGroup === g ? 'var(--color-cyan-bg)' : undefined,
                borderColor: selectedGroup === g ? 'var(--color-cyan)' : undefined,
                color: selectedGroup === g ? 'var(--color-cyan)' : undefined
              }}
              onClick={() => setSelectedGroup(g)}
            >
              {g}
            </button>
          ))}
        </div>
        <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
          {filteredSeries.length} Economic Indicators
        </span>
      </div>

      {/* Main Observatory Split Layout */}
      <div className="observatory-layout-split">
        {/* Indicators Table */}
        <div className="standard-panel">
          <div className="data-table-wrapper">
            <table className="modern-data-table">
              <thead>
                <tr>
                  <th>Indicator / Observation</th>
                  <th>Value / Change</th>
                  <th>Recent Trend</th>
                  <th style={{ textAlign: 'right' }}>Percentile Rank</th>
                </tr>
              </thead>
              <tbody>
                {filteredSeries.map(s => {
                  const sm = getSeriesSummary(s);
                  const isSelected = s.id === selectedId;

                  return (
                    <tr
                      key={s.id}
                      onClick={() => setSelectedId(s.id)}
                      style={{
                        cursor: 'pointer',
                        background: isSelected ? 'var(--color-cyan-bg)' : undefined
                      }}
                    >
                      <td>
                        <strong style={{ color: isSelected ? 'var(--color-cyan)' : 'var(--text-highlight)' }}>
                          {s.name}
                        </strong>
                        <span style={{ display: 'block', fontSize: '11px', color: 'var(--text-muted)', marginTop: '2px' }}>
                          {sm.last ? sm.last[0].slice(0, 7) : 'No reading'}
                        </span>
                      </td>

                      <td>
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>
                          {sm.last ? `${sm.last[1].toFixed(s.decimals)} ${s.unit}` : '—'}
                        </span>
                        {sm.delta !== null && (
                          <span style={{ display: 'block', fontSize: '11px', color: sm.delta >= 0 ? 'var(--color-bullish)' : 'var(--color-bearish)', marginTop: '2px' }}>
                            {sm.delta >= 0 ? '↑' : '↓'} {Math.abs(sm.delta).toFixed(s.decimals)}
                          </span>
                        )}
                      </td>

                      <td>{renderSparkline(s.points, s.step)}</td>

                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: '8px' }}>
                          <div className="rank-cell-bar">
                            <div className="rank-cell-fill" style={{ width: `${sm.percentile ?? 0}%` }} />
                          </div>
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px' }}>
                            {sm.percentile !== null ? `${sm.percentile.toFixed(0)}%` : '—'}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Detailed Inspector Card */}
        {selectedSeries && selectedSummary && (
          <aside className="detail-inspector-panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <span className="badge-tag cyan">{selectedSeries.group.toUpperCase()}</span>
              <span className="brand-tag">{selectedSeries.step === 3 ? 'Quarterly' : 'Monthly'}</span>
            </div>

            <h3 style={{ fontSize: '18px', fontWeight: 800, margin: '8px 0', color: 'var(--text-highlight)' }}>
              {selectedSeries.name}
            </h3>

            <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', margin: '8px 0 12px' }}>
              <span style={{ fontSize: '36px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: 'var(--text-highlight)' }}>
                {selectedSummary.last ? selectedSummary.last[1].toFixed(selectedSeries.decimals) : '—'}
              </span>
              <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>{selectedSeries.unit}</span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', margin: '14px 0 8px' }}>
              <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                {selectedSummary.points.length} observations recorded
              </span>
              <div style={{ display: 'flex', gap: '4px' }}>
                {(['5', '10', 'all'] as const).map(y => (
                  <button
                    key={y}
                    className="btn-secondary"
                    style={{
                      padding: '3px 8px',
                      fontSize: '11px',
                      background: chartYears === y ? 'var(--color-cyan-bg)' : undefined,
                      borderColor: chartYears === y ? 'var(--color-cyan)' : undefined,
                      color: chartYears === y ? 'var(--color-cyan)' : undefined
                    }}
                    onClick={() => setChartYears(y)}
                  >
                    {y.toUpperCase()}{y !== 'all' ? 'Y' : ''}
                  </button>
                ))}
              </div>
            </div>

            {renderDetailChart()}

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', margin: '16px 0', padding: '14px 0', borderTop: '1px solid var(--border-card)' }}>
              <div>
                <span style={{ fontSize: '10px', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 600 }}>
                  Historical Percentile
                </span>
                <div style={{ fontSize: '20px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: 'var(--color-cyan)', marginTop: '4px' }}>
                  {selectedSummary.percentile !== null ? `${selectedSummary.percentile.toFixed(1)}%` : '—'}
                </div>
              </div>
              <div>
                <span style={{ fontSize: '10px', textTransform: 'uppercase', color: 'var(--text-muted)', fontWeight: 600 }}>
                  Latest Observation
                </span>
                <div style={{ fontSize: '20px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: 'var(--text-highlight)', marginTop: '4px' }}>
                  {selectedSummary.last ? selectedSummary.last[0].slice(0, 7) : '—'}
                </div>
              </div>
            </div>

            <p style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.6, marginBottom: '14px' }}>
              {selectedSeries.note}
            </p>

            <a
              href={selectedSeries.url}
              target="_blank"
              rel="noopener noreferrer"
              style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '11px', color: 'var(--color-cyan)' }}
            >
              <span>View Official Series / Documentation</span>
              <ExternalLink size={12} />
            </a>
          </aside>
        )}
      </div>
    </div>
  );
}
