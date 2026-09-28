'use client';

import React from 'react';
import { EndogenousResult } from '@/types/macro';

interface EndogenousScorecardProps {
  scorecard: EndogenousResult;
}

export default function EndogenousScorecard({ scorecard }: EndogenousScorecardProps) {
  const groups: Array<'Growth' | 'Inflation' | 'Employment' | 'Monetary'> = [
    'Growth',
    'Inflation',
    'Employment',
    'Monetary'
  ];

  return (
    <div className="data-table-wrapper">
      <table className="modern-data-table">
        <thead>
          <tr>
            <th>Driver / Indicator</th>
            <th>Latest Reading</th>
            <th>Quant Score</th>
            <th>Status & Macro Commentary</th>
          </tr>
        </thead>
        <tbody>
          {groups.map(grp => {
            const items = scorecard.indicators.filter(x => x.group === grp);
            if (!items.length) return null;
            const avg =
              grp === 'Growth'
                ? scorecard.groupScores.growth
                : grp === 'Inflation'
                ? scorecard.groupScores.inflation
                : grp === 'Employment'
                ? scorecard.groupScores.employment
                : scorecard.groupScores.monetary;

            return (
              <React.Fragment key={grp}>
                <tr className="group-header-row">
                  <td colSpan={2}>{grp.toUpperCase()} MOMENTUM</td>
                  <td
                    colSpan={2}
                    style={{
                      textAlign: 'right',
                      color: avg >= 0 ? 'var(--color-bullish)' : 'var(--color-bearish)'
                    }}
                  >
                    Subtotal Score: {avg >= 0 ? '+' : ''}{avg.toFixed(1)} / 10.0
                  </td>
                </tr>
                {items.map(item => {
                  const scorePct = Math.min(100, Math.max(0, (item.score + 10) * 5));
                  const color =
                    item.score > 1
                      ? 'var(--color-bullish)'
                      : item.score < -1
                      ? 'var(--color-bearish)'
                      : 'var(--color-neutral)';

                  return (
                    <tr key={item.id}>
                      <td>
                        <strong>{item.name}</strong>
                      </td>
                      <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                        {item.value.toFixed(item.unit.startsWith('%') ? 2 : 1)} {item.unit}
                      </td>
                      <td>
                        <div className="score-bar-container">
                          <span className="score-num-text" style={{ color }}>
                            {item.score >= 0 ? '+' : ''}{item.score.toFixed(1)}
                          </span>
                          <div className="score-track-bg">
                            <div
                              className="score-fill-pill"
                              style={{
                                left: item.score >= 0 ? '50%' : `${scorePct}%`,
                                width: `${Math.abs(item.score) * 5}%`,
                                background: color
                              }}
                            />
                          </div>
                        </div>
                      </td>
                      <td>
                        <span className="badge-tag neutral" style={{ fontSize: '10px', marginRight: '6px' }}>
                          {item.state}
                        </span>
                        <span style={{ color: 'var(--text-secondary)', fontSize: '11px' }}>
                          {item.comment}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
