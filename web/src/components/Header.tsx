'use client';

import React, { useState, useEffect } from 'react';
import { Activity, ArrowLeftRight, Sliders, BarChart3, RotateCw, Download, Database, Maximize2, Minimize2 } from 'lucide-react';

interface HeaderProps {
  activeTab: 'cockpit' | 'exogenous' | 'kelly' | 'observatory';
  setActiveTab: (tab: 'cockpit' | 'exogenous' | 'kelly' | 'observatory') => void;
  onRefresh?: () => void;
  onExport?: () => void;
  isRefreshing?: boolean;
}

export default function Header({
  activeTab,
  setActiveTab,
  onRefresh,
  onExport,
  isRefreshing
}: HeaderProps) {
  const [isFullscreen, setIsFullscreen] = useState(false);

  useEffect(() => {
    const handleFullscreenChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };

    document.addEventListener('fullscreenchange', handleFullscreenChange);
    return () => {
      document.removeEventListener('fullscreenchange', handleFullscreenChange);
    };
  }, []);

  const toggleFullscreen = async () => {
    try {
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen();
      } else {
        await document.exitFullscreen();
      }
    } catch {
      // Fallback or ignore if denied by browser
    }
  };

  const isElectron = typeof window !== 'undefined' && Boolean(window.electronAPI);

  return (
    <header className="app-masthead" style={{ WebkitAppRegion: 'drag' } as React.CSSProperties}>
      <div className="brand-wrap" style={{ WebkitAppRegion: 'no-drag', marginLeft: isElectron ? '58px' : '0px' } as React.CSSProperties}>
        <div className="brand-logo">
          <div className="brand-icon-box">M</div>
          <span>MACRO TERMINAL</span>
        </div>
        <div className="brand-tag">
          <Database size={12} className="text-cyan" />
          <span>{isElectron ? 'Desktop Local Storage · FRED Direct' : 'FRED Live Feed · 2026'}</span>
        </div>
      </div>

      <nav className="nav-tabs-bar" aria-label="Terminal Views" style={{ WebkitAppRegion: 'no-drag' } as React.CSSProperties}>
        <button
          className={`nav-tab-item ${activeTab === 'cockpit' ? 'active' : ''}`}
          onClick={() => setActiveTab('cockpit')}
        >
          <Activity size={14} />
          <span>Trader Cockpit</span>
        </button>

        <button
          className={`nav-tab-item ${activeTab === 'exogenous' ? 'active' : ''}`}
          onClick={() => setActiveTab('exogenous')}
        >
          <ArrowLeftRight size={14} />
          <span>Exogenous FX</span>
        </button>

        <button
          className={`nav-tab-item ${activeTab === 'kelly' ? 'active' : ''}`}
          onClick={() => setActiveTab('kelly')}
        >
          <Sliders size={14} />
          <span>Kelly Risk Sizer</span>
        </button>

        <button
          className={`nav-tab-item ${activeTab === 'observatory' ? 'active' : ''}`}
          onClick={() => setActiveTab('observatory')}
        >
          <BarChart3 size={14} />
          <span>Indicator Monitor</span>
        </button>
      </nav>

      <div className="masthead-actions" style={{ WebkitAppRegion: 'no-drag' } as React.CSSProperties}>
        <button
          className="btn-secondary"
          onClick={toggleFullscreen}
          title={isFullscreen ? 'Exit Full Screen' : 'Toggle Full Screen'}
        >
          {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          <span>{isFullscreen ? 'Exit Full' : 'Full Screen'}</span>
        </button>

        <button
          className="btn-secondary"
          onClick={onRefresh}
          disabled={isRefreshing}
          title="Refresh published FRED observations"
        >
          <RotateCw size={13} className={isRefreshing ? 'spin-icon' : ''} />
          <span>{isRefreshing ? 'Refreshing…' : 'Refresh'}</span>
        </button>

        <button
          className="btn-secondary"
          onClick={onExport}
          title="Export current macroeconomic dataset as CSV"
        >
          <Download size={13} />
          <span>Export</span>
        </button>
      </div>
    </header>
  );
}
