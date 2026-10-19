// Test the genuine main/preload IPC bridge in an invisible Electron window.
const path = require('node:path');
const assert = require('node:assert/strict');
process.env.QUANTRA_IPC_SMOKE_TEST = '1';
const {app,BrowserWindow} = require('electron');
require('../electron/main.js');
const timer=setTimeout(()=>{console.error('FAIL: desktop IPC test timed out');app.exit(1)},45000);
app.whenReady().then(async()=>{
  const window=new BrowserWindow({show:false,webPreferences:{preload:path.resolve(__dirname,'../../electron/preload.js'),contextIsolation:true,nodeIntegration:false}});
  await window.loadURL('data:text/html,<html><body>Workspace IPC smoke test</body></html>');
  const result=await window.webContents.executeJavaScript('(async () => ({workspace: await window.electronAPI.getWorkspace(), analytics: await window.electronAPI.getAnalytics()}))()');
  assert(!result.workspace.error, result.workspace.error);
  assert(result.workspace.preferences);
  assert(Array.isArray(result.workspace.trades));
  assert(!result.analytics.error,result.analytics.error);
  assert(result.analytics.technical);
  console.log('PASS: real Electron renderer → preload → main → Python workspace and analytics services.');
  clearTimeout(timer);window.destroy();app.exit(0);
}).catch(error=>{console.error('FAIL:',error.message);clearTimeout(timer);app.exit(1)});
