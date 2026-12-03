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
class BrowserWindow {
  constructor(){assert(handlers.has('macro:workspace'));assert(handlers.has('macro:get-analytics'));}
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
const stubs={electron,child_process:{exec:noop,execFile,spawn:noop},dotenv:{config:noop},fs:{...fs,existsSync:p=>!String(p).endsWith('settings.json')}};  // seeded data files exist; no saved settings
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
  const sentOnly=['backend-status','macro:alert-clicked','macro:data-updated','macro:renderer-log'];
  assert.deepEqual([...handlers.keys()].sort(),[...IPC_CHANNELS].filter(c=>!sentOnly.includes(c)).sort(),'every invoke channel has exactly one handler');
  assert(listeners.has('macro:renderer-log'),'renderer log listener registered');
  const calls=[];
  const api=preload(async(channel,...args)=>{calls.push(channel);assert(handlers.has(channel));return handlers.get(channel)({},...args)});
  assert.equal((await api.getWorkspace()).summary.open,0);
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
