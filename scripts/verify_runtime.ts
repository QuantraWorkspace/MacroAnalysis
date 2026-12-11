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

  // Verify DATA_HOME, SEED_ENV, and _seedEnvForTest (Cases A, B, C)
  assert.ok(r.DATA_HOME, 'DATA_HOME exported');
  assert.equal(r.SEED_ENV, path.join(r.PROJECT_DIR, 'seed.env'));

  const seedRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'macro-terminal-seed-'));
  const seedFile = path.join(seedRoot, 'seed.env');
  const dataHome = path.join(seedRoot, 'userData');
  const envFile = path.join(dataHome, '.env');
  const markerFile = path.join(dataHome, '.seeded-env');
  fs.writeFileSync(
    seedFile,
    [
      'GEMINI_API_KEY=seed-g-1',
      'GEMINI_API_KEY=seed-g-2',
      'COARENA_API_KEY_1=seed-c-1',
      'FRED_API_KEY=seed-f-1',
      '',
    ].join('\n'),
    { mode: 0o444 }
  );

  // Case A: fresh dataHome gets a 0600 copy + .seeded-env marker
  r._seedEnvForTest(seedFile, dataHome);
  assert.ok(fs.existsSync(envFile), 'Case A created .env');
  assert.ok(fs.existsSync(markerFile), 'Case A created .seeded-env');
  assert.equal(fs.readFileSync(envFile, 'utf-8'), fs.readFileSync(seedFile, 'utf-8'));
  assert.match(fs.readFileSync(markerFile, 'utf-8').trim(), /^[a-f0-9]{64}$/);
  if (process.platform !== 'win32') {
    assert.equal(fs.statSync(envFile).mode & 0o777, 0o600, 'Case A .env mode is 0600');
  }

  // Case C: user deletes a key; matching marker means no-op (deleted key stays deleted)
  fs.writeFileSync(envFile, 'GEMINI_API_KEY=seed-g-1\nCOARENA_API_KEY_1=seed-c-1\n', { mode: 0o600 });
  r._seedEnvForTest(seedFile, dataHome);
  assert.equal(
    fs.readFileSync(envFile, 'utf-8'),
    'GEMINI_API_KEY=seed-g-1\nCOARENA_API_KEY_1=seed-c-1\n',
    'Case C preserves user deletions when marker matches'
  );

  // Case B: existing partial .env without trailing newline and with shadowed empty lines
  fs.unlinkSync(markerFile);
  fs.writeFileSync(
    envFile,
    '# User config\nFRED_API_KEY=user-keep\nGEMINI_API_KEY=\nCOARENA_API_KEY_1=""',
    { mode: 0o644 }
  );
  r._seedEnvForTest(seedFile, dataHome);
  const merged = fs.readFileSync(envFile, 'utf-8');
  assert.equal(
    merged,
    [
      '# User config',
      'FRED_API_KEY=user-keep',
      'GEMINI_API_KEY=seed-g-1',
      'GEMINI_API_KEY=seed-g-2',
      'COARENA_API_KEY_1=seed-c-1',
      '',
    ].join('\n'),
    'Case B merges missing/duplicate keys, strips shadowed empty lines, preserves user values/comments, normalizes newline'
  );
  if (process.platform !== 'win32') {
    assert.equal(fs.statSync(envFile).mode & 0o777, 0o600, 'Case B .env mode is 0600');
  }

  // Case B2: updated seed.env re-merges newly added keys without overwriting user values
  fs.chmodSync(seedFile, 0o644);
  fs.writeFileSync(
    seedFile,
    [
      'GEMINI_API_KEY=seed-g-new',
      'COARENA_API_KEY_1=seed-c-1',
      'FRED_API_KEY=seed-f-1',
      'NVIDIA_API_KEY_1=seed-n-1',
      '',
    ].join('\n')
  );
  r._seedEnvForTest(seedFile, dataHome);
  const merged2 = fs.readFileSync(envFile, 'utf-8');
  assert.ok(merged2.includes('FRED_API_KEY=user-keep'));
  assert.ok(!merged2.includes('seed-g-new'), 'existing non-empty GEMINI_API_KEY is not overwritten');
  assert.ok(merged2.includes('NVIDIA_API_KEY_1=seed-n-1'), 'new seed key is appended');

  console.log(`PASS: runtime log rotation, secret masking, child auto-restart (${c.restarts}x), heartbeat, and seed.env merging.`);
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
