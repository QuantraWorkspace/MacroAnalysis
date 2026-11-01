// Central renderer configuration: request timeouts, polling intervals and chart colours.
// Change values here rather than in individual modules.

export const TIMEOUTS_MS = {
  calendar: 40000,
  eventReactions: 70000,
  fxScorecards: 240000,
  localServer: 10000,
};

export const INTERVALS_MS = {
  calendarPoll: 60000,
  clock: 1000,
  releaseReminders: 30000,
  alertCheck: 5 * 60000,
};

// SVG presentation attributes cannot reliably use CSS variables, so chart colours live here.
export const CHART_COLORS = {
  accent: '#00d2ff',
  pastPoint: '#64748b',
  label: '#94a3b8',
  outline: '#ffffff',
};

export const FEED_TIMEOUT_MS = 200000;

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
export const SCHEDULE = { morningBrief: '07:00', checkEveryMs: 60000, lastRunKey: 'kairos.schedule.brief' };
// Analytics panels.
export const ANALYTICS = { fairValueMinR2: 0.1, heatmapImpactLabels: ['', 'Low', 'Medium', 'High'] };
export const BACKEND = { pollMs: 30000, failuresBeforeDown: 2 };   // browser-mode heartbeat (desktop uses electron/runtime.ts CONFIG)
