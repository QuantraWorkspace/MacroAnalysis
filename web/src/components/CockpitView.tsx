'use client';

import React from 'react';
import { Activity, Compass, TrendingUp, Layers, Sliders, CheckCircle2 } from 'lucide-react';
import { EndogenousResult, MacroRegimeResult } from '@/types/macro';
import MacroRegimeChart from './MacroRegimeChart';
import EndogenousScorecard from './EndogenousScorecard';
import PlaybookGrid from './PlaybookGrid';

interface CockpitViewProps {
  scorecard: EndogenousResult;
  regime: MacroRegimeResult;
}

export default function CockpitView({ scorecard, regime }: CockpitViewProps) {
  return (
    <div style={{ animation: 'fadeIn 0.2s ease-in-out' }}>
      {/* Top KPI Metric Strip */}
      <div className="kpi-cards-grid">
        <div className={`kpi-card-box ${scorecard.stanceType}`}>
          <div className="kpi-header-row">
            <span className="kpi-title">
              <TrendingUp size={13} />
              <span>USD Endogenous Bias</span>
            </span>
            <span className={`badge-tag ${scorecard.stanceType}`}>
              {scorecard.stance.split('/')[0].trim()}
            </span>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-val-num">
              {scorecard.netScore >= 0 ? '+' : ''}
              {scorecard.netScore.toFixed(1)}
            </span>
            <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>/ 100 Scale</span>
          </div>
          <p className="kpi-footer-desc">{scorecard.stanceDesc}</p>
        </div>

        <div className={`kpi-card-box ${regime.badgeType}`}>
          <div className="kpi-header-row">
            <span className="kpi-title">
              <Compass size={13} />
              <span>Macro Regime</span>
            </span>
            <span className={`badge-tag ${regime.badgeType}`}>{regime.regimeCode}</span>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-val-num" style={{ fontSize: '20px' }}>
              {regime.regimeName.split('/')[0].trim()}
            </span>
          </div>
          <p className="kpi-footer-desc">{regime.regimeDesc}</p>
        </div>

        <div className="kpi-card-box cyan">
          <div className="kpi-header-row">
            <span className="kpi-title">
              <Activity size={13} />
              <span>Tactical FX Stance</span>
            </span>
            <span className="badge-tag cyan">CARRY LONG</span>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-val-num" style={{ fontSize: '20px' }}>
              Long USD vs JPY/EUR
            </span>
          </div>
          <p className="kpi-footer-desc">
            US 10Y yield spread (+360 bps vs JGB, +60 bps vs Bunds) drives dollar capital inflows.
          </p>
        </div>

        <div className="kpi-card-box purple">
          <div className="kpi-header-row">
            <span className="kpi-title">
              <Layers size={13} />
              <span>Rates & Term Premium</span>
            </span>
            <span className="badge-tag bearish">BEAR FLATTENER</span>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-val-num" style={{ fontSize: '20px' }}>
              Short Long-Duration
            </span>
          </div>
          <p className="kpi-footer-desc">
            Sticky upstream PPI and active balance-sheet QT runoff keep Treasury term premium elevated.
          </p>
        </div>
      </div>

      {/* Main Cockpit Split Grid */}
      <div className="cockpit-main-layout">
        {/* Left: Macro Regime Matrix */}
        <div className="standard-panel">
          <div className="panel-header-bar">
            <div>
              <div className="panel-title-text">
                <Compass size={16} className="text-cyan" />
                <span>Macro Regime Matrix (4-Quadrant)</span>
              </div>
              <div className="panel-desc-text">Growth Momentum (X) vs Inflation Momentum (Y)</div>
            </div>
            <span className="brand-tag">
              Coords: {regime.coordinates.growth >= 0 ? '+' : ''}
              {regime.coordinates.growth.toFixed(1)},{' '}
              {regime.coordinates.inflation >= 0 ? '+' : ''}
              {regime.coordinates.inflation.toFixed(1)}
            </span>
          </div>
          <div className="panel-content-body">
            <MacroRegimeChart regime={regime} />
          </div>
        </div>

        {/* Right: Endogenous Scorecard */}
        <div className="standard-panel">
          <div className="panel-header-bar">
            <div>
              <div className="panel-title-text">
                <Sliders size={16} className="text-cyan" />
                <span>Automated Endogenous Scorecard (USD)</span>
              </div>
              <div className="panel-desc-text">
                Growth, Inflation, Labor, & Monetary Policy Model (USD Workbook)
              </div>
            </div>
            <span className="brand-tag text-cyan">
              Net: {scorecard.netScore >= 0 ? '+' : ''}
              {scorecard.netScore.toFixed(1)} / 100
            </span>
          </div>
          <div style={{ padding: 0 }}>
            <EndogenousScorecard scorecard={scorecard} />
          </div>
        </div>
      </div>

      {/* Tactical Asset Class Playbook */}
      <PlaybookGrid regime={regime} />
    </div>
  );
}
