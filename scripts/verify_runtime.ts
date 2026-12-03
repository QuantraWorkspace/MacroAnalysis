// Desktop runtime: supervised children restart with backoff, app.log rotates at the size cap, secrets are masked.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
process.env.MACRO_TERMINAL_PROJECT_DIR = path.resolve(__dirname, '../..');
process.env.MACRO_TERMINAL_LOG_ECHO = '0';
const r = require('../../electron/runtime.js');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'macro-terminal-rt-'));
r.setLogDir(tmp);
r.CONFIG.restartBaseMs = 30; r.CONFIG.logMaxBytes = 400;
const wait = ms => new Promise(res => setTimeout(res, ms));
(async () => {
  r.log('info', 'test', 'url https://x/y?api_key=SECRET123&a=1');
  assert.ok(!fs.readFileSync(r._logFile(), 'utf-8').includes('SECRET123'));
  for (let i = 0; i < 20; i++) r.log('info', 'test', 'x'.repeat(50));
  assert.ok(fs.existsSync(`${r._logFile()}.1`), 'rotated');
  assert.ok(fs.statSync(r._logFile()).size < 400 + 200);
  const sup = r.supervise('dies', ['-c', 'import sys; sys.exit(3)']);
  await wait(1500);
  sup.stop();
  const c = r.backendStatus().children.dies;
  assert.ok(c.restarts >= 2, `restarted ${c.restarts}x`);
  const ok = await r.heartbeatOnce();
  assert.equal(ok, true);
  console.log(`PASS: runtime log rotation, secret masking, child auto-restart (${c.restarts}x) and heartbeat.`);
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
