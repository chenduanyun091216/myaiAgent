const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/database-workbench/workbench-appearance.js', 'utf8');
const callbacks = [];
let active = {offsetLeft: 12, offsetTop: 0, offsetWidth: 70, offsetHeight: 32};
const values = {};
const container = {
  dataset: {}, offsetWidth: 300,
  querySelector: () => active,
  style: {setProperty: (key, value) => { values[key] = value; }},
};
vm.runInNewContext(source, {
  document: {querySelectorAll: () => [container]},
  requestAnimationFrame: callback => { callbacks.push(callback); },
  MutationObserver: class { constructor(callback) { this.callback = callback; } observe() { container.changed = this.callback; } },
  ResizeObserver: class { constructor(callback) { this.callback = callback; } observe() { container.resized = this.callback; } },
});
callbacks.shift()();
assert.equal(values['--dbw-tab-x'], '12px');
assert.equal(values['--dbw-tab-width'], '70px');
active = {offsetLeft: 95, offsetTop: 38, offsetWidth: 85, offsetHeight: 32};
container.changed();
callbacks.shift()();
assert.equal(values['--dbw-tab-x'], '95px');
assert.equal(values['--dbw-tab-y'], '68px', 'wrapped tabs must move the indicator to their own row');
container.offsetWidth = 0;
container.resized();
callbacks.shift()();
assert.equal(values['--dbw-tab-width'], '85px', 'hidden panels must retain their last valid geometry');
container.offsetWidth = 200;
active.offsetWidth = 60;
container.resized();
callbacks.shift()();
assert.equal(values['--dbw-tab-width'], '60px');
console.log('PASS tab indicator follows selection, wrapping, hidden panels and resize');
