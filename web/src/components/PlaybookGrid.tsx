'use client';

import React from 'react';
import { DollarSign, LineChart, PieChart, Flame } from 'lucide-react';
import { MacroRegimeResult } from '@/types/macro';

interface PlaybookGridProps {
  regime: MacroRegimeResult;
}

export default function PlaybookGrid({ regime }: PlaybookGridProps) {
  const cards = [
    {
      title: 'Foreign Exchange (FX)',
      icon: <DollarSign size={16} className="text-cyan" />,
      bias: regime.regimeId === 'stagflation' ? 'BULLISH USD / SHORT CARRY' : regime.regimeId === 'reflation' ? 'BEARISH USD / LONG CARRY' : regime.regimeId === 'deflation' ? 'LONG SAFE HAVENS' : 'SOFT USD / RISK-ON',
      biasType: regime.regimeId === 'stagflation' || regime.regimeId === 'reflation' ? 'bullish' : 'cyan',
      text: regime.playbook.fx
    },
    {
      title: 'Fixed Income & Rates',
      icon: <LineChart size={16} className="text-purple" />,
      bias: regime.regimeId === 'stagflation' ? 'BEAR FLATTENER' : regime.regimeId === 'reflation' ? 'BEAR STEEPENER' : regime.regimeId === 'deflation' ? 'BULL STEEPENER' : 'STABLE YIELDS',
      biasType: regime.regimeId === 'deflation' || regime.regimeId === 'goldilocks' ? 'bullish' : 'bearish',
      text: regime.playbook.fixedIncome
    },
    {
      title: 'Equities & Sectors',
      icon: <PieChart size={16} className="text-bullish" />,
      bias: regime.regimeId === 'goldilocks' ? 'OVERWEIGHT TECH & GROWTH' : regime.regimeId === 'reflation' ? 'OVERWEIGHT VALUE & CYCLICALS' : regime.regimeId === 'stagflation' ? 'DEFENSIVE POSTURE' : 'UNDERWEIGHT EQUITIES',
      biasType: regime.regimeId === 'deflation' ? 'bearish' : regime.regimeId === 'stagflation' ? 'neutral' : 'bullish',
      text: regime.playbook.equities
    },
    {
      title: 'Commodities',
      icon: <Flame size={16} className="text-neutral" />,
      bias: regime.regimeId === 'reflation' ? 'STRONGLY BULLISH' : regime.regimeId === 'stagflation' ? 'BULLISH ENERGY & GOLD' : regime.regimeId === 'deflation' ? 'STRONGLY BEARISH' : 'SELECTIVE METALS',
      biasType: regime.regimeId === 'deflation' ? 'bearish' : 'bullish',
      text: regime.playbook.commodities
    }
  ];

  return (
    <div className="playbook-layout">
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
        <h3 className="panel-title-text">Tactical Asset Class Playbook</h3>
      </div>
      <p style={{ color: 'var(--text-muted)', fontSize: '12px', marginBottom: '14px' }}>
        Cross-asset institutional playbooks calibrated to the active macroeconomic regime ({regime.regimeName}).
      </p>

      <div className="playbook-cards-grid">
        {cards.map((c, i) => (
          <div key={i} className="playbook-item-card">
            <div className="playbook-item-header">
              <div className="playbook-item-title">
                {c.icon}
                <span>{c.title}</span>
              </div>
              <span className={`badge-tag ${c.biasType}`}>{c.bias}</span>
            </div>
            <p style={{ fontSize: '12px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              {c.text}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
