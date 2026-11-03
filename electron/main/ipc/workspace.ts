// Journal workspace (scripts/workspace.py): read with no payload, write with one.
import type { IpcContext } from './context';
const path = require('path');

export function register(ctx: IpcContext) {
  const { handle, PYTHON, PROJECT_DIR, execFileAsync } = ctx;
  // Shared USD calendar and grounded Intelligent Engine research backend.
  handle('macro:workspace', async (_event, payload) => {
    try {
      const input = payload === undefined ? null : JSON.stringify(payload);
      if (input && input.length > 20000) return { error: 'Workspace request is too large.' };
      const command = execFileAsync(PYTHON, [path.join(PROJECT_DIR, 'scripts', 'workspace.py'), ...(input ? ['write'] : [])], { timeout: 30000, maxBuffer: 4000000 });
      if (input) command.child.stdin.end(input);
      return JSON.parse((await command).stdout);
    } catch { return { error: 'Workspace could not be read or saved.' }; }
  });
}
