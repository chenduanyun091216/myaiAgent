const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const importUiSource = fs.readFileSync('static/manager/vector/import.js', 'utf8');
const coreSource = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const scriptTags = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const vectorTemplate = fs.readFileSync('templates/manager/vector.html', 'utf8');
const vectorStyles = fs.readFileSync('static/manager/vector/vector-files.css', 'utf8');
const managerTemplate = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.ok(scriptTags.indexOf('manager-core.js') < scriptTags.indexOf('vector/import.js'), 'vector import UI loads after shared controller globals');
assert.match(scriptTags, /vector\/import\.js\?v=20261015-03/);
assert.match(managerTemplate, /vector-files\.css\?v=20261107-vector-card-outline-01/);
assert.match(vectorTemplate, /<div class="vector-import-head">[\s\S]*?<div class="vector-import-options"><\/div>[\s\S]*?<label class="small-btn vector-import-button"[\s\S]*?<\/label>[\s\S]*?<\/div>[\s\S]*?<p class="vector-format-hint">[\s\S]*?<div class="vector-import-status" hidden><\/div>/);
assert.doesNotMatch(vectorStyles, /#shell #view-vector \.vector-actions,\s*#shell #view-vector \.vector-library\s*\{/);
assert.doesNotMatch(importUiSource, /vector-import-status/);
assert.match(importUiSource, /progressLabel\.textContent=percent\+'%'/);
assert.match(importUiSource, /progressLabel\.textContent='选择文档'/);
assert.doesNotMatch(importUiSource, /pointer-events\s*:\s*none/);
assert.doesNotMatch(vectorStyles, /#view-vector \.import-card \.vector-import-status\s*\{/);
const uploadedFilesIconRule = vectorStyles.match(/#view-vector \.vector-files-heading h3 \.vector-action-icon\s*\{([\s\S]*?)\}/)?.[1] || '';
assert.match(uploadedFilesIconRule, /width:\s*26px/);
assert.match(uploadedFilesIconRule, /object-fit:\s*contain/);
const importButtonRule = vectorStyles.match(/#view-vector \.import-card \.vector-import-button \{([\s\S]*?)\}/)?.[1] || '';
assert.match(importButtonRule, /grid-column:\s*2/);
assert.match(importButtonRule, /grid-row:\s*1/);
const bindingSource = importUiSource.split('\n').find(line => line.startsWith('const vectorImportCard='));
assert.ok(bindingSource, 'the vector import module should own its DOM references');
assert.doesNotMatch(coreSource, /const vectorImportCard=/, 'the shared controller should not own vector-only DOM references');

const bindingInput = {name: 'input'}, bindingCalls = [];
const bindingCard = {querySelector(selector) {
  bindingCalls.push(selector);
  return bindingInput;
}};
const bindingContext = {
  document: {querySelector(selector) {bindingCalls.push(selector); return bindingCard;}},
};
vm.runInNewContext(`${bindingSource};globalThis.card=vectorImportCard;globalThis.input=vectorImportInput;`, bindingContext);
assert.deepEqual(bindingCalls, ['#view-vector .import-card', 'input[type="file"]']);
assert.equal(bindingContext.card, bindingCard);
assert.equal(bindingContext.input, bindingInput);

function createSandbox({collectionName = 'docs', response = {ok: true, task_id: 'task-1'}, status = [{status: 'processing', total: 2, processed: 1}, {status: 'completed', total: 2, processed: 2, imported: 2, skipped: 1}]} = {}) {
  const alerts = [], apiCalls = [], notifications = [];
  let fetchCall = null, reloadCount = 0;
  const progressLabel = {textContent: '选择文档'};
  const icon = {innerHTML: ''};
  const button = {
    title: '选择文档', attributes: {}, classes: new Set(),
    classList: {add(value) {button.classes.add(value);}, remove(value) {button.classes.delete(value);}},
    setAttribute(name, value) {button.attributes[name] = value;},
    removeAttribute(name) {delete button.attributes[name];},
    querySelector(selector) {return selector === 'svg' ? icon : progressLabel;},
  };
  const vectorImportCard = {querySelector(selector) {
    if (selector === 'input[type=\"file\"]') return vectorImportInput;
    if (selector === '.vector-chunk-size') return {value: '768'};
    if (selector === '.vector-chunk-overlap') return {value: '32'};
    if (selector === '.vector-import-button') return button;
    return null;
  }};
  const vectorImportInput = {
    files: [{name: 'sample.docx'}], value: 'sample.docx', onchange: null, listeners: {},
    addEventListener(name, handler) {this.listeners[name] = handler;},
  };
  class FormDataMock {
    constructor() {this.entries = [];}
    append(name, value) {this.entries.push([name, value]);}
  }
  const progressSnapshots = [];
  const pollSnapshots = [];
  const sandbox = {
    document: {querySelector: selector => {assert.equal(selector, '#view-vector .import-card'); return vectorImportCard;}, createElement: () => ({}), head: {append() {}}},
    collection: () => collectionName,
    FormData: FormDataMock,
    fetch: async (url, options) => {
      fetchCall = {url, options};
      return {ok: response.ok, json: async () => response.json || (response.task_id ? {task_id: response.task_id} : response)};
    },
    api: async (url, options) => {apiCalls.push({url, options});pollSnapshots.push(progressLabel.textContent);return Array.isArray(status)?status.shift():status;},
    loadCollections: async () => {reloadCount += 1;},
    uiAlert: async message => {
      alerts.push(message);
      progressSnapshots.push({text: progressLabel.textContent, title: button.title, label: button.attributes['aria-label'], busy: button.attributes['aria-busy']});
    },
    window: {notifyManagerFilesChanged: reason => notifications.push(reason)},
    setTimeout(callback) {callback();},
  };
  vm.createContext(sandbox);
  vm.runInContext(importUiSource, sandbox);
  return {sandbox, vectorImportInput, alerts, apiCalls, notifications, button, icon, progressLabel, progressSnapshots, pollSnapshots, get fetchCall() {return fetchCall;}, get reloadCount() {return reloadCount;}};
}

(async () => {
  const run = createSandbox();
  await run.vectorImportInput.onchange();
  assert.equal(run.vectorImportInput.value, '');
  assert.equal(run.fetchCall.url, '/jxai/apijson/chromadb/import');
  assert.deepEqual(run.fetchCall.options.body.entries.map(([name, value]) => name === 'file' ? [name, value.name] : [name, value]), [
    ['file', 'sample.docx'], ['collection_name', 'docs'], ['chunk_size', '768'], ['chunk_overlap', '32'],
  ]);
  assert.deepEqual(run.apiCalls.map(call => call.url), ['/jxai/apijson/chromadb/import/status?task_id=task-1', '/jxai/apijson/chromadb/import/status?task_id=task-1']);
  assert.deepEqual(run.pollSnapshots, ['0%', '50%']);
  assert.deepEqual(JSON.parse(JSON.stringify(run.apiCalls[0].options)), {headers: {'X-Manager-Activity': '0'}});
  assert.deepEqual(run.notifications, ['vector_import']);
  assert.equal(run.reloadCount, 1);
  assert.deepEqual(run.alerts, ['导入完成：新增2个document，跳过1个重复document']);
  assert.deepEqual(run.progressSnapshots[0], {text: '100%', title: '导入中 100%（2/2）', label: '导入中 100%（2/2）', busy: 'true'});
  assert.equal(run.progressLabel.textContent, '选择文档');
  assert.equal(run.button.classes.has('is-processing'), false);
  assert.equal(run.button.attributes['aria-busy'], undefined);
  assert.equal(run.button.title, '选择文档');
  console.log('PASS vector import success, multipart fields, status polling, notification and cleanup');

  const missingCollection = createSandbox({collectionName: ''});
  await missingCollection.vectorImportInput.onchange();
  assert.equal(missingCollection.fetchCall, null);
  assert.deepEqual(missingCollection.alerts, ['请先选择collection']);
  console.log('PASS vector import requires a selected collection');

  const busy = createSandbox();
  vm.runInContext('vectorImportRunning = true', busy.sandbox);
  busy.progressLabel.textContent = '55%';
  await busy.vectorImportInput.onchange();
  assert.equal(busy.fetchCall, null);
  assert.equal(busy.progressLabel.textContent, '55%');
  assert.deepEqual(busy.alerts, ['已有文档正在导入，请等待完成后再试']);
  console.log('PASS active import keeps progress on the picker button and rejects a second upload');

  const failed = createSandbox({response: {ok: false, json: {error: 'upload rejected'}}});
  await failed.vectorImportInput.onchange();
  assert.deepEqual(failed.alerts, ['导入失败：upload rejected']);
  assert.equal(failed.progressLabel.textContent, '选择文档');
  assert.equal(failed.button.classes.has('is-processing'), false);
  console.log('PASS vector import failure feedback and UI cleanup');
})().catch(error => {console.error(error); process.exitCode = 1;});
