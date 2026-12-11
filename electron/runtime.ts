// Runtime plumbing for the desktop app: where the project lives, which python to use, structured logs with
// rotation, local-only crash dumps, uncaught-error handlers, and a supervised python backend with a heartbeat.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { spawn, execFile } = require('child_process');

const CONFIG = {
  logMaxBytes: 2 * 1024 * 1024,      // app.log is rotated at this size
  logKeep: 3,                        // app.log.1 .. app.log.3
  heartbeatMs: 30000,
  heartbeatTimeoutMs: 15000,
  restartBaseMs: 2000,               // backoff for supervised children: base * 2^n, capped
  restartMaxMs: 60000,
  failuresBeforeDown: 2,
  levels: { debug: 10, info: 20, warn: 30, error: 40 }
};

// ---- project dir + python ------------------------------------------------------------
// Dev: the repo containing electron/. Packaged: Resources/macro-terminal-project.json written by the packaging step
// (projectDir, python). MACRO_TERMINAL_PROJECT_DIR / MACRO_TERMINAL_PYTHON override both.
function packagedConfig() {
  try {
    const res = (process as any).resourcesPath;
    if (!res) return {};
    const config = JSON.parse(fs.readFileSync(path.join(res, 'macro-terminal-project.json'), 'utf-8'));
    // The Windows installer records paths relative to resources/ (the user picks nothing, but the folder is per-user)
    for (const key of ['projectDir', 'python']) if (config[key]) config[key] = path.resolve(res, config[key]);
    return config;
  } catch { return {}; }
}
const PACKAGED = packagedConfig();
const PROJECT_DIR = process.env.MACRO_TERMINAL_PROJECT_DIR || PACKAGED.projectDir || path.join(__dirname, '..');
const PYTHON = process.env.MACRO_TERMINAL_PYTHON || PACKAGED.python || 'python3';
if (PACKAGED.pathPrefix) process.env.PATH = `${PACKAGED.pathPrefix}${path.delimiter}${process.env.PATH || ''}`;   // Finder launches get a bare PATH
if (process.platform === 'win32') process.env.PYTHONUTF8 = '1';   // Windows defaults to cp1252; the scripts read and write UTF-8
// Updates replace the install folder, so an installed build keeps user data in the per-user app data folder.
if (PACKAGED.userData && !process.env.MACRO_TERMINAL_DATA_DIR) process.env.MACRO_TERMINAL_DATA_DIR = require('electron').app.getPath('userData');
const DATA_HOME = process.env.MACRO_TERMINAL_DATA_DIR || PROJECT_DIR;
// Packaged builds ship .env as seed.env. On first run (or when seed.env updates), missing keys are seeded into DATA_HOME/.env
// without overwriting non-empty user values or re-adding keys the user explicitly deleted after seeding.
const SEED_ENV = path.join(PROJECT_DIR, 'seed.env');

function parseEnvLine(line: string): { key: string; hasValue: boolean } | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const body = trimmed.startsWith('export ') ? trimmed.slice(7) : trimmed;
  const eq = body.indexOf('=');
  if (eq === -1) return null;
  const key = body.slice(0, eq).trim();
  if (!key) return null;
  const raw = body.slice(eq + 1).trim();
  if (!raw || raw.startsWith('#')) return { key, hasValue: false };
  if (raw.startsWith('"') || raw.startsWith("'")) {
    const q = raw[0];
    const close = raw.indexOf(q, 1);
    const inner = close === -1 ? raw.slice(1) : raw.slice(1, close);
    return { key, hasValue: inner.length > 0 };
  }
  const commentIdx = raw.search(/\s+#/);
  const unquoted = (commentIdx === -1 ? raw : raw.slice(0, commentIdx)).trim();
  return { key, hasValue: unquoted.length > 0 };
}

function splitEnvLines(text: string): string[] {
  const lines = text.split(/\r?\n/);
  if (lines.length && lines[lines.length - 1] === '') lines.pop();
  return lines;
}

