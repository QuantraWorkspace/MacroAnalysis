// @ts-nocheck
import { every } from '../core/timers';
import { $ } from '../core/dom';
import { INTERVALS_MS } from '../core/config';

const nyClockFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  hour: '2-digit', minute: '2-digit', hour12: false
});

const londonClockFormatter = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/London',
  hour: '2-digit', minute: '2-digit', hour12: false
});

function updateWorldClocks() {
  const now = new Date();
  const utcHours = String(now.getUTCHours()).padStart(2, '0');
  const utcMinutes = String(now.getUTCMinutes()).padStart(2, '0');
  const elUtc = $('clock-utc');
  if (elUtc) elUtc.textContent = `${utcHours}:${utcMinutes}`;

  // New York (America/New_York)
  try {
    const nyTime = nyClockFormatter.format(now);
    const elNy = $('clock-ny');
    if (elNy) elNy.textContent = nyTime;
  } catch {}

  // London (Europe/London)
  try {
    const lonTime = londonClockFormatter.format(now);
    const elLon = $('clock-lon');
    if (elLon) elLon.textContent = lonTime;
  } catch {}
}

function initWorldClocks() {
  updateWorldClocks();
  every(updateWorldClocks, INTERVALS_MS.clock);
}

export { initWorldClocks };
