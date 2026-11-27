const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/auth/auth-theme.js', 'utf8');
for (const theme of ['midnight', 'ocean', 'white', 'aurora', 'enterprise', 'invalid', null]) {
  const document = {documentElement: {dataset: {}}};
  const context = {document, localStorage: {getItem: () => theme}};
  vm.runInNewContext(source, context);
  assert.equal(document.documentElement.dataset.authTheme, theme === 'midnight' ? 'midnight' : 'light');
  context.localStorage.getItem = () => theme === 'midnight' ? 'white' : 'midnight';
  context.applyManagerAuthTheme();
  assert.equal(document.documentElement.dataset.authTheme, theme === 'midnight' ? 'light' : 'midnight');
}
const document = {documentElement: {dataset: {}}};
vm.runInNewContext(source, {document, localStorage: {getItem() {throw new Error('blocked');}}});
assert.equal(document.documentElement.dataset.authTheme, 'light');
const bootDocument = {documentElement: {dataset: {}}};
let releaseFallback;
vm.runInNewContext(source, {
  document: bootDocument,
  localStorage: {getItem: () => 'midnight'},
  window: {setTimeout(callback) { releaseFallback = callback; }},
});
assert.equal(bootDocument.documentElement.dataset.managerBooting, 'true', 'initial markup stays hidden during initialization');
releaseFallback();
assert.equal(bootDocument.documentElement.dataset.managerBooting, undefined, 'a failed bootstrap cannot leave the page permanently hidden');
const core = fs.readFileSync('static/manager/manager-core-base.js', 'utf8');
assert.match(core, /function showLogin\(\) \{ (?:window\.ManagerReadCache\?\.reset\(true\); )?applyManagerAuthTheme\(\);/, 'logout and session expiry must re-read the saved theme');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.ok(index.indexOf('auth-theme.js') < index.indexOf('</head>'), 'restore theme before first paint');
const appearance = fs.readFileSync('static/manager/appearance.js', 'utf8');
for (const [theme, background, transparency] of [
  ['ocean', 'login-bg03.png', 0.1],
  ['aurora', 'login-bg01.png', 0.1],
  ['white', 'login-bg03.png', 0],
  ['midnight', 'login-bg01.png', 0.1],
]) {
  const style = new Map();
  const shell = {dataset: {theme}, style: {setProperty: (key, value) => style.set(key, value)}};
  const context = {
    window: {},
    document: {
      body: {dataset: {chatAppId: '110017'}},
      getElementById: id => id === 'shell' ? shell : null,
      querySelector: () => null, querySelectorAll: () => [],
      head: {append() {}}, createElement: () => ({}),
    },
    localStorage: {getItem() {throw new Error('storage blocked in iframe');}},
  };
  vm.runInNewContext(`${core}\n${appearance}`, context);
  assert.equal(style.get('--system-bg'), `url('/jxai/manager/assets/manager/auth/${background}')`);
  assert.ok(Math.abs(Number(style.get('--manager-bg-transparency')) - transparency) < 1e-9);
}
console.log('PASS auth theme restore, logout refresh, light themes and blocked storage');
