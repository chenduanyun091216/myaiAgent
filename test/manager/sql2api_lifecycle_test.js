const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/sql2api/sql2api.js', 'utf8');
function harness(api) {
  const alerts = [], nodes = new Map(), observers = [], window = {addEventListener() {}};
  function node(id) {
    if (!nodes.has(id)) {
      const classes = new Set(id === 'data-sql2api-panel' ? ['hidden'] : []);
      nodes.set(id, {value: '', textContent: '', innerHTML: '', events: {}, disabled: false, open: false,
        showModal() { this.open = true; }, close() { this.open = false; }, focus() {},
        setAttribute(key, value) { this[key] = value; },
        classList: {contains: key => classes.has(key), toggle(key, enabled) { enabled ? classes.add(key) : classes.delete(key); }, remove: key => classes.delete(key)},
        addEventListener(type, callback) { this.events[type] = callback; }, dispatchEvent() {}, querySelectorAll() { return []; }});
    }
    return nodes.get(id);
  }
  vm.runInNewContext(source, {window, document: {getElementById: node}, managerCurrentUser: null,
    managerDisplayUsers: [{username: 'alice', full_name: '张三'}],
    setTimeout, clearTimeout,
    MutationObserver: class {constructor(callback) { observers.push(callback); } observe() {}},
    Event: class {}, api, uiConfirm: async () => false, uiAlert: async message => { alerts.push(message); }, uiPrompt: async () => false});
  return {window, node, alerts, load: observers[0]};
}
const catalog = {revision: 1, folders: [{id: 'folder', name: 'Private folder', prefix: 'private', owner: 'alice', apis: [
  {id: 'api', name: 'Private SQL', method: 'POST', path: '/test', db: 'mysql', sql: 'SELECT 123 AS private_field', params: {}, outputs: [], published: null}
]}]};
(async () => {
  let resolve, requests = 0;
  const first = harness(() => { requests++; return new Promise(done => { resolve = done; }); });
  first.window.initSql2ApiWorkspace({username: 'alice'});
  first.node('data-sql2api-panel').classList.remove('hidden');
  const pending = first.load();
  first.window.resetSql2ApiWorkspace();
  resolve(catalog); await pending;
  assert.equal(first.node('s2a-sql').value, '');
  assert.ok(!first.node('s2a-tree').innerHTML.includes('Private SQL'), 'late prior-account results must not reappear');
  assert.equal(requests, 1);

  requests = 0;
  const second = harness(async () => { requests++; return structuredClone(catalog); });
  second.window.initSql2ApiWorkspace({username: 'alice'});
  second.node('data-sql2api-panel').classList.remove('hidden');
  await second.load();
  second.node('s2a-name').value = 'Changed';
  second.node('s2a-name').events.input();
  const before = requests;
  assert.equal(await second.window.confirmSql2ApiLogout(), false);
  assert.equal(requests, before, 'cancel logout must not save or request anything');
  assert.equal(second.node('s2a-name').value, 'Changed');
  second.node('data-sql2api-panel').classList.toggle('hidden', true);
  second.window.initSql2ApiWorkspace({username: 'bob'});
  assert.equal(second.node('s2a-sql').value, '', 'new account starts with an empty editor');
  second.node('data-sql2api-panel').classList.toggle('hidden', false);
  await second.load();
  assert.match(second.node('s2a-tree').innerHTML, /Private SQL/, 'other users can see interfaces');
  assert.match(second.node('s2a-tree').innerHTML, /创建者[：\s]*张三/);
  assert.match(second.node('s2a-tree').innerHTML, /data-delete-folder="0" aria-disabled="true"/);
  assert.match(second.node('s2a-tree').innerHTML, /data-delete-api="0" data-folder="0" aria-disabled="true"/);
  assert.doesNotMatch(second.node('s2a-tree').innerHTML, /data-new-api/);
  assert.match(second.node('s2a-readonly').textContent, /创建者：张三/);
  assert.equal(second.node('s2a-sql').disabled, false);
  assert.equal(second.node('s2a-save').disabled, false);
  assert.equal(second.node('s2a-save')['aria-disabled'], 'true');
  assert.equal(second.node('s2a-publish')['aria-disabled'], 'true');
  assert.equal(second.node('s2a-run').disabled, false, 'read-only users can run queries');
  const beforeDeniedSave = requests;
  await second.node('s2a-save').events.click();
  assert.match(second.alerts.at(-1), /当前接口是张三的，您暂时没有权限编辑/);
  assert.equal(requests, beforeDeniedSave, 'a denied save does not send a request');
  const deniedDelete = {dataset: {deleteApi: '0', folder: '0'}, getAttribute: () => 'true'};
  second.node('s2a-tree').events.click({target: {closest: () => deniedDelete}, preventDefault() {}});
  assert.match(second.alerts.at(-1), /当前接口是张三的，您暂时没有权限编辑/);
  assert.equal(requests, beforeDeniedSave, 'a denied delete does not send a request');
  let createCalls = 0;
  const cancel = harness(async () => { createCalls++; return {revision: 0, folders: []}; });
  cancel.window.initSql2ApiWorkspace({username: 'alice'});
  cancel.node('data-sql2api-panel').classList.remove('hidden');
  await cancel.load();
  const callsBeforeCancel = createCalls;
  await cancel.node('s2a-add-folder').events.click();
  cancel.node('s2a-folder-cancel').events.click?.();
  assert.deepEqual(cancel.alerts, [], 'cancel directory creation must not call trim on false or show an error');
  assert.equal(createCalls, callsBeforeCancel, 'cancel directory creation must not write');
  cancel.node('s2a-add-folder').events.click();
  cancel.node('s2a-folder-name').value = '验收目录';
  cancel.node('s2a-folder-prefix').value = '中文';
  await cancel.node('s2a-folder-form').events.submit({preventDefault() {}});
  assert.equal(createCalls, callsBeforeCancel, 'invalid prefix must not write');
  assert.ok(cancel.node('s2a-folder-prefix-error').textContent);
  cancel.node('s2a-folder-prefix').value = 'lwzd';
  await cancel.node('s2a-folder-form').events.submit({preventDefault() {}});
  assert.equal(createCalls, callsBeforeCancel + 1, 'valid directory form must submit once');
  assert.equal(cancel.node('s2a-folder-dialog').open, false, 'successful creation closes the form');
  const detect = harness(async () => structuredClone(catalog));
  detect.window.initSql2ApiWorkspace({username: 'alice'});
  detect.node('data-sql2api-panel').classList.remove('hidden');
  await detect.load();
  detect.node('s2a-sql').value = 'SELECT ${active} -- ${comment}\n/* ${block_comment} */';
  detect.node('s2a-sql').events.input();
  detect.node('s2a-detect').events.click();
  assert.match(detect.node('s2a-params').innerHTML, /active/);
  assert.doesNotMatch(detect.node('s2a-params').innerHTML, /comment/);
  assert.equal(detect.node('s2a-status').textContent, '已识别1个入参');
  const empty = harness(async () => ({revision: 0, folders: []}));
  empty.window.initSql2ApiWorkspace({username: 'alice'});
  empty.node('data-sql2api-panel').classList.remove('hidden');
  await empty.load();
  assert.equal(empty.node('s2a-empty-selection').hidden, false);
  await empty.node('s2a-empty-selection').events.click();
  assert.match(empty.alerts[0], /请选中接口/);
  assert.match(empty.alerts[0], /左上角 \+ 新建目录/);
  empty.node('data-sql2api-panel').events.click({
    target: {closest: selector => selector === '.s2a-main,.s2a-parameters' ? {} : null},
    preventDefault() {}, stopImmediatePropagation() {},
  });
  assert.equal(empty.alerts.length, 2, 'clicking another workspace panel also explains how to continue');
  const occupied = harness(async url => {
    if (url.endsWith('/catalog')) return {revision: 0, folders: [{id: 'folder', name: '劳务驻点', prefix: 'lwzd', apis: []}]};
    throw new Error('英文路由前缀已存在；请在目录中按前缀搜索，若无结果则可能被其他账号占用，请换用其他前缀');
  });
  occupied.window.initSql2ApiWorkspace({username: 'alice'});
  occupied.node('data-sql2api-panel').classList.remove('hidden');
  await occupied.load();
  occupied.node('s2a-add-folder').events.click();
  occupied.node('s2a-folder-name').value = '劳务驻点';
  occupied.node('s2a-folder-prefix').value = 'lwzd';
  await occupied.node('s2a-folder-form').events.submit({preventDefault() {}});
  assert.equal(occupied.node('s2a-search').value, 'lwzd');
  assert.match(occupied.node('s2a-tree').innerHTML, /劳务驻点/);
  assert.match(occupied.node('s2a-folder-error').textContent, /劳务驻点 \/lwzd/);
  assert.match(occupied.node('s2a-folder-error').textContent, /取消后即可查看/);
  console.log('PASS sql2api account reset, stale-response isolation, and cancel logout no-op');
})().catch(error => { console.error(error); process.exitCode = 1; });
