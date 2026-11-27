const assert = require('node:assert/strict');
const fs = require('node:fs');
const managerCoreSource = require('./manager_core_source');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/shared/manager-session.js', 'utf8');
const scripts = managerCoreSource();
const managerPage = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.match(managerPage, /manager-session\.js\?v=20261015-01/, 'session wrapper uses the updated cache version');
const handler = scripts.slice(scripts.indexOf('let managerAuthDialog=null;'), scripts.indexOf('function showRegister()'));
const flush = () => new Promise(resolve => setImmediate(resolve));

for (const address of ['/jxai/manager?view=files', '/jxai/manager?view=workflow#node-1', '/jxai/manager?view=runtime-logs&runtime_logs_auto=1']) {
  let url = new URL(address, 'http://localhost');
  let replacements = 0;
  const context = {
    window: {},
    $: () => ({style: {}, classList: {add() {}, remove() {}}}),
    applyManagerAuthTheme() {}, randomizeLoginBackground() {},
    history: {replaceState(_state, _title, target) { url = new URL(target, url); replacements++; }},
  };
  vm.runInNewContext(scripts.match(/function showLogin\(\) \{[^\n]+\}/)[0], context);
  context.showLogin();
  assert.equal(url.href, 'http://localhost/jxai/manager', 'returning to login removes menu, hash and automatic-log parameters');
  assert.equal(replacements, 1, 'the login URL replaces the current history entry');
}

function setup(responder) {
  const calls = [], dialogs = [];
  let logins = 0, pauses = 0, cleared = 0;
  const context = {
    $: () => ({classList: {add() {}}}), URL, Request, Headers, location: {href: 'http://localhost/jxai/manager', origin: 'http://localhost'},
    managerAuthExpired: false, managerCurrentUser: {username: 'alice'},
    managerChat: {activeRuns: new Map(), userCode: 'alice', sessions: [1], currentId: '1'},
    fetch: async (url, options) => {calls.push({url: String(url), options}); return responder(String(url), options);},
    pauseWiChatPolling() {pauses++;}, WiChatAuthExpired() {cleared++;}, showLogin() {logins++;},
    document: {
      createElement() {
        const button = {focus() {}}, message = {textContent: ''};
        const node = {style: {}, button, message, remove() {this.removed = true;}, querySelector(selector) {return selector === 'p' ? message : button;}};
        return node;
      },
      body: {appendChild(node) {dialogs.push(node);}},
    },
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(source, context);
  vm.runInContext(handler, context);
  return {context, calls, dialogs, counts: () => ({logins, pauses, cleared})};
}
const response = (status, body) => new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}});

