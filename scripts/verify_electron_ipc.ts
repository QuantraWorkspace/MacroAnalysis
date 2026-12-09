// Verify Electron startup and preload compatibility without opening a window.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const util=require('node:util');
const root=path.resolve(__dirname,'../..');
const handlers=new Map();
const fixture={preferences:{indicators:['cpi'],goldTimeframe:'1h',releaseAlertMinutes:0},trades:[],summary:{open:0,closed:0,netPnl:0}};
let savedPayload: any;
function execFile(){}
execFile[util.promisify.custom]=()=>{
  const promise=Promise.resolve({stdout:JSON.stringify(fixture),stderr:''});
  promise.child={stdin:{end(payload){savedPayload=payload}}};
  return promise;
};
const sentMessages: Array<{ channel: string; payload: any }> = [];
let windowOpenHandler: any = null;
const webContentsHandlers = new Map<string, any>();
let lastBrowserWindowOptions: any = null;
class BrowserWindow {
  webContents = {
    send(channel: string, payload: any) { sentMessages.push({ channel, payload }); },
    setWindowOpenHandler(fn: any) { windowOpenHandler = fn; },
    on(event: string, fn: any) { webContentsHandlers.set(event, fn); }
  };
  constructor(options?: any){lastBrowserWindowOptions=options;assert(handlers.has('macro:workspace'));assert(handlers.has('macro:get-analytics'));}
  loadFile(){} on(){} static getAllWindows(){return [];}
}
const listeners=new Map();
const noop=()=>{};
const electron={
  app:{whenReady:()=>Promise.resolve(),getPath:()=>'/tmp/isolated-terminal-test',setName:noop,on:noop,getVersion:()=>'0.0.0-test',isPackaged:false},
  BrowserWindow,crashReporter:{start:noop},dialog:{},Notification:class{static isSupported(){return false;}},net:{},
  ipcMain:{handle(channel,fn){assert(!handlers.has(channel),`duplicate handler ${channel}`);handlers.set(channel,fn)},on(channel,fn){listeners.set(channel,fn)}},
};
// main.js requires ./runtime, ./shared/ipc-channels and ./main/ipc/<domain>: load those real compiled files in the same
// sandbox; electron, child_process and dotenv are stubbed, timers are inert, and runtime logs go to a temp folder.
const sandboxProcess={platform:'darwin',env:{MACRO_TERMINAL_DATA_DIR:require('node:os').tmpdir(),MACRO_TERMINAL_LOG_ECHO:'0'},on:noop,stdout:process.stdout,stderr:process.stderr,versions:process.versions};
const { EventEmitter } = require('node:events');
function fakeSpawn(_cmd: string, args: string[], opts: any) {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  child.kill = noop;
  setImmediate(() => {
    if (args.includes('research')) {
      assert.equal(opts?.env?.MACRO_TERMINAL_STREAM, '1');
      child.stderr.emit('data', Buffer.from('__MT_STREAM__{"stage":"crawl","tag":"GET","msg":"Fetching Cleveland Fed"}\n'));
      child.stderr.emit('data', Buffer.from('__MT_STREAM__{"stage":"prompt","level":"ok","tag":"OK","msg":"Response in 1.2s"}\n'));
      child.stdout.emit('data', Buffer.from(JSON.stringify({ research: { predictedValue: '0.2%', model: 'gemini-2.5-flash' } })));
    } else {
      child.stdout.emit('data', Buffer.from('{}'));
    }
    child.emit('close', 0);
  });
  return child;
}
const stubs={electron,child_process:{exec:noop,execFile,spawn:fakeSpawn},dotenv:{config:noop},fs:{...fs,existsSync:p=>!String(p).endsWith('settings.json')}};  // seeded data files exist; no saved settings
const cache=new Map();
function load(file){
  if(cache.has(file))return cache.get(file).exports;
  const module={exports:{}};
  cache.set(file,module);
  const localRequire=name=>name in stubs?stubs[name]:name.startsWith('.')?load(require.resolve(path.resolve(path.dirname(file),name))):require(name);
  vm.runInNewContext(fs.readFileSync(file,'utf8'),{require:localRequire,module,exports:module.exports,__dirname:path.dirname(file),__filename:file,
    process:sandboxProcess,console:Object.create(console),Buffer,AbortSignal,setTimeout,clearTimeout,setInterval:()=>0,clearInterval:noop,setImmediate});
  return module.exports;
}
load(path.join(root,'electron/main.js'));
function preload(invoke){
  let api: any;
  vm.runInNewContext(fs.readFileSync(path.join(root,'electron/preload.js'),'utf8'),{require:()=>({contextBridge:{exposeInMainWorld(name,value){api=value}},ipcRenderer:{invoke},shell:{}}),exports:{},process:{platform:'darwin',env:{}}});
  return api;
}
(async()=>{
  await new Promise(resolve=>setImmediate(resolve));
  const {IPC_CHANNELS}=load(path.join(root,'electron/shared/ipc-channels.js'));
  const sentOnly=['backend-status','macro:alert-clicked','macro:data-updated','macro:open-source','macro:renderer-log','macro:research-log'];
  assert.deepEqual([...handlers.keys()].sort(),[...IPC_CHANNELS].filter(c=>!sentOnly.includes(c)).sort(),'every invoke channel has exactly one handler');
  assert(listeners.has('macro:renderer-log'),'renderer log listener registered');
  assert.equal(lastBrowserWindowOptions?.webPreferences?.webviewTag, true, 'mainWindow enables webviewTag for in-app source popups');
  assert.equal(typeof windowOpenHandler, 'function', 'mainWindow sets window open handler');
  assert.equal(windowOpenHandler({ url: 'https://www.federalreserve.gov/' })?.action, 'deny');
  assert.equal(sentMessages.at(-1)?.channel, 'macro:open-source');
  assert.equal(sentMessages.at(-1)?.payload?.url, 'https://www.federalreserve.gov/');
  let navPrevented = false;
  webContentsHandlers.get('will-navigate')({ preventDefault() { navPrevented = true; } }, 'https://www.bls.gov/');
  assert.equal(navPrevented, true, 'external navigation on mainWindow is intercepted');
  assert.equal(sentMessages.at(-1)?.channel, 'macro:open-source');
  assert.equal(sentMessages.at(-1)?.payload?.url, 'https://www.bls.gov/');
  const attachPrefs: any = { preload: '/evil.js', nodeIntegration: true, contextIsolation: false, sandbox: false };
  let attachPrevented = false;
  webContentsHandlers.get('will-attach-webview')({ preventDefault() { attachPrevented = true; } }, attachPrefs, { src: 'https://fred.stlouisfed.org/' });
  assert.equal(attachPrevented, false);
  assert.equal(attachPrefs.preload, undefined);
  assert.equal(attachPrefs.nodeIntegration, false);
  assert.equal(attachPrefs.contextIsolation, true);
  assert.equal(attachPrefs.sandbox, true);
  let badSrcPrevented = false;
  webContentsHandlers.get('will-attach-webview')({ preventDefault() { badSrcPrevented = true; } }, {}, { src: 'file:///etc/passwd' });
  assert.equal(badSrcPrevented, true, 'non-HTTP webview src must be blocked');
  const calls=[];
  const api=preload(async(channel,...args)=>{calls.push(channel);assert(handlers.has(channel));return handlers.get(channel)({},...args)});
  assert.equal((await api.getWorkspace()).summary.open,0);
  const researchId = 'a'.repeat(24);
  const researchRes = await api.researchEvent(researchId);
  assert.equal(researchRes?.research?.predictedValue, '0.2%');
  const streamedLogs = sentMessages.filter(m => m.channel === 'macro:research-log' && m.payload?.eventId === researchId);
  assert.equal(streamedLogs.length, 2, 'research command streams stderr __MT_STREAM__ entries over macro:research-log');
  assert.equal(streamedLogs[0].payload.stage, 'crawl');
  assert.equal(streamedLogs[1].payload.stage, 'prompt');
  await api.saveWorkspace({action:'preferences',indicators:['cpi'],goldTimeframe:'1h'});
  assert.equal(JSON.parse(savedPayload).action,'preferences');
  assert.equal(calls.filter(channel=>channel==='macro:get-setting').length,1);
  const oldCalls=[];
  const oldApi=preload(async channel=>{oldCalls.push(channel);if(channel==='macro:get-setting')return undefined;throw Error('No handler registered');});
  assert.match((await oldApi.getWorkspace()).error,/Fully quit/);
  assert.match((await oldApi.saveWorkspace({})).error,/Fully quit/);
  assert.match((await oldApi.getAnalytics()).error,/Fully quit/);
  assert.deepEqual(oldCalls,['macro:get-setting']);
  console.log('PASS: every IPC channel registered once across electron/main/ipc, handlers registered before window creation, workspace reads/writes, cached capability check, and old-main restart message without missing-handler calls.');
})().catch(error=>{console.error(error);process.exitCode=1});
