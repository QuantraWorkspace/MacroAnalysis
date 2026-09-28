import { MacroPayload } from './macro';

export interface ElectronAPI {
  isElectron: boolean;
  platform: string;
  getData: () => Promise<MacroPayload>;
  saveData: (data: MacroPayload) => Promise<{ success: boolean; error?: string }>;
  refreshFred: () => Promise<{ success: boolean; foreign?: any; refreshedAt?: string; error?: string }>;
  getForecast: () => Promise<any>;
  generateForecast: () => Promise<{ success: boolean; forecast?: any; error?: string }>;
  getSetting: (key: string) => Promise<any>;
  saveSetting: (key: string, val: any) => Promise<boolean>;
  getAllSettings: () => Promise<Record<string, any>>;
  openExternal: (url: string) => Promise<void>;
  onDataUpdated: (callback: (data: MacroPayload) => void) => () => void;
}

declare global {
  interface Window {
    electronAPI?: ElectronAPI;
  }
}
