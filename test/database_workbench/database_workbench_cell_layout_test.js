const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  function stageCellEdit(');
const end = source.indexOf('  function pendingEditCount(', start);
const listeners = {};
const input = {setAttribute() {}, addEventListener(name, callback) { listeners[name] = callback; }, focus() {}, select() {},
  remove() { td.children = td.children.filter(child => child !== input); }};
const value = {textContent: 'a long value that determines the column width'};
const expand = {};
const td = {
  children: [value, expand],
  classList: {add() {}, remove() {}},
  querySelector() { return this.children.find(child => child.className === 'dbw-cell-editor'); },
  append(node) { this.children.push(node); },
  replaceChildren(...nodes) { this.children = nodes; },
};
let renders = 0;
const context = {
  document: {createElement: () => input},
  rowValue: (row, key) => row[key], displayValue: String,
  renderResult() { renders++; }, commitCellEdit() { throw new Error('Escape must not stage a value'); },
};
vm.createContext(context);
vm.runInContext(`let activeCellEditorCommit;\n${source.slice(start, end)}`, context);
context.stageCellEdit(td, {}, 0, {name: value.textContent}, 'name', 'name', value.textContent);
assert.equal(td.children[0], value, 'keep the original text in table layout while the absolute input is open');
assert.equal(td.children[1], expand);
assert.equal(td.children.length, 3);
context.stageCellEdit(td, {}, 0, {name: value.textContent}, 'name', 'name', value.textContent);
assert.equal(td.children.length, 3, 'double clicking inside the input must not create another editor');
listeners.keydown({key: 'Escape', preventDefault() {}});
assert.equal(renders, 1);
assert.equal(td.children.length, 2, 'the committed or cancelled input is removed from the retained row');
console.log('PASS inline editing preserves intrinsic column content and prevents duplicate editors');
