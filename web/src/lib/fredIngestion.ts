/**
 * FRED Live Ingestion Engine
 * Fetches real-time US indicators and foreign G10 sovereign yields/rates directly from FRED CSV endpoints.
 * Compatible with Next.js edge/serverless runtime on Vercel.
 */

export interface FredObservation {
  date: string;
  value: number;
}

export interface ForeignMacroLive {
  de10y: { value: number; date: string } | null;
  jp10y: { value: number; date: string } | null;
  gb10y: { value: number; date: string } | null;
  au10y: { value: number; date: string } | null;
  tips10y: { value: number; date: string } | null;
  ecbRate: { value: number; date: string } | null;
  bojRate: { value: number; date: string } | null;
  auRate: { value: number; date: string } | null;
  fetchedAt: string;
}

// In-memory cache for live foreign benchmark overrides
let liveForeignCache: ForeignMacroLive | null = null;

export async function fetchFredSeries(seriesId: string): Promise<FredObservation[]> {
  const url = `https://fred.stlouisfed.org/graph/fredgraph.csv?id=${seriesId}`;
  const res = await fetch(url, {
    headers: {
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
      Accept: 'text/csv,text/plain,*/*'
    },
    signal: AbortSignal.timeout(3000),
    next: { revalidate: 3600 }
  });

  if (!res.ok) {
    throw new Error(`FRED fetch failed for ${seriesId}: HTTP ${res.status}`);
  }

  const text = await res.text();
  const lines = text.trim().split('\n');
  const rows: FredObservation[] = [];

  for (let i = 1; i < lines.length; i++) {
    const parts = lines[i].split(',');
    if (parts.length < 2) continue;
    const d = parts[0].trim();
    const valStr = parts[1].trim();

    if (!d || !valStr || valStr === '.' || valStr === '') continue;
    const v = parseFloat(valStr);
    if (Number.isFinite(v)) {
      rows.push({ date: d, value: v });
    }
  }

  return rows;
}

export async function fetchLatestObservation(seriesId: string): Promise<{ value: number; date: string } | null> {
  try {
    const rows = await fetchFredSeries(seriesId);
    if (!rows.length) return null;
    const last = rows[rows.length - 1];
    return { value: last.value, date: last.date };
  } catch (err) {
    console.warn(`[FRED] Could not fetch series ${seriesId}:`, err);
    return null;
  }
}

/**
 * Ingests live foreign sovereign benchmarks from official FRED international series
 */
export async function ingestForeignBenchmarks(): Promise<ForeignMacroLive> {
  const [de10y, jp10y, gb10y, au10y, tips10y, ecbRate, bojRate, auRate] = await Promise.all([
    fetchLatestObservation('IRLTLT01DEM156N'), // German 10Y Bund
    fetchLatestObservation('IRLTLT01JPM156N'), // Japan 10Y JGB
    fetchLatestObservation('IRLTLT01GBM156N'), // UK 10Y Gilt
    fetchLatestObservation('IRLTLT01AUM156N'), // Australia 10Y Sovereign
    fetchLatestObservation('DFII10'),          // US 10Y TIPS Real Yield
    fetchLatestObservation('ECBDFR'),          // ECB Deposit Rate
    fetchLatestObservation('IRSTCB01JPM156N'), // BOJ Policy Rate
    fetchLatestObservation('IRSTCI01AUM156N'), // AU Cash / Call Rate
  ]);

  const payload: ForeignMacroLive = {
    de10y,
    jp10y,
    gb10y,
    au10y,
    tips10y,
    ecbRate,
    bojRate,
    auRate,
    fetchedAt: new Date().toISOString()
  };

  liveForeignCache = payload;
  return payload;
}

export function getCachedForeignBenchmarks(): ForeignMacroLive | null {
  return liveForeignCache;
}
