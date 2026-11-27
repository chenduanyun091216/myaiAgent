const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const scriptPath = 'static/manager/shared/validation-hint.js';
assert.ok(fs.existsSync(scriptPath), 'the shared compact validation hint script exists');
const source = fs.readFileSync(scriptPath, 'utf8');
const listeners = {};
const microtasks = [];
let hint;
const document = {
  addEventListener(type, callback, capture) { listeners[type] = {callback, capture}; },
  getElementById(id) { return id === 'manager-validation-hint' ? hint : null; },
  createElement() {
    return hint = {
      id: '',
      textContent: '',
      style: {},
      open: false,
      setAttribute() {},
      showPopover() { this.open = true; },
      hidePopover() { this.open = false; },
      matches(selector) { return selector === ':popover-open' && this.open; },
      getBoundingClientRect() { return {width: 150, height: 36}; },
    };
  },
  body: {append() {}},
};
vm.runInNewContext(source, {
  document,
  window: {innerWidth: 800, innerHeight: 600},
  queueMicrotask: callback => microtasks.push(callback),
});

assert.equal(listeners.invalid.capture, true, 'native validation UI is intercepted during capture');
const field = {
  isConnected: true,
  validity: {valueMissing: true, customError: false},
  validationMessage: 'Please fill out this field.',
  labels: [{childNodes: [{textContent: '讨论组名称'}]}],
  placeholder: '',
  focusCalled: false,
  focus() { this.focusCalled = true; },
  getBoundingClientRect() { return {left: 380, top: 200, right: 780, bottom: 240}; },
};
let prevented = false;
listeners.invalid.callback({target: field, preventDefault() { prevented = true; }});
assert.equal(prevented, true, 'the browser-sized validation bubble is suppressed');
microtasks.shift()();
assert.equal(hint.textContent, '请填写讨论组名称');
assert.equal(hint.open, true, 'the compact hint is shown in the top layer');
assert.equal(field.focusCalled, true, 'the invalid control receives focus after native UI is suppressed');
assert.ok(Number.parseFloat(hint.style.left) + 150 <= 800, 'the hint stays within the viewport width');

listeners.input.callback({target: field});
assert.equal(hint.open, false, 'editing the invalid field dismisses its hint');

const styles = fs.readFileSync('static/manager/shared/manager-focus.css', 'utf8');
assert.match(styles, /#manager-validation-hint/);
assert.match(styles, /font-size:\s*12px/);
assert.match(fs.readFileSync('templates/manager/scripts.html', 'utf8'), /validation-hint\.js\?v=/);
assert.match(fs.readFileSync('templates/manager/swagger.html', 'utf8'), /validation-hint\.js\?v=/);
console.log('PASS shared form validation uses a compact, accessible hint');
