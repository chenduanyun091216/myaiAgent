const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const appearance = fs.readFileSync('static/manager/appearance.js', 'utf8');
const source = appearance.slice(appearance.indexOf("$('settingsBtn').onclick="),
  appearance.indexOf("\n", appearance.indexOf("$('resetBackgroundTransparency').onclick=")));

const calls = [];
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, { id, dataset: {}, value: '', classList: { add(name) { calls.push(['add-class', id, name]); }, toggle(...args) { calls.push(['toggle-class', id, ...args]); } } });
  return elements.get(id);
};
const settingsPanel = element('settingsPanel');
const themeChoices = ['ocean', 'white'].map(themeChoice => ({ dataset: { themeChoice }, onclick: null }));
const layoutChoices = ['rail', 'topbar'].map(layoutChoice => ({ dataset: { layoutChoice }, onclick: null }));
const document = {
  querySelector: selector => selector === '#settingsPanel' ? settingsPanel : element(selector.slice(1)),
  querySelectorAll: selector => selector === '[data-theme-choice]' ? themeChoices : selector === '[data-layout-choice]' ? layoutChoices : [],
};
const localStorage = {
  setItem: (...args) => calls.push(['set', ...args]),
  removeItem: (...args) => calls.push(['remove', ...args]),
};
const context = {
  window: {},
  document,
  localStorage,
  $: id => element(id),
  openManagerSettings: () => calls.push(['open-settings']),
  applyManagerTheme: value => calls.push(['theme', value]),
  applyManagerLayout: value => calls.push(['layout', value]),
  managerCompactStorage: 'jxai_manager_compact_v2',
  managerBackgroundTransparencyKey: () => 'transparency',
  applyManagerBackgroundTransparency: value => calls.push(['transparency', value]),
};
vm.runInNewContext(source, context);

element('settingsBtn').onclick();
element('closeSettings').onclick();
settingsPanel.onclick({ target: settingsPanel });
themeChoices[1].onclick();
layoutChoices[1].onclick();
element('backgroundTransparency').oninput({ target: { value: '37' } });
element('compactToggle').checked=true;
element('compactToggle').onchange({target:element('compactToggle')});
element('resetBackgroundTransparency').onclick();

assert.ok(calls.some(call => call[0] === 'open-settings'));
assert.ok(calls.some(call => call[0] === 'theme' && call[1] === 'white'));
assert.ok(calls.some(call => call[0] === 'layout' && call[1] === 'topbar'));
assert.ok(calls.some(call => call[0] === 'set' && call[1] === 'transparency' && call[2] === '37'));
assert.ok(calls.some(call => call[0] === 'toggle-class' && call[1] === 'shell' && call[2] === 'compact' && call[3] === true));
assert.ok(calls.some(call => call[0] === 'remove' && call[1] === 'transparency'));
assert.equal(calls.filter(call => call[0] === 'add-class' && call[1] === 'settingsPanel').length, 2);
console.log('PASS Manager appearance setting bindings and persistence callbacks');

let applyLayout;
context.window.transitionManagerTheme = update => { applyLayout = update; };
const previousLayouts = calls.filter(call => call[0] === 'layout').length;
layoutChoices[0].onclick();
assert.equal(calls.filter(call => call[0] === 'layout').length, previousLayouts, 'layout changes wait for the shared transition snapshot');
applyLayout();
assert.ok(calls.some(call => call[0] === 'layout' && call[1] === 'rail'), 'the transition callback applies the requested layout');
