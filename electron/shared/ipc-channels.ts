// Every IPC channel between main and preload. Type-only on the preload side (the sandboxed preload
// cannot require local files), so a typo in either process is a compile error, not a silent no-op.
export const IPC_CHANNELS = [
  'backend-status',
  'macro:alert-clicked',
  'macro:backend-status',
  'macro:data-updated',
  'macro:event-reactions',
  'macro:export-event-analysis',
  'macro:feed',
  'macro:freeze-gold-bias',
  'macro:fx-scorecards',
  'macro:generate-forecast',
  'macro:get-accuracy',
  'macro:get-all-settings',
  'macro:get-analytics',
  'macro:get-calendar',
  'macro:get-data',
  'macro:get-event-research',
  'macro:get-forecast',
  'macro:get-setting',
  'macro:gold-market-data',
  'macro:notify',
  'macro:open-source',
  'macro:record-actual',
  'macro:refresh-fred',
  'macro:renderer-log',
  'macro:research-event',
  'macro:research-log',
  'macro:save-data',
  'macro:save-setting',
  'macro:technical-analysis',
  'macro:workspace',
] as const;

export type IpcChannel = (typeof IPC_CHANNELS)[number];

// The API the preload exposes as window.electronAPI. The preload object must satisfy this shape, so a renamed or
// dropped method is a compile error. Results stay `any`: each handler returns its script's JSON or { error }.
type Invoke<A extends unknown[] = []> = (...args: A) => Promise<any>;
export interface ElectronApi {
  isElectron: true;
  platform: string;
  backendStatus: Invoke;
  onBackendStatus: (fn: (status: any) => void) => () => void;
  log: (level: string, scope: string, message: string) => void;
  getData: Invoke;
  saveData: Invoke<[data: unknown]>;
  refreshFred: Invoke;
  getForecast: Invoke;
  generateForecast: Invoke;
  getGoldMarketData: Invoke<[timeframe: string]>;
  analyzeTechnical: Invoke<[payload: unknown]>;
  getWorkspace: Invoke;
  saveWorkspace: Invoke<[payload: unknown]>;
  getAnalytics: Invoke;
  freezeGoldBias: Invoke<[payload?: unknown]>;
  getAccuracy: Invoke;
  recordActual: Invoke<[eventId: string, actual: string, sourceUrl: string]>;
  getCalendar: Invoke;
  getEventReactions: Invoke;
  runFeed: Invoke<[name: string, args?: string[], input?: unknown]>;
  getFxScorecards: Invoke<[refresh?: boolean]>;
  notify: Invoke<[payload: unknown]>;
  onAlertClicked: (callback: (id: string | null) => void) => void;
  getEventResearch: Invoke<[eventId: string]>;
  researchEvent: Invoke<[eventId: string, opts?: { force?: boolean }]>;
  onResearchLog: (callback: (entry: any) => void) => () => void;
  exportEventAnalysis: Invoke<[eventId: string, format: 'xlsx' | 'pdf']>;
  getSetting: Invoke<[key: string]>;
  saveSetting: Invoke<[key: string, value: unknown]>;
  getAllSettings: Invoke;
  openExternal: (url: string) => Promise<void>;
  onOpenSource: (callback: (payload: { url: string; title?: string }) => void) => () => void;
  onDataUpdated: (callback: (value: unknown) => void) => () => void;
}
