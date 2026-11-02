const { app, BrowserWindow, ipcMain, net, dialog, Notification, crashReporter } = require('electron');
const runtime = require('./runtime');
const { IPC_CHANNELS } = require('./shared/ipc-channels') as typeof import('./shared/ipc-channels');
type IpcChannel = import('./shared/ipc-channels').IpcChannel;
const handle = (channel: IpcChannel, listener: Parameters<typeof ipcMain.handle>[1]) => ipcMain.handle(channel, listener);
void IPC_CHANNELS;
const { PROJECT_DIR, PYTHON } = runtime;
runtime.captureConsole();
runtime.installCrashHandling(app, crashReporter);
const path = require('path');
const fs = require('fs');
const { execFile, spawn } = require('child_process');
const { promisify } = require('util');
const execFileAsync = promisify(execFile);
const SCRIPTS_DIR = path.join(PROJECT_DIR, 'scripts');
const UI_DIR = path.join(PROJECT_DIR, 'electron', 'ui');
const UPDATE_CHECK_MS = 4 * 60 * 60 * 1000;
const JSON_MARKER = '__KAIROS_JSON__';
const FRED_CSV_URL = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id='; // keep in sync with scripts/config.py

// Pipe a snapshot into database.py over stdin (argv, no shell). Resolves true only on exit code 0.
function saveSnapshot(data: unknown): Promise<boolean> {
  return new Promise(resolve => {
    try {
      const child = spawn(PYTHON, [path.join(SCRIPTS_DIR, 'database.py'), 'save-macro-snapshot', 'current'], { stdio: ['pipe', 'ignore', 'pipe'] });
      let stderr = '';
      child.stderr.on('data', (chunk: Buffer) => { stderr += chunk.toString(); });
      child.on('error', (err: Error) => { console.warn('[DB] Snapshot save failed to start:', err.message); resolve(false); });
      child.on('close', (code: number) => {
        if (code !== 0) console.warn(`[DB] Snapshot save exited ${code}:`, stderr.trim().slice(0, 500));
        resolve(code === 0);
      });
      child.stdin.end(JSON.stringify(data));
    } catch (err) {
      console.warn('[DB] Snapshot save error:', err);
      resolve(false);
    }
  });
}

// Read and parse a JSON file; returns null (and logs) when missing or invalid.
async function readJsonFile(filePath: string): Promise<any> {
  try {
    return JSON.parse(await fs.promises.readFile(filePath, 'utf-8'));
  } catch (err) {
    if (err?.code !== 'ENOENT') console.warn(`[IO] Could not read JSON ${filePath}:`, err.message);
    return null;
  }
}

async function writeJsonFile(filePath: string, data: unknown): Promise<boolean> {
  try {
    await fs.promises.writeFile(filePath, JSON.stringify(data, null, 2), 'utf-8');
    return true;
  } catch (err) {
    console.warn(`[IO] Could not write ${filePath}:`, err.message);
    return false;
  }
}

// Last line of stdout that starts with the marker, parsed as JSON.
function parseMarkedJson(stdout: string) {
  const line = stdout.split('\n').reverse().find(l => l.startsWith(JSON_MARKER));
  if (!line) throw new Error('Script produced no result.');
  return JSON.parse(line.slice(JSON_MARKER.length));
}

async function dbCommand(action: string, ...args: string[]) {
  try {
    const scriptPath = path.join(PROJECT_DIR, 'scripts', 'database.py');
    const fullArgs = [scriptPath, action, ...args];
    const { stdout } = await execFileAsync(PYTHON, fullArgs, { timeout: 30000, maxBuffer: 10000000 });
    return JSON.parse(stdout);
  } catch (err) {
    console.error(`[DB Command ${action} Error]:`, err);
    return null;
  }
}

async function calendarCommand(action: string, eventId?: string, payload?: object) {
  if (!['calendar', 'accuracy'].includes(action) && (typeof eventId !== 'string' || !/^[a-f0-9]{24}$/.test(eventId))) return { error: 'Invalid calendar event.' };
  try {
    const args = [path.join(PROJECT_DIR, 'scripts', 'economic_calendar.py'), action, '--data', getDataFilePath()];
    if (eventId) args.push('--event', eventId);
    const command = execFileAsync(PYTHON, args, { timeout: 190000, maxBuffer: 2000000 });
    if (payload) command.child.stdin.end(JSON.stringify(payload));
    const { stdout } = await command;
    return JSON.parse(stdout);
  } catch {
    return { error: 'The calendar service is unavailable or timed out. Please try again.' };
  }
}

