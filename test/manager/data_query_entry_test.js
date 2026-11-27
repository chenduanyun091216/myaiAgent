const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/data-management/strategies.js', 'utf8');
const form = {};
const input = {value: '', focus() {}};
const errorMessage = {};
const verify = {};
const cancel = {};
const toggle = {setAttribute() {}};
const dialog = {
  open: false,
  showModal() { this.open = true; },
  close() { if (this.open) { this.open = false; this.onclose(); } },
};
const nodes = {
  dataQueryEntryDialog: dialog, dataQueryEntryForm: form, dataQueryEntryPassword: input,
  dataQueryEntryError: errorMessage, dataQueryEntryVerify: verify, dataQueryEntryCancel: cancel,
  toggleDataQueryPassword: toggle,
  'view-data-distribution': {classList: {contains: () => true}},
};
const activated = [];
let verified = false;
let allowed = false;
let response;
let requests = 0;
const context = {
  $: id => nodes[id],
  managerCurrentUser: {username: 'alice'},
  managerAuthExpired: false,
  managerCanAccessPermission: permission => allowed && permission === 'data-distribution:query',
  activateDataManagementTab: tab => activated.push(tab),
  encryptManagerCredentials(username, password) {
    assert.equal(username, 'alice');
    assert.equal(password, 'test-only');
    return {key: 'test-encrypted'};
  },
  api(url, options) {
    assert.equal(url, '/jxai/apijson/manager/data-query/verify-password');
    if (options.body === '{}') return Promise.resolve({success: true, verified});
    requests += 1;
    assert.deepEqual(JSON.parse(options.body), {credentials: {key: 'test-encrypted'}});
    return response();
  },
};
vm.runInNewContext(source.slice(source.indexOf('let dataQueryEntryRequest'), source.indexOf('function activateDataManagementTab')), context);
const open = () => context.switchDataManagementTab('query');
const submit = () => form.onsubmit({preventDefault() {}});
const typePassword = () => {
  const event = {inputType: 'insertText', isTrusted: true, preventDefault() { assert.fail('typing was blocked'); }};
  input.onbeforeinput(event);
  input.value = 'test-only';
  input.oninput(event);
};

(async () => {
  await open();
  assert.equal(dialog.open, false);
  allowed = true;
  await open();
  assert.equal(dialog.open, true);
  cancel.onclick();
  assert.equal(requests, 0);
  assert.deepEqual(activated, []);
  await open();
  input.value = 'saved-password';
  await submit();
  assert.equal(requests, 0);
  assert.equal(errorMessage.textContent, '请手工输入当前账号密码');
  toggle.onclick();
  assert.equal(input.type, 'text');
  toggle.onclick();
  assert.equal(input.type, 'password');
  response = async () => { throw new Error('密码错误'); };
  typePassword();
  await submit();
  assert.equal(errorMessage.textContent, '密码错误');
  assert.equal(input.value, '');
  assert.deepEqual(activated, []);
  response = async () => ({success: true});
  typePassword();
  await submit();
  assert.deepEqual(activated, ['query']);
  assert.equal(dialog.open, false);
  await open();
  let resolve;
  response = () => new Promise(done => { resolve = done; });
  typePassword();
  const pending = submit();
  await Promise.resolve();
  context.switchDataManagementTab('scheduler');
  resolve({success: true});
  await pending;
  assert.deepEqual(activated, ['query', 'scheduler']);
  verified = true;
  await open();
  assert.equal(dialog.open, false);
  assert.deepEqual(activated, ['query', 'scheduler', 'query']);
  verified = false;
  await open();
  assert.equal(dialog.open, true);
  console.log('PASS data query password, cancellation, retry, and stale response');
})().catch(error => { console.error(error); process.exitCode = 1; });