(async () => {
  const active = setup(() => response(200, {}));
  await active.context.fetch('/jxai/apijson/manager/users');
  assert.equal(active.calls[0].options.headers.get('X-Manager-Activity'), '1');
  await active.context.fetch('/jxai/apijson/manager/wichat/conversations', {headers: {'X-Manager-Activity': '0'}});
  assert.equal(active.calls[1].options.headers.get('X-Manager-Activity'), '0');
  await active.context.fetch('/jxai/apijson/manager/login');
  assert.equal(active.calls[2].options.headers, undefined);
  await active.context.fetch('https://other.example/api');
  assert.equal(active.calls[3].options.headers, undefined);

  for (const code of ['MANAGER_SESSION_EXPIRED', 'MANAGER_SESSION_REQUIRED']) {
    const expired = setup(() => response(401, {error_code: code}));
    void expired.context.fetch('/jxai/apijson/manager/users');
    for (let i = 0; i < 20 && !expired.counts().logins; i++) await flush();
    assert.equal(expired.dialogs.length, 0, 'expired or missing sessions return to login without a confirmation prompt');
    assert.equal(expired.counts().logins, 1);
    assert.equal(expired.counts().cleared, 1);
    assert.equal(expired.counts().pauses, 1);
  }

  const confirmedExpired = setup(url => url.endsWith('/session-status')
    ? response(401, {error_code: 'MANAGER_SESSION_EXPIRED'})
    : response(401, {error: '未登录'}));
  void confirmedExpired.context.fetch('/jxai/apijson/manager/wichat/sync');
  for (let i = 0; i < 20 && !confirmedExpired.counts().logins; i++) await flush();
  assert.equal(confirmedExpired.calls.length, 2, 'an unclassified WiChat 401 is checked against the current session');
  assert.equal(confirmedExpired.dialogs.length, 0, 'a confirmed expired WiChat session returns to login immediately');
  assert.equal(confirmedExpired.counts().logins, 1);

  for (const code of ['MANAGER_SESSION_REPLACED', 'MANAGER_ACCOUNT_UNAVAILABLE', 'MANAGER_SESSION_INVALID']) {
    const failed = setup(() => response(401, {error_code: code}));
    void failed.context.fetch('/jxai/apijson/manager/users');
    void failed.context.fetch('/jxai/apijson/session/chat');
    for (let i = 0; i < 20 && !failed.dialogs.length; i++) await flush();
    assert.equal(failed.dialogs.length, 1, 'concurrent authentication failures open one dialog');
    assert.equal(failed.counts().logins, 0, 'retain current page until confirmation');
    assert.equal(failed.counts().cleared, 0, 'retain chat view until confirmation');
    assert.equal(failed.counts().pauses, 1, 'pause polling while the dialog is open');
    assert.match(failed.dialogs[0].message.textContent, code === 'MANAGER_SESSION_REPLACED' ? /其他地方登录/ : code === 'MANAGER_ACCOUNT_UNAVAILABLE' ? /账号/ : code === 'MANAGER_SESSION_INVALID' ? /无效/ : /过期/);
    let prevented = false;
    failed.dialogs[0].onkeydown({key: 'Escape', preventDefault() {prevented = true;}});
    assert.equal(prevented, true);
    assert.equal(failed.counts().logins, 0);
    failed.dialogs[0].button.onclick();
    await flush();
    assert.equal(failed.counts().logins, 1);
    assert.equal(failed.counts().cleared, 1);
  }

  for (const status of [200, 500]) {
    const unknown = setup(url => url.endsWith('/session-status') ? response(status, {}) : response(401, {error: 'upstream key rejected'}));
    const result = await unknown.context.fetch('/jxai/apijson/example');
    assert.equal(result.status, 401);
    assert.equal(unknown.dialogs.length, 0, 'unrelated 401 / failed status check do not log out');
    assert.equal(unknown.calls.length, 2);
    assert.equal(unknown.calls[1].options.headers['Content-Type'], 'application/json', 'status check sends JSON');
    assert.equal(unknown.calls[1].options.headers['X-Manager-Activity'], undefined, 'status check never renews');
    assert.equal(unknown.calls[1].options.method, 'POST');
    assert.equal(unknown.calls[1].options.body, '{}');
  }
  const offline = setup(url => {if (url.endsWith('/session-status')) throw new Error('offline');return response(401, {});});
  assert.equal((await offline.context.fetch('/jxai/apijson/example')).status, 401);
  assert.equal(offline.dialogs.length, 0);

  let authenticated = false;
  const firstVisit = setup(url => {
    if (url.endsWith('/session-crypto-key')) return authenticated ? response(200, {authenticated: true, key: '0123456789abcdef'}) : response(401, {error_code: 'MANAGER_SESSION_REQUIRED'});
    if (url.endsWith('/login')) { authenticated = true; return response(200, {}); }
    return response(401, {error_code: 'MANAGER_SESSION_REQUIRED'});
  });
  firstVisit.context.managerCurrentUser = null;
  const initialKeyResponse = await Promise.race([
    firstVisit.context.fetch('/jxai/apijson/manager/session-crypto-key'),
    new Promise(resolve => setTimeout(() => resolve('timed out'), 50)),
  ]);
  assert.equal(initialKeyResponse.status, 401, 'an unauthenticated key lookup returns to the login bootstrap');
  assert.equal(firstVisit.calls.length, 1, 'the initial key lookup is not followed by a recursive session-status check');
  assert.equal(firstVisit.context.managerAuthExpired, false, 'an unauthenticated page does not enter expired-session state');
  await firstVisit.context.fetch('/jxai/apijson/manager/login', {method: 'POST'});
  assert.equal((await firstVisit.context.fetch('/jxai/apijson/manager/session-crypto-key')).status, 200, 'login can fetch its new session key');

  const recognized = setup(url => response(401, url.endsWith('/session-status') ? {error_code: 'MANAGER_SESSION_REPLACED'} : {}));
  void recognized.context.fetch('/jxai/apijson/example');
  for (let i = 0; i < 20 && !recognized.dialogs.length; i++) await flush();
  assert.match(recognized.dialogs[0].message.textContent, /其他地方登录/);

  let finishOldRequest;
  const stale = setup(url => url.endsWith('/manager/login') ? response(200, {}) : new Promise(resolve => {finishOldRequest = resolve;}));
  const oldRequest = stale.context.fetch('/jxai/apijson/manager/example');
  await stale.context.fetch('/jxai/apijson/manager/login');
  finishOldRequest(response(401, {error_code: 'MANAGER_SESSION_REPLACED'}));
  assert.equal((await oldRequest).status, 401);
  assert.equal(stale.dialogs.length, 0, 'an old request cannot log out a newer successful login');

  let finishLogoutRequest;
  const logout = setup(url => url.endsWith('/manager/logout') ? response(200, {}) : new Promise(resolve => {finishLogoutRequest = resolve;}));
  const beforeLogout = logout.context.fetch('/jxai/apijson/manager/users');
  await logout.context.fetch('/jxai/apijson/manager/logout', {method: 'POST'});
  finishLogoutRequest(response(401, {error_code: 'MANAGER_SESSION_REQUIRED'}));
  await beforeLogout;
  assert.equal(logout.dialogs.length, 0, 'voluntary logout invalidates pending authentication errors');

  const wichat = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
  assert.match(wichat, /refresh\(!\$\('wichat-window'\)\.hidden,false,true\)/);
  assert.match(wichat, /await loadMessagesForCurrent\(bottom,background,false\)/);
  assert.match(wichat, /await refreshUnreadOnly\(background\)/);
  assert.ok((wichat.match(/'X-Manager-Activity':background\?'0':'1'/g) || []).length >= 3);
  console.log('PASS Manager request renewal, background exclusion, reason dialogs and unrelated 401 handling');
})().catch(error => {console.error(error);process.exitCode = 1;});
