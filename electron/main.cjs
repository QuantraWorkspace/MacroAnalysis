const { app, BrowserWindow, ipcMain, shell, Menu } = require('electron');
const path = require('path');
const fs = require('fs');
const { exec } = require('child_process');
const { promisify } = require('util');
const execAsync = promisify(exec);

// Load .env from project root if present
try {
  require('dotenv').config({ path: path.join(__dirname, '..', '.env') });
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
      path.join(__dirname, '..', 'web', 'public', 'data', 'current.json'),
      path.join(__dirname, '..', 'dashboard', 'current.json')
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
    const defaultForecast = path.join(__dirname, '..', 'dashboard', 'forecast.json');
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

// Fetch single FRED series via HTTPS
async function fetchFredSeries(seriesId) {
  const url = `https://fred.stlouisfed.org/graph/fredgraph.csv?id=${seriesId}`;
  const res = await fetch(url, {
    headers: {
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
      Accept: 'text/csv,text/plain,*/*'
    },
    signal: AbortSignal.timeout(10000)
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

async function fetchLatestFredPoint(seriesId) {
  try {
    const rows = await fetchFredSeries(seriesId);
    if (!rows.length) return null;
    const last = rows[rows.length - 1];
    return { value: last.value, date: last.date };
  } catch (err) {
    console.warn(`[FRED] Could not fetch series ${seriesId}:`, err.message);
    return null;
  }
}

// Refresh international benchmarks
async function refreshForeignBenchmarks() {
  const [de10y, jp10y, gb10y, au10y, tips10y, ecbRate, bojRate, auRate] = await Promise.all([
    fetchLatestFredPoint('IRLTLT01DEM156N'), // German 10Y Bund
    fetchLatestFredPoint('IRLTLT01JPM156N'), // Japan 10Y JGB
    fetchLatestFredPoint('IRLTLT01GBM156N'), // UK 10Y Gilt
    fetchLatestFredPoint('IRLTLT01AUM156N'), // Australia 10Y Sovereign
    fetchLatestFredPoint('DFII10'),          // US 10Y TIPS Real Yield
    fetchLatestFredPoint('ECBDFR'),          // ECB Deposit Rate
    fetchLatestFredPoint('IRSTCB01JPM156N'), // BOJ Policy Rate
    fetchLatestFredPoint('IRSTCI01AUM156N'), // AU Cash / Call Rate
  ]);

  return {
    de10y,
    jp10y,
    gb10y,
    au10y,
    tips10y,
    ecbRate,
    bojRate,
    auRate,
    fetchedAt: new Date().toISOString()
  };
}

// Create the native window
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1100,
    minHeight: 720,
    backgroundColor: '#07090e',
    titleBarStyle: 'hiddenInset',
    trafficLightPosition: { x: 16, y: 16 },
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
      devTools: true
    }
  });

  const devUrl = 'http://localhost:3000';

  // In development, load localhost:3000; otherwise load static files
  if (process.env.NODE_ENV === 'development' || !app.isPackaged) {
    mainWindow.loadURL(devUrl).catch(() => {
      // If server is not ready yet, retry in 1s
      setTimeout(() => mainWindow.loadURL(devUrl), 1000);
    });
  } else {
    const indexPath = path.join(__dirname, '..', 'web', 'out', 'index.html');
    if (fs.existsSync(indexPath)) {
      mainWindow.loadFile(indexPath);
    } else {
      mainWindow.loadURL(devUrl);
    }
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// Setup IPC handlers
function registerIpcHandlers() {
  // Read macro data from local disk
  ipcMain.handle('macro:get-data', async () => {
    ensureDataFile();
    const filePath = getDataFilePath();
    try {
      const raw = fs.readFileSync(filePath, 'utf-8');
      return JSON.parse(raw);
    } catch (err) {
      console.error('[IPC] Failed to read macro data:', err);
      // Fallback
      const fallback = path.join(__dirname, '..', 'web', 'public', 'data', 'current.json');
      if (fs.existsSync(fallback)) {
        return JSON.parse(fs.readFileSync(fallback, 'utf-8'));
      }
      throw err;
    }
  });

  // Save macro data to local disk
  ipcMain.handle('macro:save-data', async (_event, payload) => {
    try {
      const filePath = getDataFilePath();
      fs.writeFileSync(filePath, JSON.stringify(payload, null, 2), 'utf-8');
      return { success: true };
    } catch (err) {
      return { success: false, error: err.message };
    }
  });

  // Refresh live benchmarks directly via FRED
  ipcMain.handle('macro:refresh-fred', async () => {
    try {
      console.log('[FRED] Refreshing benchmark series directly...');
      const foreign = await refreshForeignBenchmarks();

      // Merge into local current_macro_data.json
      ensureDataFile();
      const filePath = getDataFilePath();
      const raw = fs.readFileSync(filePath, 'utf-8');
      const data = JSON.parse(raw);
      data.foreignBenchmarks = foreign;
      data.refreshedAt = new Date().toISOString();

      fs.writeFileSync(filePath, JSON.stringify(data, null, 2), 'utf-8');

      // Also trigger python refresh if available and python script exists
      const pyScript = path.join(__dirname, '..', 'scripts', 'live_data.py');
      if (fs.existsSync(pyScript)) {
        try {
          execAsync(`python3 "${pyScript}"`).catch(e => console.log('Background py refresh note:', e.message));
        } catch (e) {
          // non-blocking
        }
      }

      return { success: true, foreign, refreshedAt: data.refreshedAt };
    } catch (err) {
      console.error('[FRED] Refresh error:', err);
      return { success: false, error: err.message };
    }
  });

  // Get forecast
  ipcMain.handle('macro:get-forecast', async () => {
    const fPath = getForecastFilePath();
    if (fs.existsSync(fPath)) {
      try {
        const raw = fs.readFileSync(fPath, 'utf-8');
        return JSON.parse(raw);
      } catch (e) {
        return null;
      }
    }
    return null;
  });

  // Generate forecast using python script or Gemini API
  ipcMain.handle('macro:generate-forecast', async () => {
    try {
      const scriptPath = path.join(__dirname, '..', 'scripts', 'forecast.py');
      const dataPath = getDataFilePath();
      const { stdout, stderr } = await execAsync(`python3 -c "
import json, sys
sys.path.append('${path.join(__dirname, '..', 'scripts')}')
from forecast import generate
with open('${dataPath}') as f:
    data = json.load(f)
res = generate(data)
print(json.dumps(res))
"`);

      if (stderr && !stdout) {
        throw new Error(stderr);
      }

      const lines = stdout.trim().split('\n');
      const result = JSON.parse(lines[lines.length - 1]);

      // Save to local forecast file
      fs.writeFileSync(getForecastFilePath(), JSON.stringify(result, null, 2), 'utf-8');
      return { success: true, forecast: result };
    } catch (err) {
      console.error('[Forecast] Error generating forecast:', err);
      return { success: false, error: err.message };
    }
  });

  // Local settings key-value store
  ipcMain.handle('macro:get-setting', (_event, key) => {
    const settings = readSettings();
    return settings[key];
  });

  ipcMain.handle('macro:save-setting', (_event, key, val) => {
    const settings = readSettings();
    settings[key] = val;
    writeSettings(settings);
    return true;
  });

  ipcMain.handle('macro:get-all-settings', () => {
    return readSettings();
  });
}

// App lifecycle
app.whenReady().then(() => {
  ensureDataFile();
  registerIpcHandlers();
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
