// Verify Electron startup and preload compatibility without opening a window.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const util=require('node:util');
const root=path.resolve(__dirname,'../..');
const handlers=new Map();
const fixture={preferences:{indicators:['cpi'],goldTimeframe:'1h',releaseAlertMinutes:0},trades:[],summary:{open:0,closed:0,netPnl:0}};
let savedPayload;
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
const electron={app:{whenReady:()=>Promise.resolve(),getPath:()=>'/tmp/isolated-terminal-test',setName(){},on(){}},BrowserWindow,ipcMain:{handle(channel,fn){assert(!handlers.has(channel));handlers.set(channel,fn)}},net:{}};
vm.runInNewContext(fs.readFileSync(path.join(root,'electron/main.js'),'utf8'),{require:name=>name==='electron'?electron:name==='fs'?{existsSync:()=>true}:name==='child_process'?{exec(){},execFile}:name==='dotenv'?{config(){}}:require(name),__dirname:path.join(root,'electron'),exports:{},process:{platform:'darwin',env:{}},console});
function preload(invoke){
  let api;
  vm.runInNewContext(fs.readFileSync(path.join(root,'electron/preload.js'),'utf8'),{require:()=>({contextBridge:{exposeInMainWorld(name,value){api=value}},ipcRenderer:{invoke},shell:{}}),exports:{},process:{platform:'darwin',env:{}}});
  return api;
}
(async()=>{
  await new Promise(resolve=>setImmediate(resolve));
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
  console.log('PASS: handlers registered before window creation, workspace reads/writes, cached capability check, and old-main restart message without missing-handler calls.');
})().catch(error=>{console.error(error);process.exitCode=1});
