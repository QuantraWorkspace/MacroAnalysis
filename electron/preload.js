"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const { contextBridge, ipcRenderer, shell } = require('electron');
contextBridge.exposeInMainWorld('electronAPI', {
    isElectron: true,
    platform: process.platform,
    // Macro Data
    getData: () => ipcRenderer.invoke('macro:get-data'),
    saveData: (data) => ipcRenderer.invoke('macro:save-data', data),
    refreshFred: () => ipcRenderer.invoke('macro:refresh-fred'),
    // Intelligent Engine Forecast
    getForecast: () => ipcRenderer.invoke('macro:get-forecast'),
    generateForecast: () => ipcRenderer.invoke('macro:generate-forecast'),
    // USD economic calendar
    getCalendar: () => ipcRenderer.invoke('macro:get-calendar'),
    getEventResearch: (eventId) => ipcRenderer.invoke('macro:get-event-research', eventId),
    researchEvent: (eventId) => ipcRenderer.invoke('macro:research-event', eventId),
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
