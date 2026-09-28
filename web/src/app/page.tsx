'use client';

import React, { useState, useEffect } from 'react';
import Header from '@/components/Header';
import TopControls from '@/components/TopControls';
import CockpitView from '@/components/CockpitView';
import ExogenousView from '@/components/ExogenousView';
import KellyView from '@/components/KellyView';
import ObservatoryView from '@/components/ObservatoryView';
import { MacroPayload, SeriesData } from '@/types/macro';
import {
  computeEndogenousScore,
  computeMacroRegime,
  computeExogenousPairs
} from '@/lib/macroEngine';

export default function TerminalPage() {
  const [data, setData] = useState<MacroPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [activeTab, setActiveTab] = useState<'cockpit' | 'exogenous' | 'kelly' | 'observatory'>('cockpit');
  const [cutoff, setCutoff] = useState<string>('2026-08');
  const [historyWindow, setHistoryWindow] = useState<'all' | '10'>('all');
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);

  useEffect(() => {
    async function loadData() {
      try {
        const res = await fetch('/api/data');
        if (!res.ok) throw new Error('Failed to fetch data');
        const json: MacroPayload = await res.json();
        setData(json);
        if (json.latest) {
          setCutoff(json.latest.slice(0, 7));
        }
      } catch (err) {
        console.error('Error loading macro dataset:', err);
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  const handleRefresh = async () => {
    setIsRefreshing(true);
    try {
      // Refresh logic or fetch
      const res = await fetch('/api/data');
      if (res.ok) {
        const json = await res.json();
        setData(json);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setIsRefreshing(false);
    }
  };

  const handleExport = () => {
    if (!data) return;
    const rows = [
      ['Group', 'Indicator', 'Latest Value', 'Unit', 'Cutoff Date']
    ];
    data.series.forEach(s => {
      const pts = s.points.filter(p => p[0].slice(0, 7) <= cutoff);
      const last = pts.length ? pts[pts.length - 1][1] : '';
      rows.push([s.group, s.name, String(last), s.unit, cutoff]);
    });
    const csv = rows.map(r => r.map(v => `"${v.replaceAll('"', '""')}"`).join(',')).join('\r\n');
    const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `macro-terminal-${cutoff}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  if (loading || !data) {
    return (
      <div style={{ display: 'grid', placeItems: 'center', minHeight: '100vh', background: 'var(--bg-app)', color: 'var(--text-secondary)' }}>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontSize: '16px', fontWeight: 700, color: 'var(--text-highlight)', marginBottom: '8px' }}>
            MACRO TERMINAL
          </div>
          <div style={{ fontSize: '12px' }}>Loading institutional datasets and models…</div>
        </div>
      </div>
    );
  }

  // Calculate dynamic models
  const scorecard = computeEndogenousScore(data.series, cutoff);
  const regime = computeMacroRegime(data.series, cutoff);
  const pairs = computeExogenousPairs(data.series, cutoff, data.foreignBenchmarks);

  return (
    <div>
      <Header
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        onRefresh={handleRefresh}
        onExport={handleExport}
        isRefreshing={isRefreshing}
      />

      <main className="app-main">
        <TopControls
          cutoff={cutoff}
          setCutoff={setCutoff}
          historyWindow={historyWindow}
          setHistoryWindow={setHistoryWindow}
          earliestDate={data.earliest}
          latestDate={data.latest}
        />

        {activeTab === 'cockpit' && (
          <CockpitView scorecard={scorecard} regime={regime} />
        )}

        {activeTab === 'exogenous' && (
          <ExogenousView pairs={pairs} />
        )}

        {activeTab === 'kelly' && (
          <KellyView />
        )}

        {activeTab === 'observatory' && (
          <ObservatoryView
            series={data.series}
            cutoff={cutoff}
            historyWindow={historyWindow}
          />
        )}

        <footer style={{ marginTop: '54px', paddingTop: '22px', borderTop: '1px solid var(--border-card)', display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--text-muted)' }}>
          <span>GLOBAL MACRO TRADING TERMINAL · NEXT.JS</span>
          <span>Automated Endogenous Scoring · 4-Quadrant Regime Matrix · Exogenous FX Drivers · Kelly Sizer</span>
        </footer>
      </main>
    </div>
  );
}
