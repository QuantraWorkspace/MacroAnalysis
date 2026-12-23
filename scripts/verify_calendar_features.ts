// Calendar week view, G10 filters, countdown, and post-release tape labels. No network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const esbuild = require('esbuild');

function load(file: string) {
  const out = esbuild.buildSync({
    entryPoints: [path.resolve(__dirname, '../../web', file)],
    bundle: true, format: 'cjs', platform: 'node', write: false,
  }).outputFiles[0].text;
  const mod: any = { exports: {} };
  new Function('module', 'exports', 'require', out)(mod, mod.exports, require);
  return mod.exports;
}

const {
  CALENDAR_CURRENCIES, eventInPeriod, nextHighImpact, formatLiveCountdown,
  phnomPenhStamp, postReleaseGold, matchesCurrency,
} = load('features/calendar/filters.ts');
const { currencyMark, currencyRegion } = load('features/calendar/flags.ts');

const now = Date.parse('2026-12-16T15:00:00Z');
const event = (over: Record<string, unknown>) => ({
  id: 'a'.repeat(24), title: 'CPI m/m', currency: 'USD', impact: 'High',
  timeKnown: true, date: '2026-12-16T13:30:00Z', dateET: '2026-12-16',
  actual: '', consensus: '0.2%', ...over,
});

assert.deepEqual(CALENDAR_CURRENCIES, ['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF']);
assert.equal(eventInPeriod(event({}), 'today', now, '2026-12-13', '2026-12-19'), true);
assert.equal(eventInPeriod(event({ date: '2026-12-17T13:30:00Z', dateET: '2026-12-17' }), 'today', now, '2026-12-13', '2026-12-19'), false);
assert.equal(eventInPeriod(event({ date: '2026-12-17T13:30:00Z', dateET: '2026-12-17' }), 'tomorrow', now, '2026-12-13', '2026-12-19'), true);
assert.equal(eventInPeriod(event({ date: '2026-12-18T13:30:00Z', dateET: '2026-12-18' }), 'week', now, '2026-12-13', '2026-12-19'), true);
assert.equal(eventInPeriod(event({ date: '2026-12-20T13:30:00Z', dateET: '2026-12-20' }), 'week', now, '2026-12-13', '2026-12-19'), false);
assert.equal(eventInPeriod(event({ dateET: '2026-12-01' }), 'all', now, '2026-12-13', '2026-12-19'), true);

assert.equal(matchesCurrency(event({ currency: 'EUR' }), 'all'), true);
assert.equal(matchesCurrency(event({ currency: 'EUR' }), 'USD'), false);
assert.equal(matchesCurrency(event({ currency: 'CAD' }), 'CAD'), true);

const upcoming = nextHighImpact([
  event({ id: '1'.repeat(24), title: 'Low print', impact: 'Low', date: '2026-12-16T16:00:00Z' }),
  event({ id: '2'.repeat(24), title: 'CAD CPI m/m', currency: 'CAD', date: '2026-12-16T18:30:00Z' }),
  event({ id: '3'.repeat(24), title: 'Released payrolls', date: '2026-12-16T13:30:00Z', actual: '120K' }),
], now);
assert.equal(upcoming.title, 'CAD CPI m/m');
assert.equal(nextHighImpact([event({ date: '2026-12-16T13:30:00Z' })], now), null);

assert.equal(formatLiveCountdown(90_000), '1m 30s');
assert.equal(formatLiveCountdown(3_600_000 + 14 * 60_000), '1h 14m');
assert.match(phnomPenhStamp('2026-12-16T13:30:00Z', true), /Phnom Penh/);

assert.equal(postReleaseGold(null), '');
assert.equal(postReleaseGold({ gold: { '15m': { pct: -0.35 }, '60m': { pct: -0.52 } } }), 'Gold 15m -0.35% · 60m -0.52%');
assert.equal(postReleaseGold({ gold: { '5m': { pct: 0.12 } } }), 'Gold 5m +0.12%');

const template = fs.readFileSync(path.resolve(__dirname, '../../web/template.html'), 'utf8');
assert.match(template, /data-period="week"/);
assert.match(template, /This week/);
assert.match(template, /id="cal-currency-select"/);
assert.match(template, /id="cal-next-high"/);
assert.match(template, /G10 releases/);
assert.doesNotMatch(template, /USD releases, consensus, and published actuals/);

assert.equal(currencyRegion('USD'), 'United States');
assert.equal(currencyRegion('EUR'), 'Euro area');
assert.equal(currencyRegion('GBP'), 'United Kingdom');
assert.equal(currencyRegion('JPY'), 'Japan');
assert.equal(currencyRegion('AUD'), 'Australia');
assert.equal(currencyRegion('CAD'), 'Canada');
assert.equal(currencyRegion('CHF'), 'Switzerland');
assert.equal(currencyRegion('CNY'), '');

const usdMark = currencyMark('USD');
assert.match(usdMark, /class="cal-flag"/);
assert.match(usdMark, /data-currency="USD"/);
assert.match(usdMark, />USD</);
assert.match(usdMark, /United States/);
assert.doesNotMatch(usdMark, /[\u{1F1E6}-\u{1F1FF}]/u);

const eurMark = currencyMark('EUR');
assert.match(eurMark, /data-currency="EUR"/);
assert.match(eurMark, />EUR</);
assert.match(eurMark, /Euro area/);

assert.equal(currencyMark('CNY'), '<span class="cal-currency-tag">CNY</span>');
assert.match(template, /id="cal-currency-flag"/);
assert.match(template, /id="cal-currency-menu"/);

const researchSrc = fs.readFileSync(path.resolve(__dirname, '../../web/features/calendar/research.ts'), 'utf8');
assert.match(researchSrc, /confidenceCapReason/);
assert.match(researchSrc, /Quant baseline/);

console.log('PASS: calendar week, G10 currency filter, next high-impact countdown, post-release gold labels, country marks, and forecast evidence labels.');
