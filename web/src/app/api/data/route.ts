import { NextResponse } from 'next/server';
import fs from 'fs/promises';
import path from 'path';
import { getCachedForeignBenchmarks, ingestForeignBenchmarks } from '@/lib/fredIngestion';

export async function GET() {
  try {
    // Try reading from public/data/current.json first, fallback to ../dashboard/current.json
    let filePath = path.join(process.cwd(), 'public/data/current.json');
    try {
      await fs.access(filePath);
    } catch {
      filePath = path.join(process.cwd(), '../dashboard/current.json');
    }

    const raw = await fs.readFile(filePath, 'utf-8');
    const data = JSON.parse(raw);

    // Ingest or retrieve cached foreign benchmarks
    let foreign = getCachedForeignBenchmarks();
    if (!foreign) {
      try {
        foreign = await ingestForeignBenchmarks();
      } catch (e) {
        console.warn('Could not ingest live foreign benchmarks:', e);
      }
    }

    if (foreign) {
      data.foreignBenchmarks = foreign;
    }

    return NextResponse.json(data);
  } catch (error) {
    return NextResponse.json(
      { error: 'Failed to read current macro data', details: String(error) },
      { status: 500 }
    );
  }
}
