'use client';

import React from 'react';
import { Calendar, History, CheckCircle2 } from 'lucide-react';

interface TopControlsProps {
  cutoff: string;
  setCutoff: (val: string) => void;
  historyWindow: 'all' | '10';
  setHistoryWindow: (val: 'all' | '10') => void;
  earliestDate: string;
  latestDate: string;
}

export default function TopControls({
  cutoff,
  setCutoff,
  historyWindow,
  setHistoryWindow,
  earliestDate,
  latestDate
}: TopControlsProps) {
  return (
    <div className="top-controls-bar">
      <div className="controls-left">
        <div className="control-item">
          <Calendar size={14} className="text-cyan" />
          <span>Observation Cutoff:</span>
          <input
            type="month"
            className="control-input"
            value={cutoff}
            min={earliestDate.slice(0, 7)}
            max={latestDate.slice(0, 7)}
            onChange={e => setCutoff(e.target.value)}
          />
        </div>

        <div className="control-item">
          <History size={14} className="text-secondary" />
          <span>Percentile Window:</span>
          <select
            className="control-select"
            value={historyWindow}
            onChange={e => setHistoryWindow(e.target.value as 'all' | '10')}
          >
            <option value="all">All Available History</option>
            <option value="10">Trailing 10 Years</option>
          </select>
        </div>
      </div>

      <div className="brand-tag">
        <CheckCircle2 size={12} className="text-bullish" />
        <span>Published Observations Active</span>
      </div>
    </div>
  );
}
