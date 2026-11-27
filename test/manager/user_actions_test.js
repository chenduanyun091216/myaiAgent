const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const managerCore = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const managerCoreBase = fs.readFileSync('static/manager/manager-core-base.js', 'utf8');
const actionsPath = 'static/manager/users/actions.js';
const actionSource = fs.existsSync(actionsPath)
  ? fs.readFileSync(actionsPath, 'utf8')
  : managerCore;
const appConfigSource = fs.readFileSync('static/manager/app-config.js', 'utf8');
const actionLines = actionSource.split('\n').filter(line =>
  line.startsWith('async function userAction(')
  || line.startsWith('async function resetUserPassword(')
  || line.startsWith('async function editUser(')
  || line.startsWith('async function createManagerUser(')
  || line.startsWith('async function deleteManagerUser('),
);
assert.equal(actionLines.length, 5, 'user-management action entry points remain in the user-actions module');
assert.doesNotMatch(managerCore, /async function loadUsers\(/, 'user listing is not defined in the main controller');
assert.doesNotMatch(managerCore, /async function userAction\(/, 'user actions are not defined in the main controller');
assert.doesNotMatch(appConfigSource, /async function loadUsers\(/, 'application config does not duplicate user listing');
assert.match(managerCoreBase, /function managerReportValidity\(form\)/, 'manager forms use localized browser validation');

async function verifyUserAction() {
  const calls = [];
  const alerts = [];
  let refreshes = 0;
  const context = {
    api: async (...args) => { calls.push(args); },
    loadUsers: () => { refreshes += 1; },
    uiAlert: message => alerts.push(message),
    uiConfirm: async () => true,
    encodeURIComponent,
  };
  vm.createContext(context);
  vm.runInContext(actionLines.find(line => line.startsWith('async function userAction(')), context);
  await context.userAction('alice/example', 'disable');
  assert.equal(calls[0][0], '/jxai/apijson/manager/users/alice%2Fexample/disable');
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0][1])), {method: 'POST'});
  assert.equal(refreshes, 1);
  context.api = async () => { throw new Error('permission denied'); };
  await context.userAction('alice', 'approve');
  assert.deepEqual(alerts, ['permission denied']);
  assert.equal(refreshes, 1);
  context.api = async (...args) => { calls.push(args); };
  await context.userAction('alice', 'promote-admin');
  assert.equal(calls[1][0], '/jxai/apijson/manager/users/alice/promote-admin');
  assert.equal(refreshes, 2);
  context.uiConfirm = async () => false;
  await context.userAction('bob', 'promote-admin');
  assert.equal(calls.length, 2, 'canceling an admin promotion does not call the API');
}

function passwordHarness(currentUser, values) {
  const calls = [];
  const alerts = [];
  let createdForm;
  const actions = {};
  const active = { focus() {} };
  const form = {
    className: '',
    innerHTML: '',
    reportValidity: () => true,
    querySelector: () => active,
    remove() {},
  };
  const card = {
    querySelector: selector => selector === '.modal-actions' ? actions : null,
    insertBefore(node) { createdForm = node; },
  };
  const classList = { add() {}, remove() {} };
  const elements = {
    modal: { classList, querySelector: () => card },
    modalMessage: { textContent: '' },
    modalInput: { classList },
    modalTitle: { textContent: '' },
    modalCancel: { classList, onclick: null },
    modalOk: { classList, onclick: null, disabled: false, textContent: '' },
  };
  function FormDataMock() { return Object.entries(values)[Symbol.iterator](); }
  const context = {
    managerCurrentUser: currentUser,
    document: { createElement: () => form },
    FormData: FormDataMock,
    $: id => elements[id],
    encryptManagerCredentials: async (...args) => `encrypted:${args.join('|')}`,
    api: async (path, options) => { calls.push({path, options}); return {success: true}; },
    uiAlert: async message => { alerts.push(message); },
    openUserDialog: () => {},
    closeUserDialog: (backdrop, cleanup) => { cleanup?.(); return Promise.resolve(); },
  };
  vm.createContext(context);
  vm.runInContext(actionLines.find(line => line.startsWith('async function resetUserPassword(')), context);
  return { context, calls, alerts, elements, form, get createdForm() { return createdForm; } };
}

async function verifyPasswordRules() {
  const ownAdmin = passwordHarness(
    {username: 'admin', is_admin: true},
    {current_password: 'old-pass', password: 'new-pass', password_confirm: 'new-pass'},
  );
  await ownAdmin.context.resetUserPassword('admin');
  assert.match(ownAdmin.form.innerHTML, /name="current_password"/);
  await ownAdmin.elements.modalOk.onclick();
  assert.equal(ownAdmin.calls[0].path, '/jxai/apijson/manager/users/admin');
  assert.deepEqual(JSON.parse(ownAdmin.calls[0].options.body), {
    credentials: 'encrypted:admin|new-pass|new-pass',
    current_credentials: 'encrypted:admin|old-pass',
  });

  const otherAdmin = passwordHarness(
    {username: 'admin', is_admin: true},
    {password: 'new-pass', password_confirm: 'new-pass'},
  );
  await otherAdmin.context.resetUserPassword('alice');
  assert.doesNotMatch(otherAdmin.form.innerHTML, /current_password/);
  await otherAdmin.elements.modalOk.onclick();
  assert.deepEqual(JSON.parse(otherAdmin.calls[0].options.body), {
    credentials: 'encrypted:alice|new-pass|new-pass',
  });

  const ordinaryUser = passwordHarness(
    {username: 'alice', is_admin: false},
    {current_password: 'old-pass', password: 'new-pass', password_confirm: 'new-pass'},
  );
  await ordinaryUser.context.resetUserPassword('alice');
  assert.match(ordinaryUser.form.innerHTML, /name="current_password"/);
  await ordinaryUser.elements.modalOk.onclick();
  assert.equal(ordinaryUser.calls.length, 1);

  const mismatch = passwordHarness(
    {username: 'alice', is_admin: false},
    {current_password: 'old-pass', password: 'new-pass', password_confirm: 'different'},
  );
  await mismatch.context.resetUserPassword('alice');
  await mismatch.elements.modalOk.onclick();
  assert.equal(mismatch.calls.length, 0);
  assert.equal(mismatch.elements.modalMessage.textContent, '两次新密码不一致');
}

Promise.all([verifyPasswordRules(), verifyUserAction()]).then(() => console.log('PASS user action and password rules')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
