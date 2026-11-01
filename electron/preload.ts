const { contextBridge, ipcRenderer, shell } = require('electron');

// Reloading a renderer can load a new preload while the main process is older.
// Probe an existing channel before invoking handlers introduced by updates.
let runtimeCapabilities;
async function invokeCurrentHandler(capability, channel, payload?) {
  try {
    runtimeCapabilities ??= ipcRenderer.invoke('macro:get-setting', '__quantra_runtime_capabilities__').catch(() => null);
    const capabilities = await runtimeCapabilities;
    if (!capabilities?.[capability]) return { error: 'Fully quit the terminal (Cmd+Q), then reopen it to load the updated workspace, accuracy, and export services. Reloading the window is not enough.' };
    return await ipcRenderer.invoke(channel, ...(payload === undefined ? [] : [payload]));
  } catch {
    return { error: 'The desktop service is unavailable. Fully quit and reopen the terminal.' };
  }
}

contextBridge.exposeInMainWorld('electronAPI', {
  isElectron: true,
  backendStatus: () => ipcRenderer.invoke('macro:backend-status'),
  onBackendStatus: (fn) => { const h = (_e, st) => fn(st); ipcRenderer.on('backend-status', h); return () => ipcRenderer.removeListener('backend-status', h); },
  log: (level, scope, message) => ipcRenderer.send('macro:renderer-log', { level, scope, message }),
  platform: process.platform,

  // Macro Data
  getData: () => ipcRenderer.invoke('macro:get-data'),
  saveData: (data) => ipcRenderer.invoke('macro:save-data', data),
  refreshFred: () => ipcRenderer.invoke('macro:refresh-fred'),

  // Intelligent Engine Forecast
  getForecast: () => ipcRenderer.invoke('macro:get-forecast'),
  generateForecast: () => ipcRenderer.invoke('macro:generate-forecast'),

  getGoldMarketData: (timeframe) => ipcRenderer.invoke('macro:gold-market-data', timeframe),
  analyzeTechnical: (payload) => ipcRenderer.invoke('macro:technical-analysis', payload),

  // USD economic calendar
  getWorkspace: () => invokeCurrentHandler('workspace', 'macro:workspace'),
  saveWorkspace: (payload) => invokeCurrentHandler('workspace', 'macro:workspace', payload),
  getAnalytics: () => invokeCurrentHandler('analytics', 'macro:get-analytics'),
  freezeGoldBias: (payload) => ipcRenderer.invoke('macro:freeze-gold-bias', payload),
  getAccuracy: () => ipcRenderer.invoke('macro:get-accuracy'),
  recordActual: (eventId, actual, sourceUrl) => ipcRenderer.invoke('macro:record-actual', eventId, actual, sourceUrl),
  getCalendar: () => ipcRenderer.invoke('macro:get-calendar'),
  getEventReactions: () => ipcRenderer.invoke('macro:event-reactions'),
  runFeed: (name: string, args?: string[], input?: unknown) => ipcRenderer.invoke('macro:feed', name, args || [], input),
  getFxScorecards: (refresh?: boolean) => ipcRenderer.invoke('macro:fx-scorecards', refresh === true),
  notify: (payload) => ipcRenderer.invoke('macro:notify', payload),
  onAlertClicked: (callback) => ipcRenderer.on('macro:alert-clicked', (_event, id) => callback(id)),
  getEventResearch: (eventId) => ipcRenderer.invoke('macro:get-event-research', eventId),
  researchEvent: (eventId) => ipcRenderer.invoke('macro:research-event', eventId),
  exportEventAnalysis: (eventId, format) => invokeCurrentHandler('calendarExport', 'macro:export-event-analysis', { eventId, format }),

  // Local Storage & User Settings
  getSetting: (key) => ipcRenderer.invoke('macro:get-setting', key),
  saveSetting: (key, val) => ipcRenderer.invoke('macro:save-setting', key, val),
  getAllSettings: () => ipcRenderer.invoke('macro:get-all-settings'),

  // External Links
  openExternal: (url) => shell.openExternal(url),

  // Listeners
  onDataUpdated: (callback) => {
    const handler = (_event, value) => callback(value);
    ipcRenderer.on('macro:data-updated', handler);
    return () => ipcRenderer.removeListener('macro:data-updated', handler);
  }
});
export {};
