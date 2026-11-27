const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const coreSource = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const source = fs.readFileSync('static/manager/appearance.js', 'utf8');
assert.doesNotMatch(coreSource, /function init(?:ChatAlignment|ManagerVisualEffects)\(/, 'visual style helpers no longer live in the main controller');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const chatAlignmentSource = source.match(/function initChatAlignment\(\)\{[^\n]+\}/)?.[0];
const visualEffectsSource = source.match(/function initManagerVisualEffects\(\)\{[^\n]+\}/)?.[0];
assert.ok(chatAlignmentSource, 'chat alignment styling should be initialized');
assert.ok(visualEffectsSource, 'shared Manager visual effects should be initialized');
assert.ok(scripts.indexOf('appearance.js') < scripts.indexOf('manager-core.js'), 'appearance helpers load before the controller calls them');

const styles = [];
const titleClasses = new Set();
const title = {
  textContent: 'Manager UI',
  classList: {contains: name => titleClasses.has(name), add: name => titleClasses.add(name)},
  setAttribute(name, value) {this[name] = value;},
  replaceChildren(...children) {this.children = children;},
};
const document = {
  head: {appendChild: style => styles.push(style)},
  createElement: tag => ({tagName: tag, style: {setProperty(name, value) {this[name] = value;}}}),
  querySelector: selector => selector === '.hero-title' ? title : null,
};
const context = {document};
vm.runInNewContext(`${chatAlignmentSource}\n${visualEffectsSource}\nglobalThis.initChatAlignment=initChatAlignment;globalThis.initManagerVisualEffects=initManagerVisualEffects;`, context);
context.initChatAlignment();
context.initManagerVisualEffects();

const chatStyle = styles.find(style => style.textContent.includes('.manager-numbered-code'));
const visualStyle = styles.find(style => style.textContent.includes('.hero-title.wave-title span'));
assert.ok(chatStyle, 'numbered code styles are registered');
assert.match(chatStyle.textContent, /@media\(max-width:760px\)/, 'chat alignment retains the narrow-screen rule');
assert.ok(visualStyle, 'navigation and title animation styles are registered');
assert.match(visualStyle.textContent, /prefers-reduced-motion:reduce/);
assert.equal(title['aria-label'], 'Manager UI');
assert.equal(titleClasses.has('wave-title'), true);
assert.equal(title.children.length, 'Manager UI'.length);
assert.equal(title.children[7].textContent, '\u00a0', 'title spaces remain visible after splitting');
assert.equal(title.children[0].style['--wave-index'], 0);
console.log('PASS Manager visual effects, reduced motion, title accessibility and chat alignment');
