// Screenshot every view in both themes at three window sizes, for before/after comparison.
//
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/capture_ui.js <output-dir> <label>
//
// Files are written as <output-dir>/<label>-<width>-<theme>-<view>.png and cover the full page height.
// Icons are not drawn (the icon CDN is blocked), and pages taller than 4000px are cut at 4000px.
const fs = require('node:fs');
const path = require('node:path');

// Checked before the harness is loaded: the harness creates a temp profile dir on load, and in
// Electron's main process process.exit() skips the cleanup that removes it.
if (process.argv.length < 4) {
  console.error('usage: Electron .local/scripts/capture_ui.js <output-dir> <label>');
  process.exit(2);
}

const { app, wait, openWindow, run } = require('./ui_harness.js');

const [outDir, label] = process.argv.slice(-2);
const VIEWS = ['calendar', 'cockpit', 'exogenous', 'observatory', 'technical', 'accuracy', 'workspace'];
const SIZES: number[][] = process.env.CAPTURE_SIZES ? JSON.parse(process.env.CAPTURE_SIZES) : [[1440, 900], [1100, 800], [820, 800]];

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  for (const [width, height] of SIZES) {
    for (const theme of ['dark', 'light']) {
      const win = await openWindow({ width, height, theme, desktop: true });
      for (const view of VIEWS) {
        await run(win, `quantraTerminal.switchView('${view}')`);
        await wait(700);
        const pageHeight = await run(win, 'document.documentElement.scrollHeight');
        win.setContentSize(width, Math.min(Math.max(pageHeight, height), 4000));
        await wait(250);
        const image = await win.webContents.capturePage();
        fs.writeFileSync(path.join(outDir, `${label}-${width}-${theme}-${view}.png`), image.toPNG());
        win.setContentSize(width, height);
      }
      win.destroy();
    }
  }
  console.log(`wrote ${SIZES.length * 2 * VIEWS.length} screenshots to ${outDir}`);
  app.exit(0);
}).catch(error => { console.error(error); app.exit(1); });
