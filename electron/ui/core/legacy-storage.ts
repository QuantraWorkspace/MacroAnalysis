// One-time carry-over of saved UI state (alerts, tabs, sidebar, schedule, last-good data) from the app's former
// "kairos." storage keys to "macroTerminal.". Imported first by app.ts so every module reads the new keys.
// A key that already exists under the new name is never overwritten; old keys are removed once copied.
const LEGACY = 'kairos.';
const CURRENT = 'macroTerminal.';

try {
  const legacyKeys: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key?.startsWith(LEGACY)) legacyKeys.push(key);
  }
  for (const key of legacyKeys) {
    const next = CURRENT + key.slice(LEGACY.length);
    const value = localStorage.getItem(key);
    if (value !== null && localStorage.getItem(next) === null) localStorage.setItem(next, value);
    localStorage.removeItem(key);
  }
} catch {
  // Storage unavailable (private mode, quota): nothing to carry over.
}

export {};
