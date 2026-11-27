const assert = require('node:assert/strict');
const fs = require('node:fs');
const managerCoreSource = require('./manager_core_source');
const vm = require('node:vm');
const listeners = {};
let toast, timeout, timerId = 0, cleared = 0;
const document = {
  getElementById(id) {return id === 'managerPermissionToast' ? toast : {appendChild(node) {toast = node;}};},
  createElement() {return {hidden: true, dataset: {}, style: {setProperty(name, value) {this[name] = value;}}, setAttribute() {}, getBoundingClientRect() {return {width: 200, height: 40};}};},
  addEventListener(type, handler, capture) {assert.equal(capture, true); listeners[type] = handler;},
};
const sandbox = {document, innerWidth: 1000, innerHeight: 800, clearTimeout(id) {if (id) cleared++;}, setTimeout(callback, delay) {assert.equal(delay, 2200); timeout = callback; return ++timerId;}};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync('static/manager/shared/manager-permissions.js', 'utf8'), sandbox);
const control = {dataset: {}, attrs: {}, disabled: true, classList: {toggle() {}}, matches: () => true, setAttribute(k, v) {this.attrs[k] = v;}, removeAttribute(k) {delete this.attrs[k];}};
sandbox.setManagerPermission(control, false, '无权编辑工作流');
assert.equal(control.disabled, false, 'button receives clicks for permission feedback');
assert.equal(control.attrs['aria-disabled'], 'true');
 function event(type, key) {return {type, key, clientX: 120, clientY: 180, target: {closest: () => control.dataset.managerPermission ? control : null}, preventDefault() {this.prevented = true;}, stopImmediatePropagation() {this.stopped = true;}};}
for (const type of ['click', 'pointerdown', 'keydown', 'drop', 'paste']) {
  const e = event(type, 'Enter'); listeners[type](e);
  assert.equal(e.prevented, true); assert.equal(e.stopped, true, `${type} cannot reach business handlers`);
}
assert.equal(toast.textContent, '无权编辑工作流');
assert.equal(toast.hidden, false);
assert.equal(toast.style.left, '120px');
assert.equal(toast.dataset.placement, 'above');
assert.equal(toast.style['--manager-permission-arrow-left'], '100px');
assert.ok(cleared > 0, 'repeated requests restart the timer');
sandbox.showManagerPermissionToast('异步权限反馈');
assert.equal(toast.style.left, '120px', 'permission feedback without an event reuses the recent pointer position');
const moved = event('pointermove'); moved.clientX = 160; moved.clientY = 180; listeners.pointermove(moved);
assert.equal(toast.hidden, true, 'moving away hides the permission toast immediately');
timeout(); assert.equal(toast.hidden, true);
const tab = event('keydown', 'Tab'); listeners.keydown(tab); assert.equal(tab.stopped, undefined, 'keyboard focus can leave a restricted region');
sandbox.setManagerPermission(control, true);
const allowed = event('click'); listeners.click(allowed); assert.equal(allowed.stopped, undefined, 'owner actions remain active');
assert.equal(control.attrs['aria-disabled'], undefined);
const source = managerCoreSource();
assert.match(source, /setManagerPermission\(button,allowed,hint\)/);
assert.match(source, /actions.querySelectorAll\('button'\).*setManagerPermission/);
assert.match(fs.readFileSync('static/manager/workflow/workflow.js','utf8'), /setManagerPermission\(control, editable/);
console.log('PASS shared permission toast, auto-hide, capture guards, keyboard exit and owner restoration');

(async () => {
  let shown, modalCalls = 0;
  const apiSandbox = {
    fetch: async () => ({status: 403, ok: false, json: async () => ({error: '无权操作其他用户创建的资源'})}),
    FormData: class {}, showManagerPermissionToast(message) {shown = message;},
    URL,
    location: {href: 'https://manager.test/jxai/manager'},
    managerAuthExpired: false, managerCurrentUser: {username: 'reader'},
    modal() {modalCalls++; return Promise.resolve();},
  };
  vm.createContext(apiSandbox);
  vm.runInContext(source.slice(source.indexOf('function prepareManagerReadPost'), source.indexOf('const escapeHtml')) + source.slice(source.indexOf('const uiAlert ='),source.indexOf('const uiConfirm =')) + '\nthis.testApi=api;this.testAlert=uiAlert;', apiSandbox);
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/workflows/1'), /无权/);
  assert.equal(shown, '无权操作其他用户创建的资源');
  shown = undefined;
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/login', {method:'POST'}), /无权/);
  assert.equal(shown, undefined, 'login rejection uses authentication feedback instead of resource permission feedback');
  apiSandbox.fetch = async () => ({status: 401, ok: false, json: async () => ({error: '用户名或密码错误'})});
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/login', {method:'POST'}), error => {
    assert.equal(error.message, '用户名或密码错误');
    assert.doesNotMatch(error.message, /请求：|HTTP 状态|manager\/login/);
    return true;
  });
  apiSandbox.fetch = async () => ({status: 400, ok: false, json: async () => ({error: '密码过于常见，请更换密码'})});
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/users', {method:'POST'}), error => {
    assert.equal(error.message, '密码过于常见，请更换密码');
    assert.doesNotMatch(error.message, /请求：|HTTP 状态|manager\/users/);
    return true;
  });
  shown = '无权操作其他用户创建的资源';
  await apiSandbox.testAlert(shown);
  assert.equal(modalCalls, 0, 'permission errors never open a modal');
  await apiSandbox.testAlert('普通业务错误');
  assert.equal(modalCalls, 1, 'unrelated errors retain their original feedback');
  apiSandbox.fetch = async () => {throw new TypeError('Failed to fetch');};
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/login', {method:'POST'}), error => {
    assert.equal(error.message, '无法连接服务器，请检查网络、服务状态后重试。');
    assert.doesNotMatch(error.message, /请求：|HTTP 状态|manager\/login|Failed to fetch/);
    return true;
  });
  await assert.rejects(apiSandbox.testApi('/jxai/apijson/manager/workflows/1', {method: 'POST'}), error => {
    assert.equal(error.message, '无法连接服务器，请检查网络、服务状态后重试。');
    assert.doesNotMatch(error.message, /请求：|HTTP 状态|manager\/workflows|Failed to fetch|Network/);
    return true;
  });
  const summaryStart = source.indexOf('function dataActionSuccessMessage(');
  const summaryEnd = source.indexOf('\nasync function finishDataAction', summaryStart);
  vm.runInContext(source.slice(summaryStart, summaryEnd) + '\nthis.testSuccessMessage=dataActionSuccessMessage;', apiSandbox);
  const successMessage = apiSandbox.testSuccessMessage({selected_rows: 12, written_rows: 10, failed_rows: 0}, 'dataIntegration');
  assert.match(successMessage, /数据集成执行成功/);
  assert.match(successMessage, /读取行数：12/);
  assert.match(successMessage, /写入行数：10/);
  assert.match(successMessage, /失败行数：0/);
  console.log('PASS server 403 and permission alerts use the shared toast');
})().catch(error => {console.error(error);process.exitCode = 1;});