async function exportEventAnalysis(payload) {
  const { eventId, format } = payload || {};
  if (typeof eventId !== 'string' || !/^[a-f0-9]{24}$/.test(eventId)) return { error: 'Invalid calendar event.' };
  if (!['xlsx', 'pdf'].includes(format)) return { error: 'Choose Excel or PDF for the export.' };
  try {
    const args = [path.join(PROJECT_DIR, 'scripts', 'analysis_export.py'), '--event', eventId, '--format', format];
    const { stdout } = await execFileAsync(PYTHON, args, { timeout: 30000, maxBuffer: 15000000 });
    const result = JSON.parse(stdout);
    if (result.error) return { error: result.error };
    const expectedMime = format === 'pdf' ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
    if (result.mime !== expectedMime || typeof result.filename !== 'string' || typeof result.content !== 'string' || !/^[A-Za-z0-9+/]*={0,2}$/.test(result.content)) throw new Error('Invalid export');
    const filename = path.basename(result.filename).replace(/[^a-zA-Z0-9._-]/g, '_');
    if (!filename.endsWith(`.${format}`)) throw new Error('Invalid export name');
    const data = Buffer.from(result.content, 'base64');
    if (!data.length) throw new Error('Empty export');
    const options = {
      title: 'Export Economic Analysis', defaultPath: filename,
      filters: [{ name: format === 'pdf' ? 'PDF document' : 'Excel workbook', extensions: [format] }],
    };
    const selection = mainWindow ? await dialog.showSaveDialog(mainWindow, options) : await dialog.showSaveDialog(options);
    if (selection.canceled || !selection.filePath) return { canceled: true };
    await fs.promises.writeFile(selection.filePath, data);
    return { success: true, filename: path.basename(selection.filePath) };
  } catch {
    return { error: 'The analysis could not be exported. Please try again.' };
  }
}

// Load .env from project root if present
try {
  require('dotenv').config({ path: path.join(PROJECT_DIR, '.env') });
} catch (e) {
  // dotenv optional
}

let mainWindow = null;

// Paths for local persistence in user application directory
function getUserDataDir() {
  return app.getPath('userData');
}

function getDataFilePath() {
  return path.join(getUserDataDir(), 'current_macro_data.json');
}

function getForecastFilePath() {
  return path.join(getUserDataDir(), 'forecast.json');
}

function getSettingsFilePath() {
  return path.join(getUserDataDir(), 'settings.json');
}

// Seed local storage with default current.json if missing
function ensureDataFile() {
  const target = getDataFilePath();
  if (!fs.existsSync(target)) {
    const candidates = [
      path.join(UI_DIR, 'current.json')
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) {
        try {
          fs.copyFileSync(c, target);
          console.log(`[Storage] Initialized local storage from ${c}`);
          break;
        } catch (err) {
          console.error('[Storage] Error copying initial data:', err);
        }
      }
    }
  }

  // Also check forecast file
  const forecastTarget = getForecastFilePath();
  if (!fs.existsSync(forecastTarget)) {
    const defaultForecast = path.join(UI_DIR, 'forecast.json');
    if (fs.existsSync(defaultForecast)) {
      try {
        fs.copyFileSync(defaultForecast, forecastTarget);
      } catch (err) {
        // silent
      }
    }
  }
}

// Local Settings storage
function readSettings() {
  try {
    const p = getSettingsFilePath();
    if (fs.existsSync(p)) {
      return JSON.parse(fs.readFileSync(p, 'utf-8'));
    }
  } catch (err) {
    console.error('[Storage] Error reading settings:', err);
  }
  return {};
}

function writeSettings(settings) {
  try {
    const p = getSettingsFilePath();
    fs.writeFileSync(p, JSON.stringify(settings, null, 2), 'utf-8');
  } catch (err) {
    console.error('[Storage] Error writing settings:', err);
  }
}

