const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/session-bootstrap.js', 'utf8');
const scriptTags = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const checkLoginStart = source.indexOf('async function checkLogin()');
assert.ok(checkLoginStart > 0, 'the session check follows the shell renderer');
assert.match(source, /\$\('dashboardV2WelcomeName'\)\.textContent=displayName/);
assert.doesNotMatch(source, /\$\('welcomeName'\)/, 'shell startup does not target the removed classic workbench name');
assert.doesNotMatch(source.slice(0, checkLoginStart), /moveUsagePanel/, 'shell startup does not call the removed classic dashboard helper');
assert.match(source.slice(0, checkLoginStart), /initialView=managerInitialRoleView\(managerViewFromUrl\(\),user\);if\(initialView\)switchView\(initialView,false\)/);
assert.ok(scriptTags.indexOf('manager-core.js') < scriptTags.indexOf('session-bootstrap.js'), 'session bootstrap loads after shared Manager globals');
assert.ok(scriptTags.indexOf('button-icons.js') < scriptTags.indexOf('session-bootstrap.js'), 'login starts after Manager page modules have initialized');
assert.match(scriptTags, /session-bootstrap\.js\?v=[^"\s]*auth-transition-07/, 'login bootstrap uses the updated cache version');
assert.ok(source.trimEnd().endsWith('checkLogin();'), 'the current-session check starts after the handlers are registered');

async function verifyShellInitialization() {
  const elements = new Map();
  const calls = [];
  const getElement = id => {
    if (!elements.has(id)) elements.set(id, {
      checked: false,
      classList: {add(...args) { calls.push(['add-class', id, ...args]); }, remove(...args) { calls.push(['remove-class', id, ...args]); }, toggle(...args) { calls.push(['toggle-class', id, ...args]); }},
      style: {},
    });
    return elements.get(id);
  };
  const context = {
    managerDisplayUsers: [],
    managerVisitedViews: new Set(),
    managerDatabaseWorkbenchOpen: true,
    managerDatabaseWorkbenchReturnView: 'common-tools',
    managerCurrentUser: null,
    managerThemeStorage: 'theme',
    managerLayoutStorage: 'layout',
    managerCompactStorage: 'compact',
    managerNavCollapsedStorage: 'collapsed',
    api: async () => ({users: []}),
    window: {resetPersonalFavorites() {}, initWiChat() {}},
    $: getElement,
    localStorage: {getItem: () => null},
    resetManagerNavGroupState() {},
    applyManagerRoleMenus() {},
    managerHasFullMenuAccess: user => Boolean(user?.is_admin),
    managerInitialRoleView: initialView => initialView,
    applyManagerTheme() {},
    applyManagerLayout() {},
    stopRuntimeLogsAutoRefresh() {},
    renderManagerAccount() {},
    managerViewFromUrl: () => 'dashboard',
    switchView: (...args) => calls.push(['switch-view', ...args]),
    applyManagerNavCollapsed: value => calls.push(['nav-collapsed', value]),
  };
  vm.runInNewContext(source.slice(0, checkLoginStart), context);
  await context.showShell({username: 'tester', full_name: 'Test User', is_admin: true});
  assert.equal(getElement('dashboardV2WelcomeName').textContent, 'Test User');
  assert.ok(calls.some(call => call[0] === 'switch-view' && call[1] === 'dashboard'));
  assert.equal(context.managerDatabaseWorkbenchOpen, false, 'a new user session does not inherit the previous workbench state');
  assert.equal(context.managerDatabaseWorkbenchReturnView, 'data-distribution', 'a new user session starts with the Data Management return route');
}

async function verifyAuthTransition() {
  const calls = [];
  const releases = [];
  let reduced = false;
  const target = intro => ({
    classList: {contains: () => intro},
    animate(frames, options) {
      calls.push({intro, frames, options});
      return {finished: new Promise(resolve => releases.push(resolve)), cancel() { calls.push('cancel'); }};
    },
  });
  const surface = {id: 'loginView', animate() {}, querySelectorAll: () => [target(true), target(false)]};
  const window = {innerWidth: 1200, matchMedia: () => ({matches: reduced})};
  vm.runInNewContext(source.slice(0, source.indexOf('async function showShell')), {window});
  let finished = false;
  const exiting = window.animateManagerAuthTransition(surface, false).then(() => { finished = true; });
  assert.ok(calls[0].frames[1].translate.startsWith('-'), 'intro exits to the left');
  assert.ok(!calls[1].frames[1].translate.startsWith('-'), 'login form exits to the right');
  releases[0]();
  await Promise.resolve();
  assert.equal(finished, false, 'the page cannot switch while either side is still moving');
  releases[1]();
  await exiting;
  assert.equal(finished, true);
  assert.equal(calls.filter(call => call === 'cancel').length, 2, 'finished animations release their styles for the next login');
  reduced = true;
  const before = calls.length;
  await window.animateManagerAuthTransition(surface, false);
  assert.equal(calls.length, before, 'reduced motion switches without animations');
  reduced = false;
  const shell = {id: 'shell', animate() { throw new Error('shell entry must use the shared menu animation'); }};
  let entered;
  window.fadeManagerView = surface => { entered = surface; };
  await window.animateManagerAuthTransition(shell, true);
  assert.equal(entered, shell, 'shell entry reuses the menu transition without stacking another animation');
  const content = {};
  const sidebar = {...target(false), getBoundingClientRect: () => ({right: 278})};
  shell.dataset = {layout: 'rail'};
  shell.querySelector = selector => selector === ':scope > .sidebar' ? sidebar : content;
  const railEntry = window.animateManagerAuthTransition(shell, true);
  assert.equal(entered, content, 'desktop rail entry scales the right content only');
  const slide = calls.at(-1);
  assert.equal(slide.frames[0].translate, '-278px 0px', 'the sidebar starts beyond the left edge');
  assert.equal(slide.frames.length, 3, 'the sidebar overshoots once before settling');
  assert.equal(slide.frames[1].translate, '10px 0px', 'the rebound stays visible at either sidebar width');
  assert.equal(slide.frames.at(-1).translate, '0px 0px');
  releases.at(-1)();
  await railEntry;
  assert.equal(calls.at(-1), 'cancel', 'the sidebar animation releases its styles on arrival');
  shell.dataset.layout = 'topbar';
  await window.animateManagerAuthTransition(shell, true);
  assert.equal(entered, shell, 'top navigation retains the shared shell entry');
  await window.animateManagerAuthTransition({id: 'shell', classList: {contains: () => false}, animate() { throw new Error('animation unavailable'); }}, false);
}

async function verifyRestoredSessionTransition() {
  const login = {dataset: {}};
  const form = {inert: false};
  const status = {textContent: ''};
  const username = {value: '', placeholder: ''};
  const password = {value: '', placeholder: ''};
  const button = {dataset: {}, getBoundingClientRect() {}, setAttribute() {}, removeAttribute() {}};
  const timers = [];
  const paths = [];
  let now = 0;
  let releaseExit;
  let shown = false;
  const context = {
    document: {documentElement: {dataset: {}}},
    $: id => ({loginView: login, loginForm: form, loginSubmit: button, loginSessionStatus: status, loginUsername: username, loginPassword: password})[id] || {},
    performance: {now: () => now},
    setTimeout: (resolve, delay) => timers.push({resolve, delay}),
    managerAuthExpired: false,
    window: {
      JxaiResponseCrypto: {loadSessionKey: async () => true, clearKey() {}},
      animateManagerAuthTransition(surface, entering) {
        assert.equal(surface, login, 'refresh animates the login surface');
        assert.equal(entering, false, 'refresh replays the login exit');
        return new Promise(resolve => { releaseExit = resolve; });
      },
    },
    api: async path => { paths.push(path); return {user: {username: 'restored'}}; },
    showShell: async () => { shown = true; },
  };
  vm.createContext(context);
  vm.runInContext(source.slice(checkLoginStart, source.indexOf("$('loginForm').addEventListener")), context);
  const pending = context.checkLogin();
  assert.equal(form.inert, true, 'the displayed inputs cannot be edited while the session is checked');
  assert.equal(username.placeholder, '正在检查登录状态…');
  assert.equal(password.placeholder, '••••••••');
  assert.equal(status.textContent, '正在检查登录状态…');
  assert.equal(button.dataset.state, 'loading', 'refresh starts the same button animation');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(username.value, 'restored', 'the username field shows the account confirmed by the server');
  assert.equal(password.placeholder, '••••••••', 'the password field shows a display-only mask');
  assert.equal(password.value, '', 'session restoration never populates the password');
  assert.equal(timers[0].delay, 1000);
  now += 1000;
  timers.shift().resolve();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(button.dataset.state, 'success', 'a valid restored session draws the checkmark');
  assert.equal(releaseExit, undefined, 'the checkmark finishes before the login surface exits');
  assert.equal(timers[0].delay, 300);
  timers.shift().resolve();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(shown, false, 'valid cookies still wait for the login exit animation');
  releaseExit();
  await pending;
  assert.equal(shown, true, 'the restored session opens after the animation without another login request');
  assert.deepEqual(paths, ['/jxai/apijson/manager/me']);
  assert.equal(button.dataset.state, undefined);
  assert.equal(form.inert, false);
  assert.equal(username.value, '');
  assert.equal(username.placeholder, '');
  assert.equal(password.placeholder, '');
  assert.equal(status.textContent, '', 'the account is cleared from the login surface after restoration');
}

async function main() {
  await verifyRestoredSessionTransition();
  await verifyAuthTransition();
  await verifyShellInitialization();
  const elements = new Map();
  const calls = [];
  const shown = [];
  const handler = {};
  const cryptoCalls = [];
  let passwordExpired = false;
  let sessionKeyReady = false;
  let now = 0;
  const timers = [];
  const sessionCrypto = {
    async loadSessionKey(_nativeFetch, refresh) { cryptoCalls.push({ action: 'load', refresh }); return sessionKeyReady; },
    clearKey() { cryptoCalls.push('clear'); },
  };
  let rejectLogin = false;
  let confirmLogout = false;
  const getElement = id => {
    if (!elements.has(id)) elements.set(id, { value: '', textContent: '', dataset: {}, getBoundingClientRect() {}, addEventListener(type, callback) { handler[id] = callback; }, setAttribute(name, value) { this[name] = value; }, removeAttribute(name) { delete this[name]; } });
    return elements.get(id);
  };
  getElement('loginUsername').value = 'admin';
  getElement('loginPassword').value = 'Secret123';
  const activeRun = { aborted: false, controller: { abort() { activeRun.aborted = true; } } };
  const context = {
    $: getElement,
    performance: { now: () => now },
    setTimeout: (resolve, delay) => timers.push({resolve, delay}),
    document: {documentElement: {dataset: {managerBooting: 'true'}}},
    api: async (path, options) => {
      calls.push({ path, options });
      if (path.endsWith('/me')) return { user: { username: 'restored' } };
      if (path.endsWith('/login')) { if (rejectLogin) throw new Error('用户名或密码错误'); return { user: { username: 'logged-in', password_expired: passwordExpired } }; }
      if (path.endsWith('/register')) return {};
      return {};
    },
    encryptManagerCredentials: async (...values) => `encrypted:${values.join('|')}`,
    FormData: class { constructor(form) { return new Map(Object.entries(form.values)); } },
    managerAuthFormSwitching: false,
    showShell: async user => shown.push(user.username),
    showRequiredPasswordChange: () => shown.push('password-change'),
    showLogin: () => shown.push('login-form'),
    showRegister: () => shown.push('register-form'),
    transitionManagerAuthForm: async register => shown.push(register ? 'register-form' : 'login-form'),
    showDuplicateUsernameAlert: async () => shown.push('duplicate'),
    stopRuntimeLogsAutoRefresh() {},
    modal: async (title, message, options) => {
      shown.push(`modal:${title}:${message}`);
      if (options?.confirm) {
        assert.equal(options.danger, true);
        assert.equal(options.okLabel, '确认退出');
        return confirmLogout;
      }
    },
    managerAuthExpired: true,
    managerCurrentUser: { username: 'logged-in' },
    managerChat: { activeRuns: new Map([['active', activeRun]]), userCode: 'user-code', sessions: [{}], currentId: 'session-id' },
    window: { pauseWiChatPolling() { shown.push('pause-polling'); }, WiChatAuthExpired() { shown.push('expired'); }, JxaiResponseCrypto: sessionCrypto },
  };
  vm.runInNewContext(source.slice(checkLoginStart), context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(context.document.documentElement.dataset.managerBooting, undefined, 'startup releases the prepared login surface before restoring the session');
  assert.deepEqual(shown, ['login-form'], 'startup without a session shows the login form');
  assert.equal(getElement('loginForm').inert, false, 'a missing session makes the credential fields available');
  assert.equal(getElement('loginPassword').placeholder, '', 'a missing session removes the display-only mask');
  assert.equal(getElement('loginSessionStatus').textContent, '', 'a missing session leaves no stale identity');
  assert.equal(calls.length, 0, 'startup without a session does not fetch user details');
  assert.equal(cryptoCalls[0].action, 'load', 'page reload restores the session API key before checking the user');
  assert.equal(cryptoCalls[0].refresh, undefined, 'page reload reuses the session key lookup');

  const submitLogin = () => handler.loginForm({ preventDefault() {}, target: getElement('loginForm') });
  const submitButton = getElement('loginSubmit');
  assert.equal(submitButton.dataset.state, undefined, 'a missing session restores the idle button');
  assert.equal(timers.length, 0);
  sessionKeyReady = true;
  const pending = submitLogin();
  assert.equal(submitButton.dataset.state, 'loading', 'click immediately starts loading');
  await submitLogin();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.filter(call => call.path.endsWith('/login')).length, 1, 'another submit cannot start a second request');
  assert.equal(timers[0].delay, 1000, 'fast authentication waits until one second after submission');
  assert.equal(submitButton.dataset.state, 'loading');
  now += 1000;
  timers.shift().resolve();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(submitButton.dataset.state, 'success');
  assert.deepEqual(shown, ['login-form'], 'the shell waits for the checkmark');
  timers.shift().resolve();
  await pending;
  assert.equal(submitButton.dataset.state, undefined);
  const login = calls.find(call => call.path.endsWith('/login'));
  assert.equal(login.options.method, 'POST');
  assert.deepEqual(JSON.parse(login.options.body), { credentials: 'encrypted:admin|Secret123' });
  assert.equal(context.managerAuthExpired, false);
  assert.equal(shown.at(-1), 'logged-in');
  assert.equal(cryptoCalls[1].action, 'load', 'successful login loads the session API key before opening the shell');
  assert.equal(cryptoCalls[1].refresh, true, 'successful login bypasses an older unauthenticated key lookup');

  rejectLogin = true;
  context.managerAuthExpired = true;
  await submitLogin();
  assert.equal(submitButton.dataset.state, undefined, 'rejected credentials restore the button');
  assert.equal(timers.length, 0, 'failed login skips the success timing');
  assert.equal(getElement('loginMessage').textContent, '', 'login errors are not rendered inline');
  assert.equal(shown.at(-1), 'modal:登录失败:用户名或密码错误', 'login errors use a modal even when the session has expired');

  rejectLogin = false;
  sessionKeyReady = false;
  await submitLogin();
  assert.match(shown.at(-1), /^modal:登录失败:.*会话加密初始化失败/);
  assert.equal(submitButton.dataset.state, undefined);
  assert.equal(timers.length, 0, 'session key failure skips the success timing');

  sessionKeyReady = true;
  passwordExpired = true;
  const expired = submitLogin();
  now += 1200;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(submitButton.dataset.state, 'success', 'slow authentication shows success as soon as it is confirmed');
  timers.shift().resolve();
  await expired;
  assert.equal(shown.at(-1), 'password-change', 'expired passwords still route to the password form');

  getElement('toggleLoginPassword').onclick();
  assert.equal(getElement('loginPassword').type, 'text');
  getElement('toggleLoginPassword').onclick();
  assert.equal(getElement('loginPassword').type, 'password');

  const registerForm = getElement('registerForm');
  registerForm.values = { username: 'new-user', password: 'NewSecret123', full_name: 'New User', role: 'user' };
  registerForm.reset = () => { registerForm.wasReset = true; };
  await handler.registerForm({ preventDefault() {}, target: registerForm });
  const registration = calls.find(call => call.path.endsWith('/register'));
  assert.equal(registration.options.method, 'POST');
  assert.deepEqual(JSON.parse(registration.options.body), {
    credentials: 'encrypted:new-user|NewSecret123', full_name: 'New User', role: 'user',
  });
  assert.equal(registerForm.wasReset, true);
  assert.equal(getElement('loginMessage').textContent, '注册成功，请等待管理员审批');

  await getElement('logoutBtn').onclick();
  assert.equal(calls.some(call => call.path.endsWith('/logout')), false, 'cancelled logout does not call the logout API');
  assert.equal(shown.at(-1), 'modal:请确认:确定退出登录吗？');
  confirmLogout = true;
  await getElement('logoutBtn').onclick();
  assert.equal(calls.at(-1).path, '/jxai/apijson/manager/logout');
  assert.equal(calls.at(-1).options.method, 'POST');
  assert.equal(activeRun.aborted, true);
  assert.equal(context.managerChat.activeRuns.size, 0);
  assert.equal(context.managerChat.userCode, '');
  assert.equal(context.managerChat.sessions.length, 0);
  assert.equal(context.managerChat.currentId, '');
  assert.equal(context.managerCurrentUser, null);
  assert.equal(cryptoCalls.at(-1), 'clear', 'logout clears the browser session API key');
  assert.ok(shown.includes('pause-polling'));
  assert.ok(shown.includes('expired'));
  assert.equal(shown.at(-1), 'login-form');
  console.log('PASS Manager session bootstrap, encrypted credentials, registration, and logout cleanup');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
