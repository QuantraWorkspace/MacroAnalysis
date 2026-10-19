// Shared helpers for headless UI checks and screenshots.
//
// Run a script that uses this file with:
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/<script>.js
// (VS Code sets ELECTRON_RUN_AS_NODE, which makes Electron behave like plain Node; `env -u` clears it.)
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const UI_DIR = path.join(__dirname, '..', '..', 'electron', 'ui');
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

// Keep the process alive when a check closes its window; scripts end with app.exit().
app.on('window-all-closed', () => {});

// Fail instead of hanging if a page never loads or a script never finishes.
setTimeout(() => { console.error('ui harness: timed out after 10 minutes'); app.exit(2); }, 10 * 60 * 1000).unref();

// Separate profile so checks never read or write the real app's saved settings.
const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'quantra-ui-profile-'));
app.setPath('userData', profileDir);
const tempDirs = [profileDir];
process.on('exit', () => { for (const dir of tempDirs) fs.rmSync(dir, { recursive: true, force: true }); });

// Build the page the same way scripts/build_dashboard.py does, but from the working files and
// into a temp dir, so checks never touch index.html or data/quantra.db. The data payload is
// taken from the last built index.html.
function composePreview() {
  const built = fs.readFileSync(path.join(UI_DIR, 'index.html'), 'utf8');
  const match = built.match(/<script>const DATA = ([\s\S]*?);<\/script>/);
  if (!match) throw new Error('Could not find the embedded DATA payload in electron/ui/index.html');
  // Source freshness depends on the clock, so pin it: the first two series look stale ("Refresh due") and the rest were
  // just retrieved, whatever the age of the committed snapshot. Observation age is not pinned: the checks assume the
  // data's latest observations are under 100 days old (rebuild index.html after refreshing data).
  const data = JSON.parse(match[1]);
  const now = Date.now();
  data.series.forEach((series, index) => { series.retrievedAt = new Date(index < 2 ? now - 30 * 86400000 : now).toISOString(); });
  const dataJson = JSON.stringify(data).replace(/</g, '\\u003c'); // same escaping as scripts/build_dashboard.py
  const read = file => fs.readFileSync(path.join(UI_DIR, file), 'utf8');
  const errorGuard = '<script>window.__errs=[];window.addEventListener("error",e=>__errs.push(e.message));window.addEventListener("unhandledrejection",e=>__errs.push(String(e.reason)));</script>';
  const html = read('template.html')
    .replace('/*__DATA__*/', () => dataJson)
    .replace('/*__STYLE__*/', () => read('style.css'))
    .replace('/*__SCRIPT__*/', () => read('dist/renderer.js'))
    .replace('<head>', () => '<head>' + errorGuard);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'quantra-ui-'));
  tempDirs.push(dir);
  fs.cpSync(path.join(UI_DIR, 'vendor'), path.join(dir, 'vendor'), { recursive: true });
  const file = path.join(dir, 'index.html');
  fs.writeFileSync(file, html);
  return file;
}

// Block http(s) so the page behaves the same online and offline. The icon CDN
// (https://unpkg.com/lucide) never loads, so icon glyphs are missing in screenshots. Relative
// `/api/...` calls resolve to file:// URLs and fail on their own, so the app shows its normal
// "unavailable" states.
let networkBlocked = false;
function blockNetwork(session) {
  if (networkBlocked) return;
  networkBlocked = true;
  session.webRequest.onBeforeRequest({ urls: ['http://*/*', 'https://*/*'] }, (_details, callback) => callback({ cancel: true }));
}

async function openWindow({ width = 1440, height = 900, theme = 'dark', desktop = false } = {}) {
  const win = new BrowserWindow({
    width, height, show: false, useContentSize: true, enableLargerThanScreen: true,
    webPreferences: { backgroundThrottling: false },
  });
  blockNetwork(win.webContents.session);
  await win.webContents.session.clearStorageData({ storages: ['localstorage'] });
  await win.loadFile(composePreview());
  await wait(1500);
  if (desktop) await run(win, "document.body.classList.add('desktop-app')");
  await run(win, `window.quantraTerminal ? quantraTerminal.setTheme('${theme}', false) : null`);
  await wait(500); // let the theme colour transitions finish before anything measures styles
  return win;
}

// Like executeJavaScript, but a failure names the snippet and the page's own errors instead of Electron's generic message.
const run = async (win, code) => {
  try {
    return await win.webContents.executeJavaScript(code);
  } catch (error) {
    const pageErrors = await win.webContents.executeJavaScript('window.__errs').catch(() => null);
    throw new Error(`${error.message}\n  while running: ${String(code).trim().slice(0, 160)}\n  page errors: ${JSON.stringify(pageErrors)}`);
  }
};

module.exports = { app, wait, openWindow, run, UI_DIR };
