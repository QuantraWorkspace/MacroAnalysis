// Local key-value settings (settings.json in the user data folder).
import type { IpcContext } from './context';

export function register(ctx: IpcContext) {
  const { handle, readSettings, writeSettings } = ctx;
  // Local settings key-value store
  handle('macro:get-setting', (_event, key) => {
    if (key === '__quantra_runtime_capabilities__') return { workspace: true, analytics: true, calendarExport: true, sourcePopupWebview: true, researchStream: true };
    const settings = readSettings();
    return settings[key];
  });

  handle('macro:save-setting', (_event, key, val) => {
    const settings = readSettings();
    settings[key] = val;
    writeSettings(settings);
    return true;
  });

  handle('macro:get-all-settings', () => {
    return readSettings();
  });
}
