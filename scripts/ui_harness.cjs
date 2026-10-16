// Shared helpers for headless UI checks and screenshots.
//
// Run a script that uses this file with:
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron scripts/<script>.cjs
// (VS Code sets ELECTRON_RUN_AS_NODE, which makes Electron behave like plain Node; `env -u` clears it.)
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const UI_DIR = path.join(__dirname, '..', 'electron', 'ui');
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

// Keep the process alive when a check closes its window; scripts end with app.exit().
app.on('window-all-closed', () => {});

// Separate profile so checks never read or write the real app's saved settings.
app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'quantra-ui-profile-')));

// Build the page the same way scripts/build_dashboard.py does, but from the working files and
// into a temp dir, so checks never touch index.html or data/quantra.db. The data payload is
// taken from the last built index.html.
function composePreview() {
  const built = fs.readFileSync(path.join(UI_DIR, 'index.html'), 'utf8');
  const match = built.match(/<script>const DATA = ([\s\S]*?);<\/script>/);
  if (!match) throw new Error('Could not find the embedded DATA payload in electron/ui/index.html');
  const read = file => fs.readFileSync(path.join(UI_DIR, file), 'utf8');
  const errorGuard = '<script>window.__errs=[];window.addEventListener("error",e=>__errs.push(e.message));window.addEventListener("unhandledrejection",e=>__errs.push(String(e.reason)));</script>';
  const html = read('template.html')
    .replace('/*__DATA__*/', () => match[1])
    .replace('/*__STYLE__*/', () => read('style.css'))
    .replace('/*__SCRIPT__*/', () => read('app.js'))
    .replace('<head>', () => '<head>' + errorGuard);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'quantra-ui-'));
  fs.cpSync(path.join(UI_DIR, 'vendor'), path.join(dir, 'vendor'), { recursive: true });
  const file = path.join(dir, 'index.html');
  fs.writeFileSync(file, html);
  return file;
}

// Block real network so the page behaves the same online and offline: calls to the local
// backend and the icon CDN fail immediately and the app shows its normal "unavailable" states.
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
  await win.loadFile(composePreview());
  await wait(1500);
  if (desktop) await run(win, "document.body.classList.add('desktop-app')");
  await run(win, `quantraTerminal.setTheme('${theme}', false)`);
  await wait(500); // let the theme colour transitions finish before anything measures styles
  return win;
}

const run = (win, code) => win.webContents.executeJavaScript(code);

module.exports = { app, wait, openWindow, run, UI_DIR };
