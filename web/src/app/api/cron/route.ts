import { NextRequest, NextResponse } from 'next/server';
import { ingestForeignBenchmarks } from '@/lib/fredIngestion';

export const dynamic = 'force-dynamic';

export async function GET(req: NextRequest) {
  return handleCron(req);
}

export async function POST(req: NextRequest) {
  return handleCron(req);
}

async function handleCron(req: NextRequest) {
  const startTime = Date.now();
  const authHeader = req.headers.get('authorization');
  const { searchParams } = new URL(req.url);
  const queryKey = searchParams.get('key');
  const cronSecret = process.env.CRON_SECRET;

  // Protect route if CRON_SECRET is configured
  if (cronSecret) {
    const isAuthorized =
      authHeader === `Bearer ${cronSecret}` ||
      authHeader === cronSecret ||
      queryKey === cronSecret;

    if (!isAuthorized) {
      return NextResponse.json(
        { error: 'Unauthorized: Invalid CRON_SECRET token' },
        { status: 401 }
      );
    }
  }

  try {
    // Ingest latest foreign benchmark sovereign yields & policy rates directly from FRED
    const foreignData = await ingestForeignBenchmarks();

    const durationMs = Date.now() - startTime;

    return NextResponse.json({
      status: 'success',
      timestamp: foreignData.fetchedAt,
      durationMs,
      message: 'Daily macroeconomic dataset successfully refreshed from official FRED feeds.',
      latestBenchmarks: {
        german10Y: foreignData.de10y,
        japan10Y: foreignData.jp10y,
        uk10Y: foreignData.gb10y,
        australia10Y: foreignData.au10y,
        usTipsRealYield10Y: foreignData.tips10y,
        ecbDepositRate: foreignData.ecbRate,
        bojPolicyRate: foreignData.bojRate,
        rbaCallRate: foreignData.auRate
      }
    });
  } catch (error) {
    return NextResponse.json(
      {
        status: 'error',
        message: 'Failed to complete daily FRED refresh',
        error: String(error)
      },
      { status: 500 }
    );
  }
}