// Verified latest benchmark fallbacks (updated from official September 2026 releases)
const DEFAULT_BENCHMARKS = {
  tips10y: { value: 2.85, date: '2026-09-24' },  // US 10Y TIPS Real Yield
  de10y: { value: 3.18, date: '2026-08-01' },    // German 10Y Bund
  jp10y: { value: 2.94, date: '2026-08-01' },    // Japan 10Y JGB
  gb10y: { value: 4.98, date: '2026-08-01' },    // UK 10Y Gilt
  au10y: { value: 5.01, date: '2026-08-01' },    // Australia 10Y Sovereign
  ecbRate: { value: 3.00, date: '2026-08-01' },  // ECB Deposit Rate
  bojRate: { value: 0.25, date: '2026-08-01' },  // BOJ Policy Rate
  auRate: { value: 4.35, date: '2026-08-01' },   // RBA Cash Rate
};

// Fetch single FRED series via HTTPS
async function fetchFredSeries(seriesId) {
  const url = FRED_CSV_URL + encodeURIComponent(seriesId);
  const res = await net.fetch(url, {
    headers: {
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
      Accept: 'text/csv,text/plain,*/*'
    },
    signal: AbortSignal.timeout(20000)
  });

  if (!res.ok) {
    throw new Error(`FRED fetch failed for ${seriesId}: HTTP ${res.status}`);
  }

  const text = await res.text();
  const lines = text.trim().split('\n');
  const rows = [];

  for (let i = 1; i < lines.length; i++) {
    const parts = lines[i].split(',');
    if (parts.length < 2) continue;
    const d = parts[0].trim();
    const valStr = parts[1].trim();

    if (!d || !valStr || valStr === '.' || valStr === '') continue;
    const v = parseFloat(valStr);
    if (Number.isFinite(v)) {
      rows.push({ date: d, value: v });
    }
  }

  return rows;
}

async function fetchLatestFredPoint(seriesId, fallback) {
  let lastError;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const rows = await fetchFredSeries(seriesId);
      if (!rows.length) throw new Error('No numeric observations returned');
      const last = rows[rows.length - 1];
      return { value: last.value, date: last.date, status: 'live', fetchedAt: new Date().toISOString() };
    } catch (err) {
      lastError = err;
    }
  }
  console.warn(`[FRED] Could not fetch series ${seriesId} after two attempts (${lastError.message}); retaining ${fallback.date} reading.`);
  return { ...fallback, status: 'stale', error: lastError.message };
}

// Preserve saved observations when the upstream service is unavailable.
async function refreshForeignBenchmarks(previous: any = {}) {
  const series = {
    de10y: 'IRLTLT01DEM156N', jp10y: 'IRLTLT01JPM156N',
    gb10y: 'IRLTLT01GBM156N', au10y: 'IRLTLT01AUM156N',
    tips10y: 'DFII10', ecbRate: 'ECBDFR',
    bojRate: 'IRSTCB01JPM156N', auRate: 'IRSTCI01AUM156N'
  };
  const entries = await Promise.all(Object.entries(series).map(async ([key, id]) => {
    const saved = previous[key];
    const fallback = saved && Number.isFinite(saved.value) && saved.date
      ? saved : { ...DEFAULT_BENCHMARKS[key], source: 'default' };
    return [key, await fetchLatestFredPoint(id, fallback)];
  }));
  const result = Object.fromEntries(entries);
  const allLive = Object.values(result).every((point: any) => point.status === 'live');
  return {
    ...result,
    fetchedAt: allLive ? new Date().toISOString() : previous.fetchedAt || null,
    attemptedAt: new Date().toISOString(),
    stale: !allLive
  };
}

