// Screenshots of the offline fallback, alert center and event-day view, seeded with this
// machine's last-good calendar and event-reaction caches (the harness blocks the network).
//   env -u ELECTRON_RUN_AS_NODE node_modules/electron/dist/Electron.app/Contents/MacOS/Electron .local/scripts/capture_v5.js <output-dir>
const fs = require('node:fs');
const path = require('node:path');
const { app, wait, openWindow, run } = require('./ui_harness.js');

const outDir = process.argv[process.argv.length - 1];
const root = path.resolve(__dirname, '../..');
const readJson = file => { try { return JSON.parse(fs.readFileSync(path.join(root, file), 'utf8')); } catch { return null; } };

app.whenReady().then(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const calendar = readJson('.local/calendar/calendar.json');
  const reactions = readJson('.local/cache/event-reactions.json');
  const win = await openWindow({ width: 1440, height: 900, theme: 'dark', desktop: true });
  const seed = { calendar: calendar && { savedAt: calendar.fetchedAt, data: calendar }, 'event-reactions': reactions && { savedAt: reactions.savedAt, data: reactions.payload } };
  await run(win, `(() => { const s = ${JSON.stringify(seed)}; for (const [k, v] of Object.entries(s)) if (v) localStorage.setItem('kairos.lastGood.' + k, JSON.stringify(v)); location.reload(); })()`);
  await wait(3000);
  await run(win, "document.body.classList.add('desktop-app'); quantraTerminal.setTheme('dark', false); quantraTerminal.switchView('calendar')");
  await wait(2500);
  fs.writeFileSync(path.join(outDir, 'calendar-offline.png'), (await win.webContents.capturePage()).toPNG());
  await run(win, "quantraTerminal.runAlertCheck(); document.getElementById('alerts-btn').click()");
  await wait(600);
  fs.writeFileSync(path.join(outDir, 'alerts.png'), (await win.webContents.capturePage()).toPNG());
  await run(win, "document.getElementById('alerts-close').click()");
  const fallback = (calendar?.events || []).find(e => e.currency === 'USD' && e.impact === 'High' && e.actual && /federal funds rate|non-?farm|cpi|gdp/i.test(e.title));
  const id = await run(win, `(() => { const b = document.querySelector('[data-event-day]'); return b ? b.dataset.eventDay : null; })()`) || fallback?.id;
  if (id) {
    await run(win, `quantraTerminal.openEventDay(${JSON.stringify(id)})`);
    await wait(1500);
    fs.writeFileSync(path.join(outDir, 'event-day.png'), (await win.webContents.capturePage()).toPNG());
  }
  win.destroy();
  console.log(`wrote screenshots to ${outDir} (event ${id || 'none'})`);
  app.exit(0);
}).catch(error => { console.error(error); app.exit(1); });