function seedEnvFile(seedPath: string, dataHome: string) {
  const seedRaw = fs.readFileSync(seedPath, 'utf-8');
  const seedHash = crypto.createHash('sha256').update(seedRaw).digest('hex');
  const envPath = path.join(dataHome, '.env');
  const markerPath = path.join(dataHome, '.seeded-env');

  if (!fs.existsSync(envPath)) {
    fs.mkdirSync(dataHome, { recursive: true });
    fs.writeFileSync(envPath, seedRaw, { mode: 0o600 });
    fs.writeFileSync(markerPath, seedHash, { mode: 0o600 });
    return;
  }

  let markerHash = '';
  try {
    markerHash = fs.readFileSync(markerPath, 'utf-8').trim();
  } catch {}
  if (markerHash === seedHash) return;

  const seedLines = splitEnvLines(seedRaw);
  const seedEntries: Array<{ key: string; line: string }> = [];
  const seedNonEmptyKeys = new Set<string>();
  for (const line of seedLines) {
    const parsed = parseEnvLine(line);
    if (parsed?.hasValue) {
      seedNonEmptyKeys.add(parsed.key);
      seedEntries.push({ key: parsed.key, line });
    }
  }

  const existingLines = splitEnvLines(fs.readFileSync(envPath, 'utf-8'));
  const nonEmptyKeys = new Set<string>();
  for (const line of existingLines) {
    const parsed = parseEnvLine(line);
    if (parsed?.hasValue) nonEmptyKeys.add(parsed.key);
  }

  const surviving = existingLines.filter((line) => {
    const parsed = parseEnvLine(line);
    if (parsed && !parsed.hasValue && seedNonEmptyKeys.has(parsed.key)) return false;
    return true;
  });

  const toAppend = seedEntries.filter((entry) => !nonEmptyKeys.has(entry.key)).map((entry) => entry.line);
  const base = surviving.length ? `${surviving.join('\n')}\n` : '';
  const merged = toAppend.length ? `${base}${toAppend.join('\n')}\n` : base;

  fs.mkdirSync(dataHome, { recursive: true });
  fs.writeFileSync(envPath, merged, { mode: 0o600 });
  try { fs.chmodSync(envPath, 0o600); } catch {}
  fs.writeFileSync(markerPath, seedHash, { mode: 0o600 });
}

if (PACKAGED.userData && fs.existsSync(SEED_ENV)) {
  try { seedEnvFile(SEED_ENV, DATA_HOME); } catch {}
}

// ---- logging -----------------------------------------------------------------------------
let LOG_DIR = path.join(DATA_HOME, '.local', 'logs');
let LOG_FILE = path.join(LOG_DIR, 'app.log');
let minLevel = (CONFIG.levels as Record<string, number>)[(process.env.MACRO_TERMINAL_LOG_LEVEL || 'info').toLowerCase()] ?? CONFIG.levels.info;

function rotate() {
  try {
    if (fs.statSync(LOG_FILE).size < CONFIG.logMaxBytes) return;
  } catch { return; }
  for (let i = CONFIG.logKeep - 1; i >= 1; i--) {
    try { fs.renameSync(`${LOG_FILE}.${i}`, `${LOG_FILE}.${i + 1}`); } catch {}
  }
  try { fs.renameSync(LOG_FILE, `${LOG_FILE}.1`); } catch {}
}