// Create the native window
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1100,
    minHeight: 720,
    title: 'Kairos Macro Terminal',
    icon: path.join(PROJECT_DIR, 'assets', process.platform === 'darwin' ? 'AppIcon.icns' : 'icon.png'),
    backgroundColor: '#010318',
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 16, y: 16 } } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
      devTools: true
    }
  });

  const indexPath = path.join(UI_DIR, 'index.html');
  mainWindow.loadFile(indexPath);

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// Setup IPC handlers
function registerIpcHandlers() {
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
          execFileAsync(PYTHON, [pyScript]).catch(e => console.log('Background py refresh note:', e.message));
        } catch (e) {
          // non-blocking
        }
      }

      return { success: true, foreign, refreshedAt: data.refreshedAt, savedDb, savedFile };
    } catch (err) {
      console.error('[FRED] Refresh error:', err);
      return { success: false, error: err.message };
    }
  }

  handle('macro:gold-market-data', async (_event, timeframe) => {
    try {
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'gold_market_data.py')], { timeout: 30000, maxBuffer: 1000000 });
      command.child.stdin.end(JSON.stringify({ timeframe }));
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Gold feed is unavailable or timed out.' }; }
  });

  handle('macro:technical-analysis', async (_event, payload) => {
    try {
      const input = JSON.stringify(payload);
      if (input.length > 200000) return { error: 'Request too large.' };
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'technical_analysis.py')], { timeout: 130000, maxBuffer: 1000000 });
      command.child.stdin.end(input);
      const { stdout } = await command;
      return JSON.parse(stdout);
    } catch {
      return { error: 'Technical analysis is unavailable or timed out. Try again.' };
    }
  });

  // Shared USD calendar and grounded Intelligent Engine research backend.
  handle('macro:workspace', async (_event, payload) => {
    try {
      const input = payload === undefined ? null : JSON.stringify(payload);
      if (input && input.length > 20000) return { error: 'Workspace request is too large.' };
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'workspace.py'), ...(input ? ['write'] : [])], { timeout: 30000, maxBuffer: 4000000 });
      if (input) command.child.stdin.end(input);
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Workspace could not be read or saved.' }; }
  });
  handle('macro:get-analytics', async () => {
    try {
      const { stdout } = await execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'app_accuracy.py')], { timeout: 30000, maxBuffer: 2000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'Accuracy dashboard is unavailable.' }; }
  });
  handle('macro:freeze-gold-bias', async (_event, payload) => {
    try {
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'app_accuracy.py'), 'freeze-gold-bias'], { timeout: 15000, maxBuffer: 1000000 });
      command.child.stdin.end(JSON.stringify(payload || {}));
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Gold bias could not be frozen.' }; }
  });
  handle('macro:get-accuracy', () => calendarCommand('accuracy'));
  handle('macro:record-actual', (_event, eventId, actual, sourceUrl) => {
    if (typeof actual !== 'string' || actual.length > 100 || typeof sourceUrl !== 'string' || sourceUrl.length > 2000) return { error: 'Invalid actual or source URL.' };
    return calendarCommand('record-actual', eventId, { actual, sourceUrl });
  });
  handle('macro:get-calendar', () => calendarCommand('calendar'));
  handle('macro:event-reactions', async () => {
    try {
      const { stdout } = await execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'event_reaction.py')], { timeout: 60000, maxBuffer: 2000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'Event reaction data is unavailable or timed out.' }; }
  });
  handle('macro:fx-scorecards', async (_event, refresh) => {
    try {
      const args = [path.join(PROJECT_DIR, 'scripts', 'fx_scorecards.py')];
      if (refresh === true) args.push('--refresh');
      const { stdout } = await execFileAsync(PYTHON, args, { timeout: 240000, maxBuffer: 4000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'FX scorecard data is unavailable or timed out.' }; }
  });
  // Whitelisted data scripts (scripts/feeds.json): argv only, optional JSON on stdin.
  const FEEDS = JSON.parse(fs.readFileSync(path.join(SCRIPTS_DIR, 'feeds.json'), 'utf-8'));
  handle('macro:feed', async (_event, name, args, input) => {
    const spec = typeof name === 'string' && !name.startsWith('_') ? FEEDS[name] : null;
    if (!spec) return { error: 'Unknown feed.' };
    const list = Array.isArray(args) ? args.map(String) : [];
    const ok = list.every(a => (spec.flags || []).includes(a) || (spec.commands || []).includes(a) || (spec.series && /^[A-Z0-9]{2,20}$/.test(a)));
    if (!ok) return { error: 'Argument not allowed for this feed.' };
    try {
      const command = execFileAsync(PYTHON, [path.join(SCRIPTS_DIR, spec.script), ...list], { cwd: SCRIPTS_DIR, timeout: spec.timeoutMs, maxBuffer: 8000000 });
      command.child.stdin.end(input === undefined ? '' : JSON.stringify(input));
      return JSON.parse((await command).stdout);
    } catch (err) {
      console.warn(`[feed] ${name} failed:`, err.message);
      return { error: 'Feed is unavailable or timed out.' };
    }
  });
  // Native desktop notification for an alert raised by the renderer's alert rules.
  handle('macro:notify', (_event, payload) => {
    const title = String(payload?.title || 'Kairos alert').slice(0, 120);
    const body = String(payload?.body || '').slice(0, 400);
    if (!Notification.isSupported()) return { shown: false };
    const note = new Notification({ title, body, silent: Boolean(payload?.silent) });
    note.on('click', () => { if (mainWindow) { mainWindow.show(); mainWindow.focus(); mainWindow.webContents.send(('macro:alert-clicked' satisfies IpcChannel), payload?.id || null); } });
    note.show();
    return { shown: true };
  });
  handle('macro:get-event-research', (_event, eventId) => calendarCommand('saved', eventId));
  handle('macro:research-event', (_event, eventId) => calendarCommand('research', eventId));
  handle('macro:export-event-analysis', (_event, payload) => exportEventAnalysis(payload));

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
    } catch (err) {
      console.error('[Forecast] Error generating forecast:', err);
      return { success: false, error: err.message };
    }
  });

  // Local settings key-value store
  handle('macro:get-setting', (_event, key) => {
    if (key === '__quantra_runtime_capabilities__') return { workspace: true, analytics: true, calendarExport: true };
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

  handle('macro:backend-status', () => runtime.backendStatus());
  ipcMain.on(('macro:renderer-log' satisfies IpcChannel), (_event, entry) => {
    const level = ['debug', 'info', 'warn', 'error'].includes(entry?.level) ? entry.level : 'info';
    runtime.log(level, `renderer.${String(entry?.scope || 'ui').slice(0, 40)}`, String(entry?.message || '').slice(0, 4000));
  });
}

// Installed Windows builds update themselves from the public releases repo: download quietly, install on quit.
function startAutoUpdate() {
  if (!app.isPackaged || process.platform !== 'win32') return;
  const { autoUpdater } = require('electron-updater');
  autoUpdater.logger = null;
  autoUpdater.on('error', e => runtime.log('warn', 'updater', e.message));
  autoUpdater.on('update-not-available', info => runtime.log('info', 'updater', `up to date: v${info.version}`));
  autoUpdater.on('update-available', info => runtime.log('info', 'updater', `downloading v${info.version}`));
  autoUpdater.on('update-downloaded', info => {
    runtime.log('info', 'updater', `downloaded v${info.version}`);
    new Notification({ title: 'Kairos update ready', body: `Version ${info.version} installs when you close the app.` }).show();
  });
  const check = () => autoUpdater.checkForUpdates().catch(e => runtime.log('warn', 'updater', e.message));
  check();
  setInterval(check, UPDATE_CHECK_MS);
}

// App lifecycle
app.whenReady().then(() => {
  app.setName('Kairos Macro Terminal');
  if (process.platform === 'darwin' && app.dock) app.dock.setIcon(path.join(PROJECT_DIR, 'assets', 'icon.png'));
  ensureDataFile();
  registerIpcHandlers();
  if (process.env.QUANTRA_IPC_SMOKE_TEST !== '1') createWindow();
  runtime.log('info', 'app', `start v${app.getVersion()} packaged=${app.isPackaged} project=${PROJECT_DIR}`);
  runtime.onBackendStatus(st => BrowserWindow.getAllWindows().forEach(w => { try { w.webContents.send(('backend-status' satisfies IpcChannel), st); } catch {} }));
  runtime.startHeartbeat();
  startAutoUpdate();
  // Optional local web API (browser mode on 127.0.0.1): supervised and restarted with backoff if it dies.
  if (process.env.KAIROS_SERVE === '1' || readSettings().serveDashboard === true) runtime.supervise('serve_dashboard', [path.join(SCRIPTS_DIR, 'serve_dashboard.py')]);

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
export {};
