/**
 * Edge proxy for Macro Terminal.
 * - /__upstream/ff-calendar?week=dec13.2026 → ForexFactory calendar HTML (Cloud Run
 *   cannot scrape this reliably from GCP IPs; CF edge can).
 * - everything else → Cloud Run origin.
 */
const WEEK_RE = /^[a-z]{3}\d{1,2}\.\d{4}$/;

async function fetchForexFactoryCalendar(week) {
  const url = `https://www.forexfactory.com/calendar?week=${week}`;
  const resp = await fetch(url, {
    headers: {
      // Same UA the app has always used for FF; browser UAs are often challenged.
      'User-Agent': 'MacroAnalysis/1.0',
      Accept: 'text/html,application/xhtml+xml',
      'Accept-Language': 'en-US,en;q=0.9',
    },
    cf: { cacheTtl: 90, cacheEverything: true },
  });
  const body = await resp.arrayBuffer();
  const headers = new Headers({
    'Content-Type': resp.headers.get('Content-Type') || 'text/html; charset=utf-8',
    'Cache-Control': 'public, max-age=60',
    'X-Macro-Upstream': 'forexfactory-calendar',
  });
  return new Response(body, { status: resp.status, statusText: resp.statusText, headers });
}

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    if (incoming.pathname === '/__upstream/ff-calendar') {
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        return new Response('Method not allowed', { status: 405 });
      }
      const week = (incoming.searchParams.get('week') || '').toLowerCase();
      if (!WEEK_RE.test(week)) {
        return new Response('Invalid week', { status: 400 });
      }
      try {
        return await fetchForexFactoryCalendar(week);
      } catch (err) {
        return new Response('Upstream calendar unavailable', { status: 502 });
      }
    }

    const origin = new URL(env.ORIGIN);
    const target = new URL(incoming.pathname + incoming.search, origin);
    const headers = new Headers(request.headers);
    headers.set('Host', origin.host);
    headers.set('X-Forwarded-Host', incoming.host);
    headers.set('X-Forwarded-Proto', incoming.protocol.replace(':', ''));
    const init = {
      method: request.method,
      headers,
      redirect: 'manual',
    };
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      init.body = request.body;
      // @ts-ignore
      init.duplex = 'half';
    }
    const resp = await fetch(target, init);
    const outHeaders = new Headers(resp.headers);
    return new Response(resp.body, { status: resp.status, statusText: resp.statusText, headers: outHeaders });
  },
};
