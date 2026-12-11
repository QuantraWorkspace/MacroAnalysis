require('./legacy-migration');   // first: renames the app and carries over data from its former name before runtime reads it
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
const JSON_MARKER = '__MACRO_TERMINAL_JSON__';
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
  } catch (err: any) {
    if (err?.code !== 'ENOENT') console.warn(`[IO] Could not read JSON ${filePath}:`, err.message);
    return null;
  }
}

async function writeJsonFile(filePath: string, data: unknown): Promise<boolean> {
  try {
    await fs.promises.writeFile(filePath, JSON.stringify(data, null, 2), 'utf-8');
    return true;
  } catch (err: any) {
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

const RESEARCH_STREAM_PREFIX = '__MT_STREAM__';

function emitResearchLog(eventId: string, entry: Record<string, unknown>) {
  try {
    mainWindow?.webContents?.send?.(('macro:research-log' satisfies IpcChannel), { eventId, ...entry });
  } catch {}
}

function streamResearchCommand(eventId: string, force = false): Promise<any> {
  return new Promise(resolve => {
    const args = ['-u', path.join(PROJECT_DIR, 'scripts', 'economic_calendar.py'), 'research', '--data', getDataFilePath(), '--event', eventId];
    if (force) args.push('--force');
    let child: any;
    try {
      child = spawn(PYTHON, args, {
        env: { ...process.env, PYTHONUNBUFFERED: '1', MACRO_TERMINAL_STREAM: '1' },
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch {
      resolve({ error: 'The calendar service is unavailable. Please try again.' });
      return;
    }

    let settled = false;
    let stdout = '';
    let stderrBuf = '';
    const finish = (result: any) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };

    const flushLine = (rawLine: string) => {
      const line = rawLine.trim();
      if (!line) return;
      if (line.startsWith(RESEARCH_STREAM_PREFIX)) {
        try {
          const parsed = JSON.parse(line.slice(RESEARCH_STREAM_PREFIX.length));
          if (parsed && typeof parsed === 'object') {
            emitResearchLog(eventId, parsed);
            return;
          }
        } catch {}
      }
      emitResearchLog(eventId, { ts: Date.now() / 1000, stage: 'engine', level: 'warn', tag: 'LOG', msg: line.slice(0, 400) });
    };

    const timer = setTimeout(() => {
      try { child.kill(); } catch {}
      emitResearchLog(eventId, { ts: Date.now() / 1000, stage: 'error', level: 'error', tag: 'TIMEOUT', msg: 'Analysis timed out after 190s.' });
      finish({ error: 'The calendar service is unavailable or timed out. Please try again.' });
    }, 190000);

    child.stdout?.on('data', (chunk: Buffer) => {
      if (stdout.length < 2000000) stdout += chunk.toString('utf8');
    });
    child.stderr?.on('data', (chunk: Buffer) => {
      stderrBuf += chunk.toString('utf8');
      let nl = stderrBuf.indexOf('\n');
      while (nl !== -1) {
        flushLine(stderrBuf.slice(0, nl));
        stderrBuf = stderrBuf.slice(nl + 1);
        nl = stderrBuf.indexOf('\n');
      }
    });
    child.on('error', () => {
      finish({ error: 'The calendar service is unavailable or timed out. Please try again.' });
    });
    child.on('close', () => {
      if (stderrBuf) flushLine(stderrBuf);
      try {
        finish(JSON.parse(stdout));
      } catch {
        finish({ error: 'The calendar service is unavailable or timed out. Please try again.' });
      }
    });
  });
}

async function calendarCommand(action: string, eventId?: string, payload?: any) {
  if (!['calendar', 'accuracy'].includes(action) && (typeof eventId !== 'string' || !/^[a-f0-9]{24}$/.test(eventId))) return { error: 'Invalid calendar event.' };
  if (action === 'research' && eventId) {
    return streamResearchCommand(eventId, Boolean(payload?.force));
  }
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

async function exportEventAnalysis(payload: any) {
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

// Load .env from DATA_HOME (or project root), falling back to bundled seed.env for unset keys
try {
  const dotenv = require('dotenv');
  const dataEnvPath = path.join(runtime.DATA_HOME, '.env');
  const projectEnvPath = path.join(PROJECT_DIR, '.env');
  const targetEnvPath = fs.existsSync(dataEnvPath) ? dataEnvPath : projectEnvPath;
  if (fs.existsSync(targetEnvPath)) {
    dotenv.config({ path: targetEnvPath, quiet: true });
  } else if (fs.existsSync(runtime.SEED_ENV)) {
    dotenv.config({ path: runtime.SEED_ENV, quiet: true });
  }
} catch (_e) {
  // dotenv optional
}

let mainWindow: any = null;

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

function extractDataFromHtml(htmlPath: string): string | null {
  try {
    if (!fs.existsSync(htmlPath)) return null;
    const html = fs.readFileSync(htmlPath, 'utf-8');
    const marker = 'const DATA = ';
    const start = html.indexOf(marker);
    if (start === -1) return null;
    const jsonStart = start + marker.length;
    const end = html.indexOf(';</script>', jsonStart);
    if (end === -1) return null;
    const rawJson = html.slice(jsonStart, end).trim();
    const parsed = JSON.parse(rawJson);
    if (!parsed || typeof parsed !== 'object') return null;
    return JSON.stringify(parsed, null, 2);
  } catch (err) {
    console.error('[Storage] Error extracting initial data from index.html:', err);
    return null;
  }
}

// Seed local storage with default current.json (or embedded index.html snapshot) if missing
function ensureDataFile() {
  const target = getDataFilePath();
  if (!fs.existsSync(target)) {
    let seeded = false;
    const candidates = [
      path.join(UI_DIR, 'current.json')
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) {
        try {
          fs.mkdirSync(path.dirname(target), { recursive: true });
          fs.copyFileSync(c, target);
          console.log(`[Storage] Initialized local storage from ${c}`);
          seeded = true;
          break;
        } catch (err) {
          console.error('[Storage] Error copying initial data:', err);
        }
      }
    }
    if (!seeded) {
      const htmlPath = path.join(UI_DIR, 'index.html');
      const extracted = extractDataFromHtml(htmlPath);
      if (extracted) {
        try {
          fs.mkdirSync(path.dirname(target), { recursive: true });
          fs.writeFileSync(target, extracted, 'utf-8');
          console.log(`[Storage] Initialized local storage from ${htmlPath}`);
        } catch (err) {
          console.error('[Storage] Error writing initial data from index.html:', err);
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

function writeSettings(settings: any) {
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
async function fetchFredSeries(seriesId: any) {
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

async function fetchLatestFredPoint(seriesId: any, fallback: any) {
  let lastError: any;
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
      ? saved : { ...DEFAULT_BENCHMARKS[key as keyof typeof DEFAULT_BENCHMARKS], source: 'default' };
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

function isHttpUrl(url: unknown): boolean {
  return /^https?:\/\//i.test(String(url || '').trim());
}

// Create the native window
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1100,
    minHeight: 720,
    title: 'Macro Terminal',
    icon: path.join(PROJECT_DIR, 'assets', process.platform === 'darwin' ? 'AppIcon.icns' : 'icon.png'),
    backgroundColor: '#010318',
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 16, y: 16 } } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true,
      spellcheck: false,
      devTools: true
    }
  });

  if (mainWindow.webContents) {
    mainWindow.webContents.on?.('will-attach-webview', (event: any, webPreferences: any, params: any) => {
      delete webPreferences.preload;
      webPreferences.nodeIntegration = false;
      webPreferences.contextIsolation = true;
      webPreferences.sandbox = true;
      if (!isHttpUrl(params?.src)) {
        event.preventDefault();
      }
    });
    mainWindow.webContents.setWindowOpenHandler?.(({ url }: { url: string }) => {
      if (isHttpUrl(url)) {
        mainWindow?.webContents?.send?.(('macro:open-source' satisfies IpcChannel), { url });
      }
      return { action: 'deny' };
    });
    mainWindow.webContents.on?.('will-navigate', (event: any, url: string) => {
      if (isHttpUrl(url)) {
        event.preventDefault();
        mainWindow?.webContents?.send?.(('macro:open-source' satisfies IpcChannel), { url });
      }
    });
  }

  const indexPath = path.join(UI_DIR, 'index.html');
  mainWindow.loadFile(indexPath);

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// Setup IPC handlers
// IPC handlers, one module per domain under electron/main/ipc/. Each gets the same context.
function registerIpcHandlers() {
  const ctx: import('./main/ipc/context').IpcContext = {
    handle, ipcMain, runtime, PYTHON, PROJECT_DIR, SCRIPTS_DIR, UI_DIR, execFileAsync, getMainWindow: () => mainWindow,
    dbCommand, calendarCommand, exportEventAnalysis, saveSnapshot, readJsonFile, writeJsonFile, parseMarkedJson,
    ensureDataFile, getDataFilePath, getForecastFilePath, readSettings, writeSettings, refreshForeignBenchmarks,
  };
  for (const domain of [
    require('./main/ipc/data'), require('./main/ipc/markets'), require('./main/ipc/workspace'), require('./main/ipc/analytics'),
    require('./main/ipc/calendar'), require('./main/ipc/system'), require('./main/ipc/settings'),
  ] as Array<typeof import('./main/ipc/data')>) domain.register(ctx);
}

// Installed Windows builds update themselves from the public releases repo: download quietly, install on quit.
function startAutoUpdate() {
  if (!app.isPackaged || process.platform !== 'win32') return;
  const { autoUpdater } = require('electron-updater');
  autoUpdater.logger = null;
  autoUpdater.on('error', (e: any) => runtime.log('warn', 'updater', e.message));
  autoUpdater.on('update-not-available', (info: any) => runtime.log('info', 'updater', `up to date: v${info.version}`));
  autoUpdater.on('update-available', (info: any) => runtime.log('info', 'updater', `downloading v${info.version}`));
  autoUpdater.on('update-downloaded', (info: any) => {
    runtime.log('info', 'updater', `downloaded v${info.version}`);
    new Notification({ title: 'Macro Terminal update ready', body: `Version ${info.version} installs when you close the app.` }).show();
  });
  const check = () => autoUpdater.checkForUpdates().catch((e: any) => runtime.log('warn', 'updater', e.message));
  check();
  setInterval(check, UPDATE_CHECK_MS);
}

// App lifecycle
app.whenReady().then(() => {
  app.setName('Macro Terminal');
  if (process.platform === 'darwin' && app.dock) app.dock.setIcon(path.join(PROJECT_DIR, 'assets', 'icon.png'));
  ensureDataFile();
  registerIpcHandlers();
  if (process.env.QUANTRA_IPC_SMOKE_TEST !== '1') createWindow();
  runtime.log('info', 'app', `start v${app.getVersion()} packaged=${app.isPackaged} project=${PROJECT_DIR}`);
  runtime.onBackendStatus((st: any) => BrowserWindow.getAllWindows().forEach((w: any) => { try { w.webContents.send(('backend-status' satisfies IpcChannel), st); } catch {} }));
  runtime.startHeartbeat();
  startAutoUpdate();
  // Optional local web API (browser mode on 127.0.0.1): supervised and restarted with backoff if it dies.
  if (process.env.MACRO_TERMINAL_SERVE === '1' || readSettings().serveDashboard === true) runtime.supervise('serve_dashboard', [path.join(SCRIPTS_DIR, 'serve_dashboard.py')]);

  app.on('web-contents-created', (_event: any, contents: any) => {
    if (contents?.getType?.() !== 'webview') return;
    contents.setWindowOpenHandler?.(({ url }: { url: string }) => {
      if (isHttpUrl(url)) contents.loadURL(url);
      return { action: 'deny' };
    });
    contents.on?.('will-navigate', (navEvent: any, url: string) => {
      if (!isHttpUrl(url)) navEvent.preventDefault();
    });
  });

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
