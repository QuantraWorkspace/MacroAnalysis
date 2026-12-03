// Native notifications, backend status and renderer log forwarding.
import type { IpcContext } from './context';
import type { IpcChannel } from '../../shared/ipc-channels';
const { Notification } = require('electron');

export function register(ctx: IpcContext) {
  const { handle, ipcMain, runtime, getMainWindow } = ctx;
  // Native desktop notification for an alert raised by the renderer's alert rules.
  handle('macro:notify', (_event, payload) => {
    const title = String(payload?.title || 'Macro Terminal alert').slice(0, 120);
    const body = String(payload?.body || '').slice(0, 400);
    if (!Notification.isSupported()) return { shown: false };
    const note = new Notification({ title, body, silent: Boolean(payload?.silent) });
    note.on('click', () => { const mainWindow = getMainWindow(); if (mainWindow) { mainWindow.show(); mainWindow.focus(); mainWindow.webContents.send(('macro:alert-clicked' satisfies IpcChannel), payload?.id || null); } });
    note.show();
    return { shown: true };
  });
  handle('macro:backend-status', () => runtime.backendStatus());
  ipcMain.on(('macro:renderer-log' satisfies IpcChannel), (_event: any, entry: any) => {
    const level = ['debug', 'info', 'warn', 'error'].includes(entry?.level) ? entry.level : 'info';
    runtime.log(level, `renderer.${String(entry?.scope || 'ui').slice(0, 40)}`, String(entry?.message || '').slice(0, 4000));
  });
}
