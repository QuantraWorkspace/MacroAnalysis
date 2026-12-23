const CALENDAR_CURRENCIES = ['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF'];

function dayKeys(nowMs: number) {
  const now = new Date(nowMs);
  const tomorrow = new Date(nowMs + 86400000);
  return {
    todayLocal: now.toLocaleDateString('en-CA'),
    todayUTC: now.toISOString().slice(0, 10),
    todayET: new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(now),
    tmrwLocal: tomorrow.toLocaleDateString('en-CA'),
    tmrwUTC: tomorrow.toISOString().slice(0, 10),
    tmrwET: new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(tomorrow),
  };
}

function eventDay(ev: any) {
  return {
    dateET: ev.dateET || String(ev.date || '').slice(0, 10),
    local: new Date(ev.date).toLocaleDateString('en-CA'),
  };
}

function eventInPeriod(ev: any, period: string, nowMs: number, coverageStart?: string, coverageEnd?: string) {
  if (period === 'all') return true;
  const keys = dayKeys(nowMs);
  const day = eventDay(ev);
  if (period === 'today') {
    return day.dateET === keys.todayET || day.dateET === keys.todayLocal || day.dateET === keys.todayUTC || day.local === keys.todayLocal;
  }
  if (period === 'tomorrow') {
    return day.dateET === keys.tmrwET || day.dateET === keys.tmrwLocal || day.dateET === keys.tmrwUTC || day.local === keys.tmrwLocal;
  }
  if (period === 'week') {
    if (coverageStart && coverageEnd) return day.dateET >= coverageStart && day.dateET <= coverageEnd;
    return true;
  }
  return true;
}

function matchesCurrency(ev: any, currency: string) {
  return !currency || currency === 'all' || ev.currency === currency;
}

function nextHighImpact(events: any[], nowMs: number) {
  return (events || [])
    .filter(ev => ev.impact === 'High' && ev.timeKnown && Date.parse(ev.date) > nowMs)
    .sort((a, b) => Date.parse(a.date) - Date.parse(b.date))[0] || null;
}

function formatLiveCountdown(ms: number) {
  if (!Number.isFinite(ms) || ms <= 0) return 'now';
  const total = Math.floor(ms / 1000);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m ${seconds}s`;
}

function phnomPenhStamp(iso: string, timeKnown: boolean) {
  if (!timeKnown) return 'Time tentative';
  const stamp = new Intl.DateTimeFormat('en-US', {
    weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    timeZone: 'Asia/Phnom_Penh',
  }).format(new Date(iso));
  return `${stamp} Phnom Penh`;
}

function signedPct(value: number) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '';
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
}

function postReleaseGold(tapeRow: any) {
  const gold = tapeRow?.gold || {};
  if (gold['15m']?.pct != null && gold['60m']?.pct != null) {
    return `Gold 15m ${signedPct(gold['15m'].pct)} · 60m ${signedPct(gold['60m'].pct)}`;
  }
  for (const window of ['15m', '5m', '1m', '60m']) {
    if (gold[window]?.pct != null) return `Gold ${window} ${signedPct(gold[window].pct)}`;
  }
  return '';
}

export {
  CALENDAR_CURRENCIES, eventInPeriod, matchesCurrency, nextHighImpact,
  formatLiveCountdown, phnomPenhStamp, postReleaseGold,
};
