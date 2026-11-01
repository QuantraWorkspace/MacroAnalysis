// The dashboard template injects DATA before the renderer bundle runs.
declare const DATA: any;
declare const lucide: { createIcons(options?: any): void };

interface Window {
  electronAPI?: any;
  showToast: typeof import('./core/notifications').showToast;
  analyzeEvent: (eventId: string) => Promise<void>;
  viewEventAnalysis: (eventId: string) => Promise<void>;
  runPostMortem: (eventId: string) => Promise<void>;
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
  };
}
