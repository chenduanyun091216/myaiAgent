const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
class Node {
  constructor() { this.handlers = {}; this.dataset = {}; this.style = {}; this.classes = new Set(); this.classList = {toggle: (name, enabled) => enabled ? this.classes.add(name) : this.classes.delete(name), contains: name => this.classes.has(name)}; this.hidden = true; this.disabled = false; this.value = ''; this.files = []; this.offsetWidth = 180; this.offsetHeight = 180; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  getBoundingClientRect() { return {left: 900, bottom: 750}; }
  querySelector() { return this; }
  querySelectorAll() { return [this]; }
  getAttribute(name) { return this.attributes?.[name] ?? null; }
  setAttribute(name, value) { this.attributes ||= {}; this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes?.[name]; }
  focus() {} contains() { return false; } remove() {}
}
const nodes = new Map();
const get = id => { if (!nodes.has(id)) nodes.set(id, new Node()); return nodes.get(id); };
const calls = [], exportedPayloads = [], notices = [];
let clickedDownloads = 0;
let confirmations = false, exportTruncated = false, needsConfirmation = false;
let canExport = true;
const state = {database: 'mysql', activeId: 1, queries: [{id: 1, result: {columns: ['id'], sql: 'SELECT id FROM staff LIMIT 125', database: 'mysql'}}]};
const context = {
  window: {
    innerWidth: 1000, innerHeight: 800, addEventListener() {},
    setManagerPermission(control, allowed, message) {
      if (allowed) { delete control.dataset.managerPermission; control.removeAttribute('aria-disabled'); }
      else { control.dataset.managerPermission = message; control.setAttribute('aria-disabled', 'true'); }
      control.classList.toggle('manager-permission-denied', !allowed);
    },
    showManagerPermissionToast: message => notices.push([message]),
  },
  document: {getElementById: get, addEventListener() {}, body: {append() {}}, createElement() { const link = new Node(); link.click = () => clickedDownloads++; return link; }},
  URL: {createObjectURL: () => 'blob:csv-test', revokeObjectURL() {}},
  setTimeout: fn => fn(),
  fetch: async (url, options) => {
    const payload = JSON.parse(options.body);
    exportedPayloads.push(payload);
    if (needsConfirmation && !payload.confirm_large_export) return {ok: true, headers: {get: key => key === 'content-type' ? 'application/json' : null}, json: async () => ({requires_confirmation: true})};
    return {ok: true, headers: {get: key => key === 'content-type' ? 'text/csv; charset=utf-8' : key === 'X-Export-Truncated' ? String(exportTruncated) : '125'}, blob: async () => ({})};
  },
  switchView: value => calls.push(['view', value]),
  switchDataManagementTab: value => calls.push(['tab', value]),
  resetDataImportForm: () => calls.push(['reset']), renderDataImportDbSwitch() {},
};
assert.ok(manager.includes('table-actions.js?v=20261023-admin-export-01'), 'table actions script has a fresh cache key');
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/manager/database-workbench/table-actions.js', 'utf8'), context);
const menu = get('#dbwTableMenu');
const menuButtons = ['properties', 'rename', 'import', 'export', 'drop'].map(action => {
  const button = new Node();
  button.dataset.tableAction = action;
  button.hidden = false;
  return button;
});
menu.querySelectorAll = selector => selector.includes('table-action') ? menuButtons : menuButtons.filter(button => !button.hidden && !button.disabled);
menu.querySelector = selector => selector.includes('data-table-action="export"')
  ? menuButtons.find(button => button.dataset.tableAction === 'export')
  : menuButtons[0];
menu.setAttribute = () => {};
const root = {querySelector: get, querySelectorAll: () => [get('#dbwExportResult'), get('#dbwExportTableData')]};
const api = context.window.DatabaseWorkbenchTableActions.create({
  root, state,
  canExport: () => canExport,
  openObject: async item => calls.push(['open', item.name]),
  postApi: async (url, payload) => {
    calls.push(['post', payload]);
    if (!payload.confirm_write) { const error = new Error('confirm'); error.status = 409; error.data = {requires_confirmation: true, sql: 'DDL'}; throw error; }
    return {success: true};
  },
  dialog: async () => 'new_staff', confirmAction: async () => confirmations,
  setStatus: async (...args) => notices.push(args), loadObjects: async () => calls.push(['refresh']),
  clearObject: () => calls.push(['clear']),
});
const button = new Node();
api.bindTable(button, {name: 'staff', type: 'TABLE'});
const openMenu = () => button.handlers.contextmenu({preventDefault() {}, currentTarget: button, clientX: 990, clientY: 790});
const act = async action => { openMenu(); await menu.handlers.click({target: {closest: () => ({dataset: {tableAction: action}})}}); };
(async () => {
  openMenu();
  assert.equal(menu.style.left, '812px');
  assert.equal(menu.style.top, '612px');
  await act('properties');
  assert.deepEqual(calls.at(-1), ['open', 'staff']);
  await act('import');
  assert.ok(calls.some(call => call[0] === 'view' && call[1] === 'data-distribution'));
  assert.ok(calls.some(call => call[0] === 'tab' && call[1] === 'import'));
  assert.equal(get('dataImportTargetTable').value, 'staff');
  assert.equal(get('dataImportDbSwitch').dataset.targetDb, 'mysql');
  const resets = calls.filter(call => call[0] === 'reset').length;
  get('dataImportProgress').getAttribute = () => 'true';
  await act('import');
  assert.equal(calls.filter(call => call[0] === 'reset').length, resets, 'running import must not be reset');
  get('dataImportProgress').getAttribute = () => null;
  await act('export');
  assert.equal(exportedPayloads[0].table, 'staff');
  assert.equal(exportedPayloads[0].sql, undefined, 'table export must not use the 50-row preview SQL');
  assert.equal(clickedDownloads, 1);
  assert.match(get('#dbwExportStatus').textContent, /125/);
  await get('#dbwExportResult').handlers.click();
  assert.equal(exportedPayloads[1].sql, state.queries[0].result.sql);
  needsConfirmation = true;
  const downloadCount = clickedDownloads;
  await act('export');
  assert.equal(clickedDownloads, downloadCount, 'cancelling the large export must not download a file');
  assert.equal(get('#dbwExportStatus').textContent, '已取消导出');
  confirmations = true;
  await act('export');
  assert.equal(exportedPayloads.at(-1).confirm_large_export, true, 'confirmation must precede the export request');
  assert.equal(clickedDownloads, downloadCount + 1);
  confirmations = false;
  needsConfirmation = false;
  exportTruncated = true;
  await act('export');
  assert.match(get('#dbwExportStatus').textContent, /仅导出前\s*2\s*万行/);
  await act('drop');
  assert.equal(calls.filter(call => call[0] === 'post').length, 1, 'cancel must not submit confirmed DDL');
  confirmations = true;
  state.object = {detail: {name: 'staff', object_type: 'TABLE'}};
  await act('rename');
  const posts = calls.filter(call => call[0] === 'post');
  assert.equal(posts.length, 3);
  assert.equal(posts.at(-1)[1].confirm_write, true);
  assert.equal(posts.at(-1)[1].new_name, 'new_staff');
  assert.ok(calls.some(call => call[0] === 'refresh'));
  assert.equal(state.objectBusy, false);
  context.fetch = async () => ({ok: false, status: 500, json: async () => ({error: 'query failed'})});
  await act('export');
  assert.match(notices.at(-1)[0], /query failed/);
  assert.equal(clickedDownloads, 4, 'failure must not initiate a partial download');
  canExport = false;
  api.syncExportButtons();
  assert.equal(get('#dbwExportResult').disabled, false, 'denied export remains clickable for permission feedback');
  assert.equal(get('#dbwExportResult').classList.contains('manager-permission-denied'), true, 'result export is visibly disabled');
  assert.equal(get('#dbwExportTableData').dataset.managerPermission, '无权导出数据，仅管理员可操作');
  const exportCount = exportedPayloads.length;
  await get('#dbwExportResult').handlers.click({type: 'click'});
  await get('#dbwExportTableData').handlers.click({type: 'click'});
  await act('export');
  assert.equal(exportedPayloads.length, exportCount, 'non-admin export attempts do not send CSV requests');
  const menuExportButton = menuButtons.find(button => button.dataset.tableAction === 'export');
  assert.equal(menuExportButton.disabled, false, 'denied context-menu export remains clickable for feedback');
  assert.equal(menuExportButton.classList.contains('manager-permission-denied'), true, 'context-menu export is visibly disabled');
  assert.equal(notices.at(-1)[0], '无权导出数据，仅管理员可操作', 'denied export uses the shared permission toast');
  console.log('PASS table actions respect the admin-only CSV export permission');
})().catch(error => {console.error(error);process.exitCode=1;});
