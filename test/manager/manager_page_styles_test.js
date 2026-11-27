const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const coreSource = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const appearanceSource = fs.readFileSync('static/manager/appearance.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const functionStart = appearanceSource.indexOf('function initManagerPageStyles(){');
const functionEnd = appearanceSource.indexOf('\nconst managerThemeStorage', functionStart);
const styleInitializer = appearanceSource.slice(functionStart, functionEnd);
assert.ok(functionStart >= 0 && functionEnd > functionStart, 'page and composer styles should live in the appearance module');
assert.match(coreSource, /initManagerPageStyles\(\);/, 'the controller keeps initialization at the original point');
assert.doesNotMatch(coreSource, /const composerStyle=/, 'page style declarations no longer live in the controller');
assert.ok(scripts.indexOf('appearance.js') < scripts.indexOf('manager-core.js'), 'appearance initializer loads before the controller');
assert.ok(coreSource.indexOf('initChatAlignment();') < coreSource.indexOf('initManagerVisualEffects();')
  && coreSource.indexOf('initManagerVisualEffects();') < coreSource.indexOf('initManagerPageStyles();'), 'style helpers retain their insertion order');

const styles = [];
const listeners = [];
const input = {addEventListener: (...args) => listeners.push(args)};
const context = {
  document: {
    createElement: tagName => ({tagName}),
    head: {appendChild: style => styles.push(style)},
    querySelector: selector => selector === '#managerChatInput' ? input : null,
  },
  Math,
};
vm.runInNewContext(`${styleInitializer}\nglobalThis.initManagerPageStyles=initManagerPageStyles;`, context);
context.initManagerPageStyles();

// Check cascade order using selectors, not hashes of unrelated copy or colors.
assert.deepEqual(styles.map(style => style.tagName), Array(12).fill('style'));
const selectors = ['.chat-composer{', '.chat-compose-row,.chat-compose-row:focus-within{',
  '.chat-composer{padding:', '.chat-composer{margin:', '--surface-glass:', '.sidebar{background-image:',
  'table{border-collapse:', '.chat-session{padding-right:', '.wichat-window .chat-bubble{',
  '.chat-workspace{grid-template-columns:', '[data-theme="aurora"] .chat-send', '.api-json-editor textarea'];
selectors.forEach((selector, index) => assert.ok(styles[index].textContent.includes(selector), selector));
assert.deepEqual(listeners, [], 'the composer retains its fixed height instead of resizing on each keystroke');
console.log('PASS Manager page style declarations, cascade order and fixed composer');
