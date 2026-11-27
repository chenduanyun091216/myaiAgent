const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Node {
  constructor(action = '') {
    this.handlers = {};
    this.dataset = action ? {tableAction: action} : {};
    this.style = {};
    this.hidden = false;
    this.disabled = false;
    this.textContent = '';
    this.offsetWidth = 160;
    this.offsetHeight = 180;
    this.attributes = {};
  }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  getBoundingClientRect() { return {left: 200, bottom: 260}; }
  focus() {}
}

const actionNames = ['properties', 'rename', 'import', 'export', 'drop'];
const actionButtons = actionNames.map(action => new Node(action));
const menu = new Node();
menu.querySelector = selector => selector.includes('data-table-action="export"')
  ? actionButtons.find(button => button.dataset.tableAction === 'export')
  : actionButtons[0];
menu.querySelectorAll = selector => selector.includes('table-action') ? actionButtons : actionButtons.filter(button => !button.hidden && !button.disabled);
const root = {
  querySelector(selector) { return selector === '#dbwTableMenu' ? menu : new Node(); },
  querySelectorAll() { return actionButtons; },
};
const state = {database: 'mysql'};
const context = {
  window: {innerWidth: 1000, innerHeight: 800, addEventListener() {}},
  document: {addEventListener() {}},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/manager/database-workbench/table-actions.js', 'utf8'), context);
const api = context.window.DatabaseWorkbenchTableActions.create({
  root, state, openObject: async () => {}, postApi: async () => ({}), dialog: async () => '',
  confirmAction: async () => true, setStatus: async () => {}, loadObjects: async () => {}, clearObject() {},
});

assert.equal(typeof api.bindObject, 'function', 'the context menu must bind views and routines as well as tables');
const openMenu = (button, item, group) => {
  api.bindObject(button, item, group);
  button.handlers.contextmenu({
    preventDefault() {}, currentTarget: button, clientX: 220, clientY: 260,
  });
  return actionButtons.filter(action => !action.hidden).map(action => action.dataset.tableAction);
};

const viewButton = new Node();
assert.deepEqual(openMenu(viewButton, {name: 'staff_view', type: 'VIEW'}, 'views'), ['properties', 'export', 'drop']);
assert.match(actionButtons.find(button => button.dataset.tableAction === 'drop').textContent, /视图/);

const routineButton = new Node();
assert.deepEqual(openMenu(routineButton, {name: 'refresh_staff', type: 'PROCEDURE'}, 'routines'), ['properties', 'drop']);
assert.match(actionButtons.find(button => button.dataset.tableAction === 'drop').textContent, /存储过程/);
routineButton.handlers.keydown({key: 'F10', shiftKey: true, preventDefault() {}, currentTarget: routineButton});
assert.equal(menu.hidden, false, 'routines must expose the same keyboard context-menu path');

const packageButton = new Node();
assert.deepEqual(openMenu(packageButton, {name: 'staff_tools', type: 'PACKAGE'}, 'routines'), ['properties']);

console.log('PASS object context menus expose only actions supported by views and routines');
