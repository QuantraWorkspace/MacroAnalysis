'use client';

import React from 'react';
import { ArrowLeftRight, TrendingUp, TrendingDown, ShieldAlert, ArrowUpRight } from 'lucide-react';
import { ExogenousPairItem } from '@/types/macro';

interface ExogenousViewProps {
  pairs: ExogenousPairItem[];
}

export default function ExogenousView({ pairs }: ExogenousViewProps) {
  return (
    <div style={{ animation: 'fadeIn 0.2s ease-in-out' }}>
      <div style={{ marginBottom: '20px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
          <ArrowLeftRight size={18} className="text-cyan" />
          <h2 style={{ fontSize: '18px', fontWeight: 800, color: 'var(--text-highlight)' }}>
            Exogenous Driver Analysis (Cross-Border Relative Fundamentals)
          </h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
          Models sovereign bond yield differentials, relative GDP growth, terms of trade, and real yield dynamics across G10 and Gold (Video 34 & 35).
        </p>
      </div>

      <div className="exogenous-pairs-grid">
        {pairs.map((p, idx) => {
          const baseCurrency = p.pair.split('/')[0];

          return (
            <div key={idx} className="exo-pair-card">
              <div className="exo-pair-header">
                <div>
                  <div className="exo-pair-sym">{p.pair}</div>
                  <div className="exo-pair-proxy">{p.name} · {p.proxy}</div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontSize: '20px', fontWeight: 800, fontFamily: 'var(--font-mono)' }} className="text-cyan">
                    {p.netScore}
                  </div>
                  <span className={`badge-tag ${p.biasType}`} style={{ marginTop: '4px' }}>
                    {p.biasType === 'bullish' ? <TrendingUp size={11} /> : <TrendingDown size={11} />}
                    <span>{p.bias}</span>
                  </span>
                </div>
              </div>

              <div className="data-table-wrapper">
                <table className="modern-data-table exo-data-table">
                  <thead>
                    <tr>
                      <th>Fundamental Driver</th>
                      <th>{p.pair === 'XAU/USD' ? 'Gold / Asset' : `${baseCurrency} Native`}</th>
                      <th>United States</th>
                      <th>Spread / Dynamics</th>
                      <th style={{ textAlign: 'right' }}>Advantage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.drivers.map((d, dIdx) => {
                      const advantageLabel =
                        d.favors === 'USD'
                          ? 'USD'
                          : d.favors === 'Foreign'
                          ? baseCurrency === 'XAU'
                            ? 'Gold'
                            : baseCurrency
                          : d.favors;

                      const advantageType =
                        d.favors === 'USD'
                          ? 'neutral'
                          : d.favors === 'Foreign'
                          ? 'bullish'
                          : 'bearish';

                      return (
                        <tr key={dIdx}>
                          <td>
                            <strong>{d.name}</strong>
                          </td>
                          <td style={{ color: 'var(--text-secondary)' }}>{d.foreign}</td>
                          <td>{d.us}</td>
                          <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>{d.spread}</td>
                          <td style={{ textAlign: 'right' }}>
                            <span className={`badge-tag ${advantageType}`} style={{ fontSize: '10px' }}>
                              {advantageLabel}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="exo-thesis-box">
                <strong style={{ color: 'var(--text-highlight)' }}>Institutional Macro Thesis: </strong>
                <span>{p.thesis}</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
