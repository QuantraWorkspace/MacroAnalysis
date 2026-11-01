// The dashboard template injects DATA before the renderer bundle runs.
declare const DATA: any;
declare const lucide: { createIcons(options?: any): void };

interface Window {
  electronAPI?: any;
  showToast: typeof import('./modules/core/notifications').showToast;
  analyzeEvent: (eventId: string) => Promise<void>;
  viewEventAnalysis: (eventId: string) => Promise<void>;
  runPostMortem: (eventId: string) => Promise<void>;
  quantraTerminal: {
    state: typeof import('./modules/core/state').state;
    summary: typeof import('./modules/macro/calculations').summary;
    computeMacroCalculations: typeof import('./modules/macro/calculations').computeMacroCalculations;
    setTheme: typeof import('./modules/shell/theme').setTheme;
    switchView: typeof import('./modules/shell/navigation').switchView;
    showToast: typeof import('./modules/core/notifications').showToast;
    calendarSurprise: typeof import('./modules/calendar/surprise').calendarSurprise;
    scoreContribution: typeof import('./modules/macro/calculations').scoreContribution;
    runAlertCheck: typeof import('./modules/alerts/center').runAlertCheck;
    openEventDay?: (eventId: string) => void;
    selectTab?: (view: string, tab: string) => void;
    renderHomeStrip?: () => void;
  };
}
