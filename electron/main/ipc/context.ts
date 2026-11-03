// What main.ts hands to each IPC domain module: the handler registrar plus the shared helpers and paths.
// Type-only (no runtime code), so the domain modules stay independent of main.ts load order.
type Handle = (channel: import('../../shared/ipc-channels').IpcChannel, listener: (event: any, ...args: any[]) => any) => void;

export interface IpcContext {
  handle: Handle;
  ipcMain: any;
  runtime: any;
  PYTHON: string;
  PROJECT_DIR: string;
  SCRIPTS_DIR: string;
  UI_DIR: string;
  execFileAsync: (...args: any[]) => any;
  getMainWindow: () => any;
  dbCommand: (action: string, ...args: string[]) => Promise<any>;
  calendarCommand: (action: string, eventId?: string, payload?: object) => Promise<any>;
  exportEventAnalysis: (payload: any) => Promise<any>;
  saveSnapshot: (data: unknown) => Promise<boolean>;
  readJsonFile: (filePath: string) => Promise<any>;
  writeJsonFile: (filePath: string, data: unknown) => Promise<boolean>;
  parseMarkedJson: (stdout: string) => any;
  ensureDataFile: () => void;
  getDataFilePath: () => string;
  getForecastFilePath: () => string;
  readSettings: () => any;
  writeSettings: (settings: any) => void;
  refreshForeignBenchmarks: (previous?: any) => Promise<any>;
}
