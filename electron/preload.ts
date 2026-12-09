import type { ElectronApi, IpcChannel } from './shared/ipc-channels';
const { contextBridge, ipcRenderer, shell } = require('electron');
const invoke = (channel: IpcChannel, ...args: unknown[]) => ipcRenderer.invoke(channel, ...args);
const on = (channel: IpcChannel, handler: (...args: any[]) => void) => ipcRenderer.on(channel, handler);
const off = (channel: IpcChannel, handler: (...args: any[]) => void) => ipcRenderer.removeListener(channel, handler);

// Reloading a renderer can load a new preload while the main process is older.
// Probe an existing channel before invoking handlers introduced by updates.
let runtimeCapabilities: any;
async function invokeCurrentHandler(capability: any, channel: any, payload?: any) {
  try {
    runtimeCapabilities ??= invoke('macro:get-setting', '__quantra_runtime_capabilities__').catch(() => null);
    const capabilities = await runtimeCapabilities;
    if (!capabilities?.[capability]) return { error: 'Fully quit the terminal (Cmd+Q), then reopen it to load the updated workspace, accuracy, and export services. Reloading the window is not enough.' };
    return await invoke(channel, ...(payload === undefined ? [] : [payload]));
  } catch {
    return { error: 'The desktop service is unavailable. Fully quit and reopen the terminal.' };
  }
}

const api: ElectronApi = {
  isElectron: true,
  backendStatus: () => invoke('macro:backend-status'),
  onBackendStatus: (fn) => { const h = (_e: any, st: any) => fn(st); on('backend-status', h); return () => off('backend-status', h); },
  log: (level, scope, message) => ipcRenderer.send(('macro:renderer-log' satisfies IpcChannel), { level, scope, message }),
  platform: process.platform,

  // Macro Data
  getData: () => invoke('macro:get-data'),
  saveData: (data) => invoke('macro:save-data', data),
  refreshFred: () => invoke('macro:refresh-fred'),

  // Intelligent Engine Forecast
  getForecast: () => invoke('macro:get-forecast'),
  generateForecast: () => invoke('macro:generate-forecast'),

  getGoldMarketData: (timeframe) => invoke('macro:gold-market-data', timeframe),
  analyzeTechnical: (payload) => invoke('macro:technical-analysis', payload),

  // USD economic calendar
  getWorkspace: () => invokeCurrentHandler('workspace', 'macro:workspace'),
  saveWorkspace: (payload) => invokeCurrentHandler('workspace', 'macro:workspace', payload),
  getAnalytics: () => invokeCurrentHandler('analytics', 'macro:get-analytics'),
  freezeGoldBias: (payload) => invoke('macro:freeze-gold-bias', payload),
  getAccuracy: () => invoke('macro:get-accuracy'),
  recordActual: (eventId, actual, sourceUrl) => invoke('macro:record-actual', eventId, actual, sourceUrl),
  getCalendar: () => invoke('macro:get-calendar'),
  getEventReactions: () => invoke('macro:event-reactions'),
  runFeed: (name: string, args?: string[], input?: unknown) => invoke('macro:feed', name, args || [], input),
  getFxScorecards: (refresh?: boolean) => invoke('macro:fx-scorecards', refresh === true),
  notify: (payload) => invoke('macro:notify', payload),
  onAlertClicked: (callback) => on('macro:alert-clicked', (_event, id) => callback(id)),
  getEventResearch: (eventId) => invoke('macro:get-event-research', eventId),
  researchEvent: (eventId, opts) => invoke('macro:research-event', eventId, opts),
  onResearchLog: (callback) => {
    const handler = (_event: any, entry: any) => callback(entry);
    on('macro:research-log', handler);
    return () => off('macro:research-log', handler);
  },
  exportEventAnalysis: (eventId, format) => invokeCurrentHandler('calendarExport', 'macro:export-event-analysis', { eventId, format }),

  // Local Storage & User Settings
  getSetting: (key) => invoke('macro:get-setting', key),
  saveSetting: (key, val) => invoke('macro:save-setting', key, val),
  getAllSettings: () => invoke('macro:get-all-settings'),

  // External Links
  openExternal: (url) => (/^https?:\/\//i.test(String(url || '').trim()) ? shell.openExternal(String(url).trim()) : Promise.resolve()),
  onOpenSource: (callback) => {
    const handler = (_event: any, payload: { url: string; title?: string }) => callback(payload);
    on('macro:open-source', handler);
    return () => off('macro:open-source', handler);
  },

  // Listeners
  onDataUpdated: (callback) => {
    const handler = (_event: any, value: any) => callback(value);
    on('macro:data-updated', handler);
    return () => off('macro:data-updated', handler);
  }
};
contextBridge.exposeInMainWorld('electronAPI', api);
export {};
