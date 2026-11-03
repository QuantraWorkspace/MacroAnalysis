// Compile to a temporary directory and verify the desktop export bridge without real dialogs or writes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const util = require('node:util');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname, '../..');
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'quantra-export-ipc-'));
process.on('exit', () => fs.rmSync(temporary, {recursive: true, force: true}));
execFileSync(path.join(root, 'node_modules', '.bin', 'tsc'), ['--outDir', temporary], {cwd: root});
const handlers = new Map();
const commands = [], dialogs = [], writes = [];
const eventId = 'a'.repeat(24);
const bytes = Buffer.from('%PDF-export-fixture');
let exported = {filename: 'Economic-CPI.pdf', mime: 'application/pdf', content: bytes.toString('base64')};
let selection = {canceled: false, filePath: '/user-selected/report.pdf'};
let writeError = false;
function execFile() {}
execFile[util.promisify.custom] = async (command, args, options) => {
  commands.push({command, args, options});
  return {stdout: JSON.stringify(exported)};
};
const electron = {
  app: {whenReady: () => Promise.resolve(), getPath: () => '/isolated-user-data', setName() {}, on() {}},
  BrowserWindow: {}, net: {},
  ipcMain: {handle: (channel, fn) => handlers.set(channel, fn)},
  dialog: {showSaveDialog: async (...args) => {dialogs.push(args); return selection}},
};
const sandbox = vm.createContext({
  require: name => name === 'electron' ? electron : name === 'child_process' ? {exec() {}, execFile}
    : name === 'fs' ? {existsSync: () => true, promises: {writeFile: async (...args) => {if (writeError) throw Error('write failed'); writes.push(args)}}}
    : name === 'dotenv' ? {config() {}} : require(name),
  __dirname: path.join(root, 'electron'), exports: {}, Buffer, console,
  process: {platform: 'darwin', env: {QUANTRA_IPC_SMOKE_TEST: '1'}},
});
vm.runInContext(fs.readFileSync(path.join(temporary, 'electron', 'main.js'), 'utf8'), sandbox);
function preload(invoke) {
  let api: any;
  vm.runInNewContext(fs.readFileSync(path.join(temporary, 'electron', 'preload.js'), 'utf8'), {
    require: () => ({contextBridge: {exposeInMainWorld: (_name, value) => {api = value}}, ipcRenderer: {invoke}, shell: {}}),
    exports: {}, process: {platform: 'darwin'},
  });
  return api;
}
(async () => {
  await new Promise(resolve => setImmediate(resolve));
  vm.runInContext('mainWindow = {parentWindow: true}', sandbox);
  const api = preload(async (channel, ...args) => handlers.get(channel)({}, ...args));
  const saved = await api.exportEventAnalysis(eventId, 'pdf');
  assert.equal(saved.success, true);
  assert.equal(saved.filename, 'report.pdf');
  assert.equal(commands[0].command, 'python3');
  assert.deepEqual(Array.from(commands[0].args.slice(-4)), ['--event', eventId, '--format', 'pdf']);
  assert.equal(commands[0].options.timeout, 30000);
  assert.equal(dialogs[0][0].parentWindow, true);
  assert.equal(dialogs[0][1].defaultPath, 'Economic-CPI.pdf');
  assert.equal(writes[0][0], '/user-selected/report.pdf');
  assert(writes[0][1].equals(bytes));

  selection = {canceled: true};
  assert.equal((await api.exportEventAnalysis(eventId, 'pdf')).canceled, true);
  assert.equal(writes.length, 1);
  let commandCount = commands.length, dialogCount = dialogs.length;
  for (const [id, format] of [['../../private', 'pdf'], [eventId, 'csv'], [null, 'pdf']]) {
    assert((await api.exportEventAnalysis(id, format)).error);
  }
  assert.equal(commands.length, commandCount);
  assert.equal(dialogs.length, dialogCount);

  exported = {error: 'Run analysis before exporting.'};
  assert.equal((await api.exportEventAnalysis(eventId, 'pdf')).error, exported.error);
  assert.equal(dialogs.length, dialogCount);
  exported = {filename: 'wrong.csv', mime: 'text/csv', content: bytes.toString('base64')};
  assert((await api.exportEventAnalysis(eventId, 'pdf')).error);
  assert.equal(dialogs.length, dialogCount);

  exported = {filename: 'CPI.xlsx', mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', content: Buffer.from('PK-fixture').toString('base64')};
  selection = {canceled: false, filePath: '/user-selected/export.xlsx'};
  const result = await handlers.get('macro:export-event-analysis')({}, {eventId, format: 'xlsx', filePath: '/renderer-supplied/ignored.xlsx'});
  assert.equal(result.success, true);
  assert.equal(writes[1][0], '/user-selected/export.xlsx');
  writeError = true;
  assert((await api.exportEventAnalysis(eventId, 'xlsx')).error);

  const oldCalls = [];
  const oldApi = preload(async channel => {oldCalls.push(channel); if (channel === 'macro:get-setting') return {}; throw Error('Missing handler')});
  assert.match((await oldApi.exportEventAnalysis(eventId, 'pdf')).error, /Fully quit/);
  assert.deepEqual(oldCalls, ['macro:get-setting']);
  console.log('PASS: Excel/PDF export bridge, validated IDs/formats, native user-selected saves, cancellation/errors, and old-main capability guard.');
})().catch(error => {console.error(error); process.exitCode = 1});
