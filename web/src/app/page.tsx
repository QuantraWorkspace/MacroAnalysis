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
  const [isClient, setIsClient] = useState<boolean>(false);

  // Restore state from localStorage on client mount
  useEffect(() => {
    setIsClient(true);
    try {
      const savedTab = localStorage.getItem('macro_terminal_tab') as 'cockpit' | 'exogenous' | 'kelly' | 'observatory';
      if (savedTab) setActiveTab(savedTab);

      const savedCutoff = localStorage.getItem('macro_terminal_cutoff');
      if (savedCutoff) setCutoff(savedCutoff);

      const savedWindow = localStorage.getItem('macro_terminal_window') as 'all' | '10';
      if (savedWindow) setHistoryWindow(savedWindow);
    } catch {
      // silent
    }
  }, []);

  // Save changes to localStorage
  const handleTabChange = (tab: 'cockpit' | 'exogenous' | 'kelly' | 'observatory') => {
    setActiveTab(tab);
    try {
      localStorage.setItem('macro_terminal_tab', tab);
    } catch {}
  };

  const handleCutoffChange = (newCutoff: string) => {
    setCutoff(newCutoff);
    try {
      localStorage.setItem('macro_terminal_cutoff', newCutoff);
    } catch {}
  };

  const handleWindowChange = (win: 'all' | '10') => {
    setHistoryWindow(win);
    try {
      localStorage.setItem('macro_terminal_window', win);
    } catch {}
  };

  useEffect(() => {
    async function loadData() {
      try {
        let json: MacroPayload;
        // Check if running inside Electron desktop container
        if (typeof window !== 'undefined' && window.electronAPI?.getData) {
          json = await window.electronAPI.getData();
        } else {
          const res = await fetch('/api/data');
          if (!res.ok) throw new Error('Failed to fetch data');
          json = await res.json();
        }

        setData(json);

        // If no cutoff was previously saved in localStorage, default to latest
        const savedCutoff = localStorage.getItem('macro_terminal_cutoff');
        if (!savedCutoff && json.latest) {
          const defaultCutoff = json.latest.slice(0, 7);
          setCutoff(defaultCutoff);
          localStorage.setItem('macro_terminal_cutoff', defaultCutoff);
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
      if (typeof window !== 'undefined' && window.electronAPI?.refreshFred) {
        const result = await window.electronAPI.refreshFred();
        if (result.success) {
          const refreshedData = await window.electronAPI.getData();
          setData(refreshedData);
        }
      } else {
        const res = await fetch('/api/data');
        if (res.ok) {
          const json = await res.json();
          setData(json);
        }
      }
    } catch (e) {
      console.error('Error during refresh:', e);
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
        setActiveTab={handleTabChange}
        onRefresh={handleRefresh}
        onExport={handleExport}
        isRefreshing={isRefreshing}
      />

      <main className="app-main">
        <TopControls
          cutoff={cutoff}
          setCutoff={handleCutoffChange}
          historyWindow={historyWindow}
          setHistoryWindow={handleWindowChange}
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
