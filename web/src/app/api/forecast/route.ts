import { NextResponse } from 'next/server';
import fs from 'fs/promises';
import path from 'path';
import { exec } from 'child_process';
import { promisify } from 'util';

const execAsync = promisify(exec);

export async function GET() {
  try {
    let forecastPath = path.join(process.cwd(), '../dashboard/forecast.json');
    try {
      await fs.access(forecastPath);
    } catch {
      forecastPath = path.join(process.cwd(), 'public/data/forecast.json');
    }

    const raw = await fs.readFile(forecastPath, 'utf-8');
    const forecast = JSON.parse(raw);
    return NextResponse.json({ forecast });
  } catch {
    return NextResponse.json({ forecast: null });
  }
}

export async function POST() {
  try {
    const scriptPath = path.join(process.cwd(), '../scripts/forecast.py');
    const { stdout, stderr } = await execAsync(`python3 -c "
import json, sys
sys.path.append('${path.join(process.cwd(), '../scripts')}')
from forecast import generate
with open('${path.join(process.cwd(), '../dashboard/current.json')}') as f:
    data = json.load(f)
res = generate(data)
print(json.dumps(res))
"`);

    if (stderr && !stdout) {
      return NextResponse.json({ error: stderr }, { status: 500 });
    }

    const lines = stdout.trim().split('\n');
    const lastLine = lines[lines.length - 1];
    const forecast = JSON.parse(lastLine);

    return NextResponse.json({ forecast, message: 'Projections generated successfully' });
  } catch (error) {
    return NextResponse.json(
      { error: 'Failed to generate forecast', details: String(error) },
      { status: 500 }
    );
  }
}
