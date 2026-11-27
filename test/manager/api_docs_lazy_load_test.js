const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

let active = false;
const callbacks = [];
const loads = [];
const observers = [];
const shell = { dataset: { theme: 'ocean' } };
const root = {dataset: {}};
let refreshes = 0;
const frame = {
  contentDocument: {documentElement: root, getElementById: () => ({})},
  contentWindow: {getComputedStyle: () => ({getPropertyValue: () => '#123456'}), refreshSwaggerDocs: () => { refreshes++; }},
  getAttribute: () => loads.at(-1) || null,
  set src(value) { loads.push(value); },
};
const panel = { before() {}, classList: { toggle() {} } };
const status = {};
const refresh = {};
const open = {};
const tabs = ['docs', 'custom'].map(name => ({
  dataset: { apiTab: name }, classList: { toggle() {} }, setAttribute() {},
}));
const customPanel = {classList: {toggle() {}}, querySelector: () => ({})};
const customElements = new Map(['.api-custom-list', '.api-custom-preview', '.api-custom-editor', '.api-custom-title', '.api-custom-source', '.api-custom-message', '.api-custom-edit', '.api-custom-add', '.api-custom-save', '.api-custom-cancel', '.api-custom-upload'].map(key => [key, {replaceChildren() {}, focus() {}, classList: {toggle() {}}}]));
customPanel.querySelector = selector => customElements.get(selector);
const workbench = {
  style: {setProperty() {}},
  querySelector: selector => ({
    '.api-docs-actions':{before(){}}, '#apiSwaggerPanel': panel, '#apiCustomPanel': customPanel, iframe: frame,
    '.api-docs-status': status, '.api-docs-refresh': refresh, '.api-docs-open': open,
  })[selector],
  querySelectorAll: selector => selector === '[data-api-tab]' ? tabs : [],
};
const view = {
  classList: { contains: () => active },
  querySelector: selector => selector==='#apiHelpPanel'?{querySelector:()=>({})}:null, appendChild() {},
};
const context = {
  location: { pathname: '/jxai/manager' }, URLSearchParams, Date,
  managerCurrentUser: { username: 'tester' },
  document: { createElement: () => workbench, getElementById: () => shell },
  requestAnimationFrame: callback => callbacks.push(callback),
  managerCanAccessPermission: () => true, managerDocumentationPermission: tab => tab,
  switchView: name => { active = name === 'tools'; if(active) context.window.selectManagerDocumentationTab('docs'); },
  MutationObserver: class {
    constructor(callback) { observers.push(callback); }
    observe() {}
  },
};
context.window = {
  requestIdleCallback: callback => callbacks.push(callback),
  setTimeout: callback => callbacks.push(callback),
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/manager/api-docs/api-docs.js', 'utf8'), context);
const toolsTemplate = fs.readFileSync('templates/manager/tools.html', 'utf8');
const scriptsTemplate = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.doesNotMatch(toolsTemplate, /class="tool-grid"/);
assert.doesNotMatch(scriptsTemplate, /tools\/(vector-query|resources)\.js/);
context.$ = id => id === 'view-tools' ? view : null;
view.dataset = {};
vm.runInContext(fs.readFileSync('static/manager/workbench.js', 'utf8'), context);
vm.runInContext('initApiWorkbench(); initApiWorkbench();', context);
assert.equal(view.dataset.workbenchReady, '1');
const flush = () => { while (callbacks.length) callbacks.shift()(); };

context.switchView('dashboard');
flush();
assert.equal(loads.length, 0, 'refreshing another view must not load hidden Swagger');
context.switchView('workflow');
flush();
assert.equal(loads.length, 0, 'other menu clicks must not trigger Swagger warmup');
context.switchView('tools');
assert.equal(loads.length, 0, 'paint the selected view before loading Swagger');
flush();
assert.equal(loads.length, 1, 'first API view visit loads Swagger');
context.switchView('dashboard');
context.switchView('tools');
flush();
assert.equal(loads.length, 1, 'returning to API view reuses its loaded document');
refresh.onclick();
assert.equal(loads.length, 1, 'explicit refresh updates schemas without reloading the iframe');
assert.equal(refreshes, 1);
shell.dataset.theme = 'midnight';
observers[0]();
assert.equal(loads.length, 1, 'theme changes must not reload Swagger');
assert.equal(root.dataset.theme, 'midnight');
context.switchView('dashboard');
shell.dataset.theme = 'white';
observers[0]();
flush();
assert.equal(loads.length, 1, 'inactive theme changes must not reload Swagger');
context.switchView('tools');
flush();
assert.equal(loads.length, 1, 'next visit reuses the iframe after a hidden theme change');
assert.equal(root.dataset.theme, 'white');

console.log('API docs lazy loading regression passed');
