// One-time carry-over from the app's former name ("Kairos Macro Terminal"). Must be the first module main.ts loads:
// runtime.ts reads app.getPath('userData') as soon as it is required, and the data has to be in place by then.
//  1. KAIROS_* environment variables still work: each is copied to its MACRO_TERMINAL_* name when that is unset,
//     so the Python backend (which inherits this environment) sees them too.
//  2. On the first start under the new name, the old per-user data folder (settings, .env, journal, logs and the
//     browser storage behind the UI) is copied to the new one. The old folder is left untouched.
const fs = require('fs');
const path = require('path');
const { app } = require('electron');

const LEGACY_ENV = 'KAIROS_';
const LEGACY_APP_NAME = 'Kairos Macro Terminal';
const APP_NAME = 'Macro Terminal';

for (const [key, value] of Object.entries(process.env)) {
  if (!key.startsWith(LEGACY_ENV)) continue;
  const current = `MACRO_TERMINAL_${key.slice(LEGACY_ENV.length)}`;
  if (process.env[current] === undefined) process.env[current] = value;
}

app.setName(APP_NAME);

function copyLegacyUserData(): void {
  const target = app.getPath('userData');
  const legacy = path.join(app.getPath('appData'), LEGACY_APP_NAME);
  const marker = path.join(target, '.migrated-from-kairos');
  if (!fs.existsSync(legacy) || fs.existsSync(marker)) return;
  // force: false never overwrites a file the new folder already has. Chromium's Singleton* lock files belong to
  // whichever process held the old folder, so they are never carried over.
  fs.cpSync(legacy, target, { recursive: true, force: false, errorOnExist: false, filter: (src: string) => !path.basename(src).startsWith('Singleton') });
  fs.writeFileSync(marker, `Copied from ${legacy} on ${new Date().toISOString()}\n`);
  console.log(`[migration] copied data from "${legacy}" to "${target}"`);
}

try {
  copyLegacyUserData();
} catch (e: any) {
  console.error(`[migration] could not copy the old data folder: ${e?.message || e}`);
}

export {};
