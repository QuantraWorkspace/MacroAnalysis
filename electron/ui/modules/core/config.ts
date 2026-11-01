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
