// Viewport (not full-page) screenshots of each Overview tab, for layout review.
//
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/capture_tabs.js <output-dir> [theme] [width] [height]
const fs = require('node:fs');
const path = require('node:path');

if (process.argv.length < 3) {
  console.error('usage: Electron .local/scripts/capture_tabs.js <output-dir> [theme] [width] [height]');
  process.exit(2);
}

const { app, wait, openWindow, run } = require('./ui_harness.js');
const args = process.argv.slice(process.argv.findIndex(a => a.endsWith('capture_tabs.js')) + 1);
const [outDir, theme = 'dark', width = '1440', height = '900'] = args;
const TABS = ['summary', 'market', 'regime', 'scorecard', 'playbook', 'watchlist', 'sources'];

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const win = await openWindow({ width: Number(width), height: Number(height), theme, desktop: true });
  await run(win, "quantraTerminal.switchView('cockpit')");
  for (const tab of TABS) {
    await run(win, `document.getElementById('tab-cockpit-${tab}').click(); window.scrollTo(0, 0);`);
    await wait(700);
    const image = await win.webContents.capturePage();
    fs.writeFileSync(path.join(outDir, `overview-${tab}.png`), image.toPNG());
  }
  win.destroy();
  console.log(`wrote ${TABS.length} screenshots to ${outDir}`);
  app.exit(0);
}).catch(error => { console.error(error); app.exit(1); });
