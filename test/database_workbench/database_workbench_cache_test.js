const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const nodes = new Map();
const node = selector => {
  if (!nodes.has(selector)) nodes.set(selector, {disabled: false, hidden: false, textContent: '', innerHTML: '', value: '', replaceChildren() {}});
  return nodes.get(selector);
};
const requests = [];
const notices = [];
const progress = [];
const context = {
  state: {database: 'mysql', objects: {tables: [{name: 'old', type: 'TABLE'}], views: [], routines: []}, objectBusy: false, completionRequestId: 0, completionTimer: null, completionItems: []},
  window: {clearTimeout},
  setTimeout: callback => { callback(); return 1; },
  requestAnimationFrame: callback => callback(),
  $: node,
  postApi: async (url, payload) => {
    requests.push({url, payload});
    return {tables: [], views: [], routines: [], _metadata_cache: {source: 'redis'}};
  },
  renderObjects() {}, renderCacheTime() {}, setConnectionState() {}, syncDatabaseWorkbenchCloseButton() {},
  setObjectRefreshProgress: (...args) => progress.push(args), clearObjectRefreshProgress() {},
  hideCompletions() {},
  setStatus: async (...args) => notices.push(args),
  confirmAction: async () => false,
  objectPayload: () => ({name: 'staff', columns: [{name: 'id'}]}),
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  async function loadObjects('), source.indexOf('  function setObjectStatus(')), context);
vm.runInContext(source.slice(source.indexOf('  async function confirmMetadataRefresh('), source.indexOf('  async function applySchema(')), context);

(async () => {
  assert.equal(await context.loadObjects(true), true);
  assert.equal(requests[0].payload.refresh, true);
  assert.equal(requests.length, 1, 'object refresh must not load the full completion catalog');
  assert.equal(context.state.objectsLoaded, true);
  assert.deepEqual(progress.map(([value]) => value), [0, 65, 90, 100], 'refresh reports progress from start through the rendered object tree');
  assert.equal(node('#dbwRefreshObjects').disabled, false);
  const old = context.state.objects;
  context.postApi = async () => { throw new Error('database unavailable'); };
  assert.equal(await context.loadObjects(true), false);
  assert.equal(context.state.objects, old, 'failed refresh must preserve displayed objects');
  assert.match(notices.at(-1)[0], /database unavailable/);
  assert.equal(node('#dbwDatabase').disabled, false);

  const noticesBeforeDdl = notices.length;
  assert.equal(await context.loadObjects(false, {showDialog: false}), false);
  assert.equal(notices.length, noticesBeforeDdl, 'the completed DDL presents its own list refresh warning');
  context.postApi = async () => ({tables: [], views: [], routines: [], _metadata_cache: {warning: '共享缓存未更新'}});
  assert.equal(await context.loadObjects(false, {showDialog: false}), true);
  assert.equal(notices.length, noticesBeforeDdl, 'a successfully loaded list keeps its cache warning in the sidebar');

  const opened = [];
  context.openObject = async (...args) => opened.push(args);
  context.state.object = {detail: {name: 'staff', object_type: 'TABLE'}, originalPayload: 'old'};
  await context.refreshObject();
  assert.equal(opened.length, 0, 'cancel must not request or discard edits');
  context.confirmAction = async () => true;
  await context.refreshObject();
  assert.equal(opened.length, 1);
  assert.equal(opened[0][1], true, 'object refresh must explicitly bypass cache');
  context.state.object.originalPayload = JSON.stringify(context.objectPayload());
  context.confirmAction = async () => { throw new Error('unchanged object should not prompt'); };
  await context.refreshObject();
  assert.equal(opened.length, 2);

  node('#dbwObjectEditor').hidden = true;
  context.loadObjects = async refresh => { assert.equal(refresh, true); return true; };
  await context.refreshObjects();
  assert.equal(opened.length, 2, 'refresh in query view must not reopen a hidden object');
  console.log('PASS metadata refresh requests, failure preservation, dirty confirmation and hidden-editor behavior');
})().catch(error => { console.error(error); process.exitCode = 1; });
