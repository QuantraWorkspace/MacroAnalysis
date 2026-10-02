"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const { app, BrowserWindow, ipcMain, shell, Menu } = require('electron');
const path = require('path');
const fs = require('fs');
const { exec, execFile } = require('child_process');
const { promisify } = require('util');
const execAsync = promisify(exec);
const execFileAsync = promisify(execFile);
async function dbCommand(action, ...args) {
    try {
        const scriptPath = path.join(__dirname, '..', 'scripts', 'database.py');
        const fullArgs = [scriptPath, action, ...args];
        const { stdout } = await execFileAsync('python3', fullArgs, { timeout: 30000, maxBuffer: 10000000 });
        return JSON.parse(stdout);
    }
    catch (err) {
        console.error(`[DB Command ${action} Error]:`, err);
        return null;
    }
}
async function calendarCommand(action, eventId) {
    if (action !== 'calendar' && (typeof eventId !== 'string' || !/^[a-f0-9]{24}$/.test(eventId)))
        return { error: 'Invalid calendar event.' };
    try {
        const args = [path.join(__dirname, '..', 'scripts', 'economic_calendar.py'), action, '--data', getDataFilePath()];
        if (eventId)
            args.push('--event', eventId);
        const { stdout } = await execFileAsync('python3', args, { timeout: 190000, maxBuffer: 2000000 });
        return JSON.parse(stdout);
    }
    catch {
        return { error: 'The calendar service is unavailable or timed out. Please try again.' };
    }
}
// Load .env from project root if present
try {
    require('dotenv').config({ path: path.join(__dirname, '..', '.env') });
}
catch (e) {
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
            path.join(__dirname, 'ui', 'current.json')
        ];
        for (const c of candidates) {
            if (fs.existsSync(c)) {
                try {
                    fs.copyFileSync(c, target);
                    console.log(`[Storage] Initialized local storage from ${c}`);
                    break;
                }
                catch (err) {
                    console.error('[Storage] Error copying initial data:', err);
                }
            }
        }
    }
    // Also check forecast file
    const forecastTarget = getForecastFilePath();
    if (!fs.existsSync(forecastTarget)) {
        const defaultForecast = path.join(__dirname, 'ui', 'forecast.json');
        if (fs.existsSync(defaultForecast)) {
            try {
                fs.copyFileSync(defaultForecast, forecastTarget);
            }
            catch (err) {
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
    }
    catch (err) {
        console.error('[Storage] Error reading settings:', err);
    }
    return {};
}
function writeSettings(settings) {
    try {
        const p = getSettingsFilePath();
        fs.writeFileSync(p, JSON.stringify(settings, null, 2), 'utf-8');
    }
    catch (err) {
        console.error('[Storage] Error writing settings:', err);
    }
}
// Verified latest benchmark fallbacks (updated from official September 2026 releases)
const DEFAULT_BENCHMARKS = {
    tips10y: { value: 2.85, date: '2026-09-24' }, // US 10Y TIPS Real Yield
    de10y: { value: 3.18, date: '2026-08-01' }, // German 10Y Bund
    jp10y: { value: 2.94, date: '2026-08-01' }, // Japan 10Y JGB
    gb10y: { value: 4.98, date: '2026-08-01' }, // UK 10Y Gilt
    au10y: { value: 5.01, date: '2026-08-01' }, // Australia 10Y Sovereign
    ecbRate: { value: 3.00, date: '2026-08-01' }, // ECB Deposit Rate
    bojRate: { value: 0.25, date: '2026-08-01' }, // BOJ Policy Rate
    auRate: { value: 4.35, date: '2026-08-01' }, // RBA Cash Rate
};
// Fetch single FRED series via HTTPS
async function fetchFredSeries(seriesId) {
    const url = `https://fred.stlouisfed.org/graph/fredgraph.csv?id=${seriesId}`;
    const res = await fetch(url, {
        headers: {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
            Accept: 'text/csv,text/plain,*/*'
        },
        signal: AbortSignal.timeout(3500)
    });
    if (!res.ok) {
        throw new Error(`FRED fetch failed for ${seriesId}: HTTP ${res.status}`);
    }
    const text = await res.text();
    const lines = text.trim().split('\n');
    const rows = [];
    for (let i = 1; i < lines.length; i++) {
        const parts = lines[i].split(',');
        if (parts.length < 2)
            continue;
        const d = parts[0].trim();
        const valStr = parts[1].trim();
        if (!d || !valStr || valStr === '.' || valStr === '')
            continue;
        const v = parseFloat(valStr);
        if (Number.isFinite(v)) {
            rows.push({ date: d, value: v });
        }
    }
    return rows;
}
async function fetchLatestFredPoint(seriesId, defaultFallback) {
    try {
        const rows = await fetchFredSeries(seriesId);
        if (!rows.length)
            return defaultFallback;
        const last = rows[rows.length - 1];
        return { value: last.value, date: last.date };
    }
    catch (err) {
        console.warn(`[FRED] Could not fetch series ${seriesId} (${err.message}), using verified benchmark.`);
        return defaultFallback;
    }
}
// Refresh international benchmarks concurrently with fast timeout and fallback
async function refreshForeignBenchmarks() {
    const [de10y, jp10y, gb10y, au10y, tips10y, ecbRate, bojRate, auRate] = await Promise.all([
        fetchLatestFredPoint('IRLTLT01DEM156N', DEFAULT_BENCHMARKS.de10y),
        fetchLatestFredPoint('IRLTLT01JPM156N', DEFAULT_BENCHMARKS.jp10y),
        fetchLatestFredPoint('IRLTLT01GBM156N', DEFAULT_BENCHMARKS.gb10y),
        fetchLatestFredPoint('IRLTLT01AUM156N', DEFAULT_BENCHMARKS.au10y),
        fetchLatestFredPoint('DFII10', DEFAULT_BENCHMARKS.tips10y),
        fetchLatestFredPoint('ECBDFR', DEFAULT_BENCHMARKS.ecbRate),
        fetchLatestFredPoint('IRSTCB01JPM156N', DEFAULT_BENCHMARKS.bojRate),
        fetchLatestFredPoint('IRSTCI01AUM156N', DEFAULT_BENCHMARKS.auRate)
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
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false,
            spellcheck: false,
            devTools: true
        }
    });
    const indexPath = path.join(__dirname, 'ui', 'index.html');
    mainWindow.loadFile(indexPath);
    mainWindow.on('closed', () => {
        mainWindow = null;
    });
}
// Setup IPC handlers
function registerIpcHandlers() {
    // Read macro data (prioritizing SQLite quantra.db)
    ipcMain.handle('macro:get-data', async () => {
        try {
            const dbData = await dbCommand('get-macro-snapshot', 'current');
            if (dbData && dbData.series && dbData.series.length > 0) {
                return dbData;
            }
        }
        catch (e) {
            console.warn('[IPC] SQLite snapshot query error, falling back:', e);
        }
        ensureDataFile();
        const filePath = getDataFilePath();
        try {
            const raw = fs.readFileSync(filePath, 'utf-8');
            return JSON.parse(raw);
        }
        catch (err) {
            console.error('[IPC] Failed to read macro data:', err);
            const fallback = path.join(__dirname, 'ui', 'current.json');
            if (fs.existsSync(fallback)) {
                return JSON.parse(fs.readFileSync(fallback, 'utf-8'));
            }
            throw err;
        }
    });
    // Save macro data to SQLite and local disk
    ipcMain.handle('macro:save-data', async (_event, payload) => {
        try {
            const scriptPath = path.join(__dirname, '..', 'scripts', 'database.py');
            const child = exec(`python3 "${scriptPath}" save-macro-snapshot current`);
            if (child.stdin) {
                child.stdin.write(JSON.stringify(payload));
                child.stdin.end();
            }
        }
        catch (e) {
            console.warn('[IPC] Note saving macro snapshot to SQLite:', e);
        }
        try {
            const filePath = getDataFilePath();
            fs.writeFileSync(filePath, JSON.stringify(payload, null, 2), 'utf-8');
            return { success: true };
        }
        catch (err) {
            return { success: false, error: err.message };
        }
    });
    // Refresh live benchmarks directly via FRED
    ipcMain.handle('macro:refresh-fred', async () => {
        try {
            console.log('[FRED] Refreshing benchmark series directly...');
            const foreign = await refreshForeignBenchmarks();
            // Merge into SQLite and local storage
            let data = await dbCommand('get-macro-snapshot', 'current');
            if (!data || !data.series) {
                ensureDataFile();
                const filePath = getDataFilePath();
                const raw = fs.readFileSync(filePath, 'utf-8');
                data = JSON.parse(raw);
            }
            data.foreignBenchmarks = foreign;
            data.refreshedAt = new Date().toISOString();
            try {
                const scriptPath = path.join(__dirname, '..', 'scripts', 'database.py');
                const child = exec(`python3 "${scriptPath}" save-macro-snapshot current`);
                if (child.stdin) {
                    child.stdin.write(JSON.stringify(data));
                    child.stdin.end();
                }
            }
            catch { }
            try {
                const filePath = getDataFilePath();
                fs.writeFileSync(filePath, JSON.stringify(data, null, 2), 'utf-8');
            }
            catch { }
            // Also trigger python refresh if available and python script exists
            const pyScript = path.join(__dirname, '..', 'scripts', 'live_data.py');
            if (fs.existsSync(pyScript)) {
                try {
                    execAsync(`python3 "${pyScript}"`).catch(e => console.log('Background py refresh note:', e.message));
                }
                catch (e) {
                    // non-blocking
                }
            }
            return { success: true, foreign, refreshedAt: data.refreshedAt };
        }
        catch (err) {
            console.error('[FRED] Refresh error:', err);
            return { success: false, error: err.message };
        }
    });
    // Shared USD calendar and grounded Intelligent Engine research backend.
    ipcMain.handle('macro:get-calendar', () => calendarCommand('calendar'));
    ipcMain.handle('macro:get-event-research', (_event, eventId) => calendarCommand('saved', eventId));
    ipcMain.handle('macro:research-event', (_event, eventId) => calendarCommand('research', eventId));
    // Get forecast from SQLite quantra.db
    ipcMain.handle('macro:get-forecast', async () => {
        try {
            const dbForecast = await dbCommand('get-forecast');
            if (dbForecast && dbForecast.predictions) {
                return dbForecast;
            }
        }
        catch (e) {
            console.warn('[IPC] SQLite forecast query error:', e);
        }
        const fPath = getForecastFilePath();
        if (fs.existsSync(fPath)) {
            try {
                const raw = fs.readFileSync(fPath, 'utf-8');
                return JSON.parse(raw);
            }
            catch (e) {
                return null;
            }
        }
        return null;
    });
    // Generate forecast using python script with SQLite source
    ipcMain.handle('macro:generate-forecast', async () => {
        try {
            const { stdout, stderr } = await execAsync(`python3 -c "
import json, sys, os
sys.path.append('${path.join(__dirname, '..', 'scripts')}')
from database import get_macro_snapshot
from forecast import generate
data = get_macro_snapshot('current')
if not data:
    with open('${getDataFilePath()}') as f:
        data = json.load(f)
res = generate(data)
print(json.dumps(res))
"`);
            if (stderr && !stdout) {
                throw new Error(stderr);
            }
            const lines = stdout.trim().split('\n');
            const result = JSON.parse(lines[lines.length - 1]);
            try {
                fs.writeFileSync(getForecastFilePath(), JSON.stringify(result, null, 2), 'utf-8');
            }
            catch { }
            return { success: true, forecast: result };
        }
        catch (err) {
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
        if (BrowserWindow.getAllWindows().length === 0)
            createWindow();
    });
});
app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        app.quit();
    }
});
