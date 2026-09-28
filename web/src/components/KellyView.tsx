'use client';

import React, { useState, useEffect } from 'react';
import { Sliders, Percent, Scale, ShieldCheck, RotateCcw } from 'lucide-react';
import { computeKellySizing } from '@/lib/macroEngine';

export default function KellyView() {
  const [balance, setBalance] = useState<number>(100000);
  const [winRate, setWinRate] = useState<number>(40);
  const [rewardToRisk, setRewardToRisk] = useState<number>(3.0);
  const [stopLossPips, setStopLossPips] = useState<number>(50);
  const [profile, setProfile] = useState<'half' | 'quarter' | 'full'>('half');
  const [isLoaded, setIsLoaded] = useState<boolean>(false);

  // Load saved preferences from localStorage on mount
  useEffect(() => {
    try {
      const savedBalance = localStorage.getItem('kelly_balance');
      const savedWinRate = localStorage.getItem('kelly_winRate');
      const savedR = localStorage.getItem('kelly_rewardToRisk');
      const savedPips = localStorage.getItem('kelly_stopLossPips');
      const savedProfile = localStorage.getItem('kelly_profile');

      if (savedBalance) setBalance(Number(savedBalance));
      if (savedWinRate) setWinRate(Number(savedWinRate));
      if (savedR) setRewardToRisk(Number(savedR));
      if (savedPips) setStopLossPips(Number(savedPips));
      if (savedProfile === 'half' || savedProfile === 'quarter' || savedProfile === 'full') {
        setProfile(savedProfile);
      }
    } catch {
      // Ignore if localStorage unavailable
    } finally {
      setIsLoaded(true);
    }
  }, []);

  // Save changes to localStorage
  useEffect(() => {
    if (!isLoaded) return;
    try {
      localStorage.setItem('kelly_balance', String(balance));
      localStorage.setItem('kelly_winRate', String(winRate));
      localStorage.setItem('kelly_rewardToRisk', String(rewardToRisk));
      localStorage.setItem('kelly_stopLossPips', String(stopLossPips));
      localStorage.setItem('kelly_profile', profile);
    } catch {
      // silent
    }
  }, [balance, winRate, rewardToRisk, stopLossPips, profile, isLoaded]);

  const handleReset = () => {
    setBalance(100000);
    setWinRate(40);
    setRewardToRisk(3.0);
    setStopLossPips(50);
    setProfile('half');
  };

  const calc = computeKellySizing(balance, winRate, rewardToRisk, stopLossPips, profile);

  return (
    <div style={{ animation: 'fadeIn 0.2s ease-in-out' }}>
      <div style={{ marginBottom: '20px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
          <Scale size={18} className="text-cyan" />
          <h2 style={{ fontSize: '18px', fontWeight: 800, color: 'var(--text-highlight)' }}>
            Institutional Kelly Criterion & Position Sizing Engine
          </h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
          Calculates mathematically optimal position sizing and reverse causality risk management (Video 18 & 19).
        </p>
      </div>

      <div className="kelly-workstation-grid">
        {/* Form Inputs Card */}
        <div className="kelly-inputs-card">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Sliders size={16} className="text-cyan" />
              <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-highlight)' }}>
                Parameters & Risk Assumptions
              </h3>
            </div>
            <button
              onClick={handleReset}
              className="btn-secondary"
              style={{ fontSize: '10px', padding: '3px 8px', height: '24px' }}
              title="Reset parameters to defaults"
            >
              <RotateCcw size={10} />
              <span>Reset</span>
            </button>
          </div>

          <div className="input-field-group">
            <label className="input-field-label">Account Equity ($)</label>
            <input
              type="number"
              className="input-field-control"
              value={balance}
              step={5000}
              onChange={e => setBalance(Math.max(1000, parseFloat(e.target.value) || 0))}
            />
            <span className="input-field-hint">Total capital or dedicated portfolio margin allocated.</span>
          </div>

          <div className="input-field-group">
            <label className="input-field-label">Expected Win Rate (%)</label>
            <input
              type="number"
              className="input-field-control"
              value={winRate}
              min={5}
              max={95}
              step={1}
              onChange={e => setWinRate(Math.max(5, Math.min(95, parseFloat(e.target.value) || 0)))}
            />
            <span className="input-field-hint">Historical hit rate (macro trend traders typically range 35% - 45%).</span>
          </div>

          <div className="input-field-group">
            <label className="input-field-label">Target Reward-to-Risk Ratio (R)</label>
            <input
              type="number"
              className="input-field-control"
              value={rewardToRisk}
              min={0.5}
              max={10}
              step={0.1}
              onChange={e => setRewardToRisk(Math.max(0.5, parseFloat(e.target.value) || 0))}
            />
            <span className="input-field-hint">Ratio of target profit to initial stop loss (e.g. 3.0 = 1:3 rule).</span>
          </div>

          <div className="input-field-group">
            <label className="input-field-label">Stop Loss Distance (Pips)</label>
            <input
              type="number"
              className="input-field-control"
              value={stopLossPips}
              min={5}
              max={500}
              step={5}
              onChange={e => setStopLossPips(Math.max(5, parseFloat(e.target.value) || 0))}
            />
            <span className="input-field-hint">Market distance to trade invalidation in pips.</span>
          </div>

          <div className="input-field-group">
            <label className="input-field-label">Institutional Risk Profile</label>
            <select
              className="input-field-control"
              value={profile}
              onChange={e => setProfile(e.target.value as 'half' | 'quarter' | 'full')}
            >
              <option value="half">Half-Kelly (Institutional Standard - Recommended)</option>
              <option value="quarter">Quarter-Kelly (Ultra-Conservative)</option>
              <option value="full">Full Kelly (Aggressive - High Drawdown Volatility)</option>
            </select>
            <span className="input-field-hint">
              Half-Kelly reduces variance by 50% while capturing 75% of compound portfolio growth.
            </span>
          </div>
        </div>

        {/* Calculated Results */}
        <div className="kelly-results-wrap">
          <div className="kelly-boxes-grid">
            <div className="kelly-stat-box highlight">
              <span className="kpi-title">
                <Percent size={12} />
                <span>Recommended Risk / Trade</span>
              </span>
              <div className="kelly-stat-num text-cyan">{calc.recommendedRiskPct.toFixed(1)}%</div>
              <p className="kpi-footer-desc">${calc.riskDollars.toLocaleString()} Max Risk Capital</p>
            </div>

            <div className="kelly-stat-box highlight">
              <span className="kpi-title">
                <Scale size={12} />
                <span>Recommended Position Size</span>
              </span>
              <div className="kelly-stat-num text-cyan">{calc.recommendedLots.toFixed(1)} Lots</div>
              <p className="kpi-footer-desc">
                {calc.units.toLocaleString()} Units (${calc.dollarPerPip.toFixed(1)}/pip)
              </p>
            </div>

            <div className="kelly-stat-box">
              <span className="kpi-title">
                <ShieldCheck size={12} />
                <span>Breakeven Win Rate</span>
              </span>
              <div className="kelly-stat-num">{calc.breakevenWinRatePct.toFixed(1)}%</div>
              <p className="kpi-footer-desc">
                With R = {calc.rewardToRisk.toFixed(1)}, you can get {(100 - calc.breakevenWinRatePct).toFixed(0)}% of trades wrong and still break even.
              </p>
            </div>

            <div className="kelly-stat-box">
              <span className="kpi-title">
                <Percent size={12} />
                <span>Expected Value (EV)</span>
              </span>
              <div
                className="kelly-stat-num"
                style={{ color: calc.expectancyR >= 0 ? 'var(--color-bullish)' : 'var(--color-bearish)' }}
              >
                {calc.expectancyR >= 0 ? '+' : ''}
                {calc.expectancyR.toFixed(2)} R
              </div>
              <p className="kpi-footer-desc">Net profit expectancy per dollar risked over a large trade sample.</p>
            </div>
          </div>

          <div className="exo-thesis-box" style={{ padding: '18px 20px' }}>
            <h4 style={{ fontSize: '13px', fontWeight: 700, color: 'var(--text-highlight)', marginBottom: '8px' }}>
              The Reverse Causality Trading Dynamic (Video 18)
            </h4>
            <p style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.6, marginBottom: '10px' }}>
              Instead of relying on previous lucky streaks or predictive forecasting accuracy, professional macro portfolio managers reverse the causality: by establishing an asymmetric minimum payoff target (e.g. 1:3 or 1:4 reward-to-risk rule), the strategy mathematically accommodates being wrong on the vast majority of positions while remaining compound-profitable.
            </p>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px', color: 'var(--color-cyan)', fontWeight: 600 }}>
              <span>Maximum Concurrent Positions Allowed:</span>
              <span className="badge-tag cyan">{calc.maxConcurrentPositions} positions</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
