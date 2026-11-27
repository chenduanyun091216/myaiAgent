const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/password-expiry.js', 'utf8');
const elements = new Map();
const calls = [];
const shown = [];
const get = id => {
  if (!elements.has(id)) elements.set(id, {
    style: {}, textContent: '', disabled: false,
    classList: {add(value) { calls.push(['hide', id, value]); }, remove(value) { calls.push(['show', id, value]); }},
    reset() { calls.push(['reset', id]); },
    querySelector(selector) { return selector === 'button[type="submit"]' ? this.button : {focus() {}}; },
    addEventListener(_event, callback) { this.submit = callback; },
  });
  return elements.get(id);
};
const form = get('requiredPasswordForm');
form.button = {disabled: false};
form.values = {current_password: 'Old!River82', password: 'New!River82', password_confirm: 'New!River82'};
const context = {
  $: get, managerCurrentUser: null, window: {JxaiResponseCrypto: {clearKey() {}}},
  FormData: class { constructor(value) { return new Map(Object.entries(value.values)); } },
  encryptManagerCredentials: async (...values) => values.join('|'),
  api: async (path, options) => {
    calls.push(['api', path, options]);
    return path.endsWith('/me') ? {user: {username: 'alice', password_expired: false}} : {};
  },
  showShell: async user => shown.push(user.username),
  showLogin() {},
  modal: async (_title, message) => { calls.push(['warning', message]); return false; },
  encodeURIComponent,
};
vm.createContext(context);
vm.runInContext(source, context);

(async () => {
  context.showRequiredPasswordChange({username: 'alice'});
  assert.ok(calls.some(call => call[0] === 'show' && call[1] === 'passwordChangeView'));
  await form.submit({preventDefault() {}, currentTarget: form});
  assert.equal(calls.find(call => call[0] === 'api')[1], '/jxai/apijson/manager/users/alice');
  assert.deepEqual(shown, ['alice']);
  await context.maybeWarnPasswordExpiry({password_days_remaining: 7});
  assert.ok(calls.some(call => call[0] === 'warning' && call[1].includes('7天')));
  context.modal = async () => true;
  context.resetUserPassword = username => shown.push(`change:${username}`);
  await context.maybeWarnPasswordExpiry({username: 'alice', password_days_remaining: 1});
  assert.equal(shown.at(-1), 'change:alice');
  console.log('PASS forced password change and expiry warning');
})().catch(error => { console.error(error); process.exitCode = 1; });