const SECRET = /(api_key=|key=|token=|password=)[^&\s"']+/gi;
function log(level: string, scope: string, message: unknown, extra?: unknown) {
  const lv = (CONFIG.levels as Record<string, number>)[level] ?? CONFIG.levels.info;
  if (lv < minLevel) return;
  const text = (message instanceof Error ? `${message.message}\n${message.stack || ''}` : String(message)).replace(SECRET, '$1***');
  const line = JSON.stringify({ at: new Date().toISOString(), level, scope, msg: text, ...(extra ? { extra } : {}) }) + '\n';
  try { fs.mkdirSync(LOG_DIR, { recursive: true }); rotate(); fs.appendFileSync(LOG_FILE, line); } catch {}
  if (process.env.MACRO_TERMINAL_LOG_ECHO === '0') return;
  if (lv >= CONFIG.levels.warn) process.stderr.write(line); else process.stdout.write(line);
}

// Route console.* through the logger so existing messages get levels and rotation.
function captureConsole() {
  const map = { log: 'info', info: 'info', warn: 'warn', error: 'error', debug: 'debug' };
  for (const [fn, level] of Object.entries(map)) {
    (console as any)[fn] = (...args: any[]) => log(level, 'main', args.map(a => (a instanceof Error ? `${a.message}\n${a.stack}` : typeof a === 'string' ? a : JSON.stringify(a))).join(' '));
  }
}

function installCrashHandling(app: any, crashReporter: any) {
  try {
    crashReporter.start({ uploadToServer: false, compress: true });     // dumps stay in app.getPath('crashDumps')
  } catch (e) { log('warn', 'crash', e); }
  process.on('uncaughtException', err => log('error', 'main.uncaught', err));
  process.on('unhandledRejection', reason => log('error', 'main.unhandledRejection', reason instanceof Error ? reason : String(reason)));
  app.on('render-process-gone', (_e: any, wc: any, details: any) => {
    log('error', 'renderer.gone', `reason=${details.reason} exitCode=${details.exitCode}`);
    if (details.reason !== 'clean-exit' && !wc.isDestroyed()) setTimeout(() => { try { wc.reload(); } catch {} }, CONFIG.restartBaseMs);
  });
  app.on('child-process-gone', (_e: any, details: any) => log('error', 'child.gone', `${details.type} reason=${details.reason} exitCode=${details.exitCode}`));
}

// ---- supervised python backend --------------------------------------------------------------
type Status = { state: 'starting' | 'ok' | 'degraded' | 'down'; python: string; lastOkAt: string | null; lastError: string | null;
  failures: number; restarts: number; children: Record<string, { running: boolean; restarts: number; pid: number | null }> };
const backend: Status = { state: 'starting', python: PYTHON, lastOkAt: null, lastError: null, failures: 0, restarts: 0, children: {} };
const listeners = new Set<(s: Status) => void>();
const notify = () => listeners.forEach(fn => { try { fn({ ...backend }); } catch {} });

function supervise(name: string, args: string[], opts: { cwd?: string; env?: Record<string, string> } = {}) {
  let child: any = null, attempt = 0, stopped = false;
  backend.children[name] = { running: false, restarts: 0, pid: null };
  const start = () => {
    if (stopped) return;
    child = spawn(PYTHON, args, { cwd: opts.cwd || PROJECT_DIR, env: { ...process.env, ...(opts.env || {}) }, stdio: ['ignore', 'ignore', 'pipe'] });
    backend.children[name] = { ...backend.children[name], running: true, pid: child.pid ?? null };
    log('info', `child.${name}`, `started pid=${child.pid}`);
    const startedAt = Date.now();
    child.stderr.on('data', (b: Buffer) => log('warn', `child.${name}`, b.toString().trim().slice(0, 2000)));
    child.on('exit', (code: any, signal: any) => {
      backend.children[name] = { ...backend.children[name], running: false, pid: null };
      notify();
      if (stopped) return;
      if (Date.now() - startedAt > CONFIG.restartMaxMs) attempt = 0;          // it ran for a while: reset backoff
      const wait = Math.min(CONFIG.restartBaseMs * 2 ** attempt++, CONFIG.restartMaxMs);
      log('error', `child.${name}`, `exited code=${code} signal=${signal}; restarting in ${wait} ms`);
      backend.children[name].restarts += 1; backend.restarts += 1;
      setTimeout(start, wait);
    });
    notify();
  };
  start();
  return { stop: () => { stopped = true; try { child?.kill(); } catch {} } };
}

function heartbeatOnce(): Promise<boolean> {
  return new Promise(resolve => {
    execFile(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'heartbeat.py')], { cwd: path.join(PROJECT_DIR, 'scripts'), timeout: CONFIG.heartbeatTimeoutMs },
      (err: any, stdout: any) => {
        let ok = false, why = null;
        try { const r = JSON.parse(String(stdout).trim().split('\n').pop() as string); ok = r.ok === true; why = r.error || null; } catch { why = err ? err.message : 'no heartbeat output'; }
        if (ok) { backend.failures = 0; backend.lastOkAt = new Date().toISOString(); backend.lastError = null; }
        else { backend.failures += 1; backend.lastError = why || (err ? err.message : 'heartbeat failed'); log('warn', 'heartbeat', backend.lastError); }
        const childDown = Object.values(backend.children).some(c => !c.running);
        backend.state = backend.failures >= CONFIG.failuresBeforeDown ? 'down' : backend.failures || childDown ? 'degraded' : 'ok';
        notify();
        resolve(ok);
      });
  });
}

function startHeartbeat() {
  void heartbeatOnce();
  return setInterval(() => void heartbeatOnce(), CONFIG.heartbeatMs);
}

function setLogDir(dir: string) { LOG_DIR = dir; LOG_FILE = path.join(dir, 'app.log'); }

module.exports = { CONFIG, PROJECT_DIR, DATA_HOME, SEED_ENV, PYTHON, log, captureConsole, installCrashHandling, supervise, startHeartbeat, heartbeatOnce,
  backendStatus: () => ({ ...backend }), onBackendStatus: (fn: any) => { listeners.add(fn); return () => listeners.delete(fn); }, setLogDir,
  _rotateForTest: rotate, _logFile: () => LOG_FILE, _seedEnvForTest: seedEnvFile };
export {};
