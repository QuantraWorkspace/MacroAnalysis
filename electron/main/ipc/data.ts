// Macro data snapshot, FRED benchmark refresh and the Intelligent Engine forecast.
import type { IpcContext } from './context';
const path = require('path');
const fs = require('fs');

export function register(ctx: IpcContext) {
  const { handle, PYTHON, PROJECT_DIR, SCRIPTS_DIR, UI_DIR, execFileAsync, dbCommand, saveSnapshot, readJsonFile, writeJsonFile, parseMarkedJson, ensureDataFile, getDataFilePath, getForecastFilePath, refreshForeignBenchmarks } = ctx;
  // Read macro data (prioritizing SQLite quantra.db)
  handle('macro:get-data', async () => {
    try {
      const dbData = await dbCommand('get-macro-snapshot', 'current');
      if (dbData && dbData.series && dbData.series.length > 0) {
        return dbData;
      }
    } catch (e) {
      console.warn('[IPC] SQLite snapshot query error, falling back:', e);
    }

    ensureDataFile();
    const data = await readJsonFile(getDataFilePath());
    if (data) return data;
    const fallback = await readJsonFile(path.join(UI_DIR, 'current.json'));
    if (fallback) return fallback;
    throw new Error('Macro data file is missing or invalid.');
  });

  // Save macro data to SQLite and local disk
  handle('macro:save-data', async (_event, payload) => {
    const savedDb = await saveSnapshot(payload);
    const savedFile = await writeJsonFile(getDataFilePath(), payload);
    return savedFile ? { success: true, savedDb } : { success: false, savedDb, error: 'Could not write the local data file.' };
  });

  // Refresh live benchmarks directly via FRED
  // Overlap guard: concurrent refresh requests share the one in flight.
  let fredRefresh: Promise<any> | null = null;
  handle('macro:refresh-fred', () => {
    if (!fredRefresh) fredRefresh = refreshFred().finally(() => { fredRefresh = null; });
    return fredRefresh;
  });
  async function refreshFred() {
    try {
      console.log('[FRED] Refreshing benchmark series directly...');

      // Merge into SQLite and local storage
      let data = await dbCommand('get-macro-snapshot', 'current');
      if (!data || !data.series) {
        ensureDataFile();
        data = await readJsonFile(getDataFilePath());
        if (!data) throw new Error('Macro data file is missing or invalid.');
      }
      const foreign = await refreshForeignBenchmarks(data.foreignBenchmarks || {});
      data.foreignBenchmarks = foreign;
      data.refreshedAt = new Date().toISOString();

      const savedDb = await saveSnapshot(data);
      const savedFile = await writeJsonFile(getDataFilePath(), data);
      if (!savedDb && !savedFile) throw new Error('Refreshed data could not be saved to SQLite or the local file.');

      // Also trigger python refresh if available and python script exists
      const pyScript = path.join(PROJECT_DIR, 'scripts', 'live_data.py');
      if (fs.existsSync(pyScript)) {
        try {
          execFileAsync(PYTHON, [pyScript]).catch((e: any) => console.log('Background py refresh note:', e.message));
        } catch (e) {
          // non-blocking
        }
      }

      return { success: true, foreign, refreshedAt: data.refreshedAt, savedDb, savedFile };
    } catch (err: any) {
      console.error('[FRED] Refresh error:', err);
      return { success: false, error: err.message };
    }
  }
  // Get forecast from SQLite quantra.db
  handle('macro:get-forecast', async () => {
    try {
      const dbForecast = await dbCommand('get-forecast');
      if (dbForecast && dbForecast.predictions) {
        return dbForecast;
      }
    } catch (e) {
      console.warn('[IPC] SQLite forecast query error:', e);
    }
    return readJsonFile(getForecastFilePath());
  });

  // Generate forecast using python script with SQLite source
  handle('macro:generate-forecast', async () => {
    try {
      const { stdout } = await execFileAsync(PYTHON, [path.join(SCRIPTS_DIR, 'forecast_cli.py'), getDataFilePath()], { cwd: SCRIPTS_DIR, timeout: 600000, maxBuffer: 10000000 });
      const result = parseMarkedJson(stdout);

      const saved = await writeJsonFile(getForecastFilePath(), result);
      return { success: true, forecast: result, saved };
    } catch (err: any) {
      console.error('[Forecast] Error generating forecast:', err);
      return { success: false, error: err.message };
    }
  });
}
