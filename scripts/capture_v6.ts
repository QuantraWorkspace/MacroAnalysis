// Screenshots of the FX strength and central bank tabs, seeded with this machine's
// last real FX refresh (.local/cache/fx-scorecards.json); the harness blocks the network.
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/capture_v6.js <output-dir>
const fs = require('node:fs');
const path = require('node:path');
const { app, wait, openWindow, run } = require('./ui_harness.js');

const outDir = process.argv[process.argv.length - 1];
const root = path.resolve(__dirname, '../..');

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const cached = JSON.parse(fs.readFileSync(path.join(root, '.local/cache/fx-scorecards.json'), 'utf8'));
  const win = await openWindow({ width: 1440, height: 1100, theme: 'dark', desktop: true });
  const seed = { savedAt: cached.savedAt, data: cached.payload };
  await run(win, `(() => { localStorage.setItem('kairos.lastGood.fx-scorecards', ${JSON.stringify(JSON.stringify(seed))}); location.reload(); })()`);
  await wait(3000);
  await run(win, "document.body.classList.add('desktop-app'); quantraTerminal.setTheme('dark', false); quantraTerminal.switchView('fx'); quantraTerminal.selectTab('fx', 'strength')");
  await wait(2500);
  fs.writeFileSync(path.join(outDir, 'fx-strength.png'), (await win.webContents.capturePage()).toPNG());
  await run(win, "quantraTerminal.selectTab('fx', 'pairs')");
  await wait(600);
  fs.writeFileSync(path.join(outDir, 'fx-pairs.png'), (await win.webContents.capturePage()).toPNG());
  await run(win, "quantraTerminal.selectTab('fx', 'cb')");
  await wait(600);
  fs.writeFileSync(path.join(outDir, 'fx-cb.png'), (await win.webContents.capturePage()).toPNG());
  win.destroy();
  console.log(`wrote screenshots to ${outDir}`);
  app.exit(0);
}).catch(error => { console.error(error); app.exit(1); });
