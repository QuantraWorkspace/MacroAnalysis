// The dashboard template injects DATA before the renderer bundle runs.
declare const DATA: any;
declare const lucide: { createIcons(options?: any): void };

interface Window {
  /** @deprecated Desktop shell removed; prefer /api/* */
  electronAPI?: any;
  lucide?: { createIcons(options?: { root?: ParentNode | null }): void };
  showToast: typeof import('./core/notifications').showToast;
  analyzeEvent: (eventId: string, opts?: { force?: boolean }) => Promise<void>;
  viewEventAnalysis: (eventId: string) => Promise<void>;
  runPostMortem: (eventId: string) => Promise<void>;
  openResearchTerminal?: (eventId: string) => void;
  quantraTerminal: {
    state: typeof import('./core/state').state;
    summary: typeof import('./features/macro/calculations').summary;
    computeMacroCalculations: typeof import('./features/macro/calculations').computeMacroCalculations;
    setTheme: typeof import('./shell/theme').setTheme;
    switchView: typeof import('./shell/navigation').switchView;
    showToast: typeof import('./core/notifications').showToast;
    calendarSurprise: typeof import('./features/calendar/surprise').calendarSurprise;
    scoreContribution: typeof import('./features/macro/calculations').scoreContribution;
    runAlertCheck: typeof import('./features/alerts/center').runAlertCheck;
    openEventDay?: (eventId: string) => void;
    selectTab?: (view: string, tab: string) => void;
    renderHomeStrip?: () => void;
    openSourcePopup?: (url: string, meta?: { title?: string; agency?: string }) => Promise<void>;
    openResearchTerminal?: (eventId: string) => void;
  };
}
