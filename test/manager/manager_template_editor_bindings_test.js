const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const moved = core.includes("document.querySelector('#templateRows').addEventListener('input'")
  ? core : fs.readFileSync('static/manager/templates/editor.js', 'utf8');
const source = moved.split('\n').filter(line => line.startsWith("document.querySelector('#templateRows').addEventListener('input'")
    || line.startsWith('function closeTemplateConfigs(')
    || line.startsWith("$('templateRows').addEventListener('toggle'")
    || line.startsWith("document.addEventListener('click',event=>{if(!event.target.closest('.template-more'))")
    || line.startsWith("document.addEventListener('keydown',event=>{if(event.key==='Escape')")
    || line.startsWith('const renderTemplatesBase=')).join('\n');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
if (!core.includes("document.querySelector('#templateRows').addEventListener('input'")) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('templates/editor.js'), 'template editor bindings load after the shared controller');
}

const listeners = {};
const documentListeners = {};
const classes = [];
const notice = { hidden: true };
const card = {
  classList: { add: value => classes.push(value) },
  querySelector: selector => selector === '.template-unsaved' ? notice : null,
};
const summary = { focused: false, focus() { this.focused = true; } };
const openDetails = [
  { open: true, matches: selector => selector === '.template-more', querySelector: () => summary },
  { open: true, matches: selector => selector === '.template-more', querySelector: () => ({ focus() {} }) },
];
const templateRows = { addEventListener: (type, listener, capture) => { listeners[type] = { listener, capture }; } };
const document = {
  querySelector: selector => selector === '#templateRows' ? templateRows : selector === '#templateRows .template-more[open]' ? openDetails.find(item => item.open) : null,
  querySelectorAll: selector => selector === '#templateRows .template-more[open]' ? openDetails.filter(item => item.open) : [],
  addEventListener: (type, listener) => { documentListeners[type] = listener; },
};
const context = {
  document,
  templates: [],
  renderTemplates() { context.baseRenderCount += 1; },
  baseRenderCount: 0,
  enhanceTemplateCards() { context.enhanceCount += 1; },
  enhanceCount: 0,
  $: id => id === 'templateRows' ? templateRows : null,
};
vm.runInNewContext(source, context);

const target = { closest: selector => selector === '.template-card[data-index]' ? card : null };
listeners.input.listener({ target });
listeners.change.listener({ target });
assert.deepEqual(classes, ['is-unsaved', 'is-unsaved']);
assert.equal(notice.hidden, false);

listeners.toggle.listener({ target: openDetails[0] });
assert.equal(openDetails[0].open, true);
assert.equal(openDetails[1].open, false, 'opening one settings panel closes the other');
documentListeners.click({ target: { closest: () => null } });
assert.equal(openDetails[0].open, false, 'clicking outside closes open settings');
openDetails[0].open = true;
documentListeners.keydown({ key: 'Escape' });
assert.equal(openDetails[0].open, false);
assert.equal(summary.focused, true, 'Escape restores focus to the closed summary');

context.renderTemplates();
assert.equal(context.baseRenderCount, 1);
assert.equal(context.enhanceCount, 1);
console.log('PASS template unsaved state, exclusive config panels, Escape focus, and render enhancement');
