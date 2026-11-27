const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../static/manager/button-icons.js'), 'utf8');
const scripts = fs.readFileSync(path.join(__dirname, '../../templates/manager/scripts.html'), 'utf8');
const button = {
  childNodes: [{ nodeType: 3, textContent: '＋ 新建对话' }],
  dataset: {},
  matches: (selector) => selector === '.chat-new',
  querySelector: () => null,
  prepend(icon) { this.icon = icon; },
  textContent: '＋ 新建对话',
};
const document = {
  body: {},
  createElementNS: () => ({
    attributes: {},
    classList: { add() {} },
    setAttribute(name, value) { this.attributes[name] = value; },
  }),
  querySelectorAll(selector) { return selector.includes('.chat-new') ? [button] : []; },
};
const context = {
  $: () => null,
  document,
  MutationObserver: class { observe() {} },
  Node: { ELEMENT_NODE: 1, TEXT_NODE: 3 },
  setTimeout() {},
  window: { requestIdleCallback() {} },
};

vm.runInNewContext(source, context);
vm.runInNewContext('decorateManagerActionButtons(document)', context);

assert.equal(button.dataset.managerIcon, 'newChat');
assert.match(button.icon.innerHTML, /M21 15a4 4 0 0 1-4 4H7l-4 3V7/);
assert.match(button.icon.innerHTML, /M12 8v6m-3-3h6/);
assert.equal(button.childNodes[0].textContent, '新建对话');
assert.match(source, /\.vector-document-action/);
assert.match(source, /#dataDistributionStrategyRows \[data-data-edit\],#dataDistributionStrategyRows \[data-data-run\],#dataDistributionStrategyRows \[data-data-stop\],#dataDistributionStrategyRows \[data-data-delete\]/);
assert.match(source, /button\.id==='schedulerCreateTask'\?'scheduleAdd':button\.id==='refreshDataImport'\?'reset'/);
assert(!source.includes('agentStudioRebindProjectButton'));
assert.match(source, /scheduleAdd:'<rect x="3" y="5" width="18" height="16" rx="2"\/>/);
assert.match(source, /reset:'<path d="M4 8a8 8 0 1 1-.5 7M4 4v4h4"\/>/);
assert.match(source, /forward:'<path d="M15 17l5-5-5-5"\/><path d="M4 18v-2a4 4 0 0 1 4-4h12"\/>'/, 'forward has a dedicated arrow icon');
assert.match(source, /favorite:'<path d="m12 3 2\.8 5\.7 6\.2\.9-4\.5 4\.4 1\.1 6\.2-5\.6-3-5\.6 3 1\.1-6\.2L3 9\.6l6\.2-\.9L12 3Z"\/>'/, 'favorite has a dedicated star icon');
assert.match(source, /\/转发\/\.test\(label\)\?'forward':\/收藏\/\.test\(label\)\?'favorite'/, 'WiChat selection buttons select the distinct icons');
assert.match(source, /\/收藏\/\.test\(label\)\?'favorite':\/发布\/\.test\(label\)\?'publish'/, 'the publish-to-knowledge button gets the publish icon');
assert.match(scripts,/button-icons\.js\?v=[^"]*agent-studio-folder-binding-policy-01/);
