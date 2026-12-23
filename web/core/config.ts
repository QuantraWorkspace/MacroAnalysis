// Central renderer configuration: request timeouts, polling intervals and chart colours.
// Change values here rather than in individual modules.

export const TIMEOUTS_MS = {
  calendar: 40000,
  eventReactions: 70000,
  // Cache-first API should answer in seconds; keep headroom for cold miss + retry.
  fxScorecards: 45000,
  localServer: 10000,
};

export const INTERVALS_MS = {
  // Keep short so Actuals land soon after a print; server hot-TTL does the heavy lift.
  calendarPoll: 15000,
  clock: 1000,
  releaseReminders: 30000,
  alertCheck: 5 * 60000,
};

// SVG presentation attributes cannot use CSS variables, so chart colours are read from the design tokens at render time.
const token = (name: string, fallback: string): string =>
  (typeof getComputedStyle === 'function' && typeof document !== 'undefined' && getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;
export const CHART_COLORS = {
  get accent() { return token('--accent-cyan', 'currentColor'); },
  get pastPoint() { return token('--text-muted', 'currentColor'); },
  get label() { return token('--text-secondary', 'currentColor'); },
  get outline() { return token('--bg-card', 'currentColor'); },
  get grid() { return token('--chart-grid', 'currentColor'); },
  get bullish() { return token('--bullish', 'currentColor'); },
  get bearish() { return token('--bearish', 'currentColor'); },
};

export const FEED_TIMEOUT_MS = 200000;
export const FEED_FRESH_MS = 5 * 60000;   // a plain feed read younger than this is reused instead of re-running the script

// Trade ideas: model output from bias + pair scores, never advice.
export const IDEAS = {
  minPairScore: 20,          // |pair score| needed before a pair idea is listed
  stopMoves: 1.5,            // stop distance in mean daily moves
  targetMoves: 3.0,          // target distance in mean daily moves
};

// Position sizing contract sizes (units per standard lot).
export const CONTRACTS = { XAUUSD: 100, FX: 100000 };

export const COMMAND_BAR_MAX_RESULTS = 8;

export const RELEASE_REMINDERS = { storageKey: 'quantra_release_reminders', maxItems: 200 };

// Scheduled jobs inside the app (local time, HH:MM).
export const SCHEDULE = { morningBrief: '07:00', checkEveryMs: 60000, lastRunKey: 'macroTerminal.schedule.brief' };
// Analytics panels.
export const ANALYTICS = { fairValueMinR2: 0.1, heatmapImpactLabels: ['', 'Low', 'Medium', 'High'] };
export const BACKEND = { pollMs: 30000, failuresBeforeDown: 2 };   // browser-mode heartbeat (desktop uses electron/runtime.ts CONFIG)
