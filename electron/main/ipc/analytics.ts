// Accuracy dashboard and gold-bias freezing (scripts/app_accuracy.py).
import type { IpcContext } from './context';
const path = require('path');

export function register(ctx: IpcContext) {
  const { handle, PYTHON, PROJECT_DIR, execFileAsync } = ctx;
  handle('macro:get-analytics', async () => {
    try {
      const { stdout } = await execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'app_accuracy.py')], { timeout: 30000, maxBuffer: 2000000 });
      return JSON.parse(stdout);
    } catch { return { error: 'Accuracy dashboard is unavailable.' }; }
  });
  handle('macro:freeze-gold-bias', async (_event, payload) => {
    try {
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'app_accuracy.py'), 'freeze-gold-bias'], { timeout: 15000, maxBuffer: 1000000 });
      command.child.stdin.end(JSON.stringify(payload || {}));
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Gold bias could not be frozen.' }; }
  });
}
