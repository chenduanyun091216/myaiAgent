const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const moved = core.includes('function initVectorImportOptions(')
  ? core : fs.readFileSync('static/manager/vector/page-bindings.js', 'utf8');
const selected = moved.split('\n').filter(line => line.startsWith('function initVectorControls(')
  || line.startsWith('initVectorControls();')
  || line.startsWith('function initVectorImportOptions(')
  || line.startsWith('initVectorImportOptions();')
  || line.startsWith('function initDocumentSelectionPopover(')
  || line.startsWith('initDocumentSelectionPopover();'));
const source = [...selected.filter(line => !line.includes('initVectorControls();')), 'initVectorControls();'].join('\n');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
if (fs.existsSync('static/manager/vector/page-bindings.js')) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('vector/page-bindings.js'), 'vector page bindings load after shared helpers and initialization');
}

const listeners = {};
const control = {dataset: {}};
const options = {parentElement: null};
const lastHeadChild = {};
const head = {
  lastElementChild: lastHeadChild,
  querySelector: selector => selector === '.vector-import-options' ? options : null,
  insertBefore(node, before) { node.parentElement = this; this.inserted = {node, before}; },
};
const panel = {dataset: {}, querySelector: selector => selector === '.vector-import-head' ? head : null};
let popover;
let selectedText = 'selected document words';
const clipboard = [];
const copyManagerText = async value => clipboard.push(value);
const copyButton = {textContent: '复制', onclick: null};
const sourceElement = {contains: node => node === focusNode};
const focusNode = {};
const range = {left: 120, width: 60, top: 200};
const popoverClasses = new Set();
const document = {
  body: {append(node) { popover = node; }},
  createElement: () => ({classList: {add: name => popoverClasses.add(name), remove: name => popoverClasses.delete(name)}, style: {}, offsetWidth: 100, offsetHeight: 30, querySelector: selector => selector === 'button' ? copyButton : null}),
  querySelector: selector => selector === '#view-vector .collection-control' ? control : selector === '.vector-action-card.import-card' ? panel : null,
  addEventListener: (type, callback) => {listeners[type] = callback;},
};
const context = {
  document,
  window: {innerWidth: 1000, getSelection: () => ({anchorNode: {parentElement: {closest: () => sourceElement}}, focusNode, isCollapsed: false, toString: () => selectedText, getRangeAt: () => ({getBoundingClientRect: () => range})})},
  navigator: {clipboard: {writeText: async value => clipboard.push(value)}},
  copyManagerText,
  setTimeout: callback => {callback(); return 1;},
  uiAlert: async message => {throw new Error(message);},
};
vm.runInNewContext(source, context);

async function main() {
  assert.equal(control.dataset.optimized, '1');
  assert.equal(panel.dataset.optionsReady, '1');
  assert.equal(head.inserted.node, options);
  assert.equal(head.inserted.before, lastHeadChild);
  assert.match(options.innerHTML, /class="vector-chunk-size"/);
  assert.match(options.innerHTML, /class="vector-chunk-overlap"/);

  listeners.selectionchange();
  assert.ok(popoverClasses.has('visible'));
  assert.equal(popover.style.left, '100px');
  assert.equal(popover.style.top, '162px');
  await copyButton.onclick();
  assert.deepEqual(clipboard, ['selected document words']);
  assert.equal(copyButton.textContent, '复制');
  assert.equal(popoverClasses.has('visible'), false);
  listeners.selectionchange();
  assert.ok(popoverClasses.has('visible'));
  listeners.mousedown({target: {closest: () => null}});
  assert.equal(popoverClasses.has('visible'), false);
  console.log('PASS vector import options, document selection copy, positioning, and dismissal bindings');
}

main().catch(error => {console.error(error); process.exitCode = 1;});
