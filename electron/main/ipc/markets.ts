// Gold candles, technical analysis, event reactions, FX scorecards and the whitelisted feed scripts.
import type { IpcContext } from './context';
const path = require('path');
const fs = require('fs');

export function register(ctx: IpcContext) {
  const { handle, PYTHON, PROJECT_DIR, SCRIPTS_DIR, execFileAsync } = ctx;
  handle('macro:gold-market-data', async (_event, timeframe) => {
    try {
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'gold_market_data.py')], { timeout: 30000, maxBuffer: 1000000 });
      command.child.stdin.end(JSON.stringify({ timeframe }));
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Gold feed is unavailable or timed out.' }; }
  });

  handle('macro:technical-analysis', async (_event, payload) => {
    try {
      const input = JSON.stringify(payload);
      if (input.length > 200000) return { error: 'Request too large.' };
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'technical_analysis.py')], { timeout: 130000, maxBuffer: 1000000 });
      command.child.stdin.end(input);
      const { stdout } = await command;
      return JSON.parse(stdout);
    } catch {
      return { error: 'Technical analysis is unavailable or timed out. Try again.' };
    }
  });
  handle('macro:event-reactions', async () => {
    try {
      const { stdout } = await execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'event_reaction.py')], { timeout: 60000, maxBuffer: 2000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'Event reaction data is unavailable or timed out.' }; }
  });
  handle('macro:fx-scorecards', async (_event, refresh) => {
    try {
      const args = [path.join(PROJECT_DIR, 'scripts', 'fx_scorecards.py')];
      if (refresh === true) args.push('--refresh');
      const { stdout } = await execFileAsync(PYTHON, args, { timeout: 240000, maxBuffer: 4000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'FX scorecard data is unavailable or timed out.' }; }
  });
  // Whitelisted data scripts (scripts/feeds.json): argv only, optional JSON on stdin.
  const FEEDS = JSON.parse(fs.readFileSync(path.join(SCRIPTS_DIR, 'feeds.json'), 'utf-8'));
  handle('macro:feed', async (_event, name, args, input) => {
    const spec = typeof name === 'string' && !name.startsWith('_') ? FEEDS[name] : null;
    if (!spec) return { error: 'Unknown feed.' };
    const list = Array.isArray(args) ? args.map(String) : [];
    const ok = list.every(a => (spec.flags || []).includes(a) || (spec.commands || []).includes(a) || (spec.series && /^[A-Z0-9]{2,20}$/.test(a)));
    if (!ok) return { error: 'Argument not allowed for this feed.' };
    try {
      const command = execFileAsync(PYTHON, [path.join(SCRIPTS_DIR, spec.script), ...list], { cwd: SCRIPTS_DIR, timeout: spec.timeoutMs, maxBuffer: 8000000 });
      command.child.stdin.end(input === undefined ? '' : JSON.stringify(input));
      return JSON.parse((await command).stdout);
    } catch (err: any) {
      console.warn(`[feed] ${name} failed:`, err.message);
      return { error: 'Feed is unavailable or timed out.' };
    }
  });
}
