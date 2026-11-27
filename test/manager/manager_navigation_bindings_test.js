const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const moved = core.includes("document.querySelectorAll('.nav button').forEach")
  ? core : fs.readFileSync('static/manager/navigation-controller.js', 'utf8');
const source = moved.split('\n').filter(line => line.startsWith("document.querySelectorAll('.nav button').forEach")
  || line.startsWith("window.addEventListener('popstate'")).join('\n');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.ok(scripts.indexOf('navigation-controller.js') < scripts.indexOf('manager-core.js'), 'navigation bindings load with the navigation controller before manager-core');

const calls = [];
const navigation = ['chat', 'vector'].map(view => ({dataset: {view}, onclick: null}));
const groupToggles = [{onclick: () => calls.push('old-group-handler')}];
const quickLinks = ['help', 'files'].map(view => ({dataset: {open: view}, onclick: null}));
let onPopState, delegatedClick;
const context = {
  document: {
    addEventListener(type, listener) { if (type === 'click') delegatedClick = listener; },
    querySelectorAll: selector => selector === '.nav button' ? navigation
      : selector === '.nav .nav-group-toggle' ? groupToggles
        : selector === '[data-open]' ? quickLinks : [],
  },
  window: {addEventListener(type, listener) { if (type === 'popstate') onPopState = listener; }},
  managerCurrentUser: null,
  managerViewFromUrl: () => 'vector',
  switchView: (...args) => calls.push(args),
};
vm.runInNewContext(source, context);

navigation[0].onclick();
quickLinks[1].onclick();
assert.deepEqual(calls.slice(0, 2), [['chat', true, undefined], ['files', true, undefined]]);
const dynamicButton = {dataset: {view: 'app-config'}};
const delegatedEvent = {target: {closest: selector => selector === '#managerNav button[data-view]' ? dynamicButton : null}};
delegatedClick(delegatedEvent);
assert.deepEqual(calls.at(-1), ['app-config', true, delegatedEvent], 'dynamically added navigation buttons pass their click event');
assert.equal(groupToggles[0].onclick, null, 'group toggle behavior stays owned by navigation layout');
onPopState();
assert.equal(calls.length, 3, 'anonymous popstate while logged out does not switch views');
context.managerCurrentUser = {username: 'alice'};
onPopState();
assert.deepEqual(calls.at(-1), ['vector', false]);
console.log('PASS Manager view buttons, dashboard shortcuts, and authenticated browser history bindings');
