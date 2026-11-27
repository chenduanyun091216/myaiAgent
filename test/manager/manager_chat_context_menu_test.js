const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const sessions = fs.readFileSync('static/manager/chat/sessions.js', 'utf8');
const bindings = fs.readFileSync('static/manager/chat/controller-bindings.js', 'utf8');
const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
assert.match(enterpriseCss, /#shell \.manager-chat-context-menu \{[^}]*width: max-content;[^}]*min-width: 96px;[^}]*max-width: calc\(100vw - 16px\);/);
assert.doesNotMatch(enterpriseCss, /#shell \.manager-chat-context-menu \{[^}]*min-width: 144px;/);
assert.match(enterpriseCss, /#shell \.manager-chat-context-menu button \{[^}]*justify-content: flex-start;[^}]*white-space: nowrap;/);
const listeners = new Map();
const actions = [];
let document;
function element() {
  return {
    children: [], style: {}, attributes: {}, disabled: false,
    append(child) { this.children.push(child); child.parent = this; },
    remove() { this.parent.children = this.parent.children.filter(child => child !== this); },
    setAttribute(name, value) { this.attributes[name] = value; },
    getBoundingClientRect() { return {width: 144, height: 116, left: 20, bottom: 40}; },
    querySelectorAll() { return this.children.filter(child => !child.disabled); },
    contains(target) { return this === target || this.children.includes(target); },
    focus() { document.activeElement = this; },
    showPopover() {},
  };
}
document = {
  createElement: element,
  addEventListener(name, callback) { listeners.set(`document:${name}`, callback); },
  removeEventListener(name) { listeners.delete(`document:${name}`); },
};
const root = element();
const row = element(); row.dataset = {session: 'saved'};
const list = {addEventListener(name, callback) { listeners.set(`list:${name}`, callback); }};
const context = {
  document, managerChat: {sessions: [{session_id: 'saved'}]},
  $: id => id === 'shell' ? root : list,
  window: {innerWidth: 420, innerHeight: 300,
    addEventListener(name, callback) { listeners.set(`window:${name}`, callback); },
    removeEventListener(name) { listeners.delete(`window:${name}`); },
  },
};
vm.createContext(context);
vm.runInContext(sessions, context);
context.setManagerChatPinned = (...args) => actions.push(['pin', ...args]);
context.renameManagerChat = id => actions.push(['rename', id]);
context.deleteManagerChat = id => actions.push(['delete', id]);
vm.runInContext(bindings.split('\n').filter(line => line.startsWith("$('managerChatSessions').addEventListener('contextmenu'") || line.startsWith("$('managerChatSessions').addEventListener('keydown'")).join('\n'), context);
let prevented = false;
listeners.get('list:contextmenu')({target: {closest: () => row}, clientX: 415, clientY: 295, preventDefault() { prevented = true; }});
assert.equal(prevented, true);
let menu = root.children[0];
assert.deepEqual(menu.children.map(item => item.textContent), ['置顶', '重命名', '删除']);
assert.equal(menu.children[2].className, 'is-danger');
assert.equal(menu.style.left, '272px');
assert.equal(menu.style.top, '180px');
menu.children[0].onclick();
assert.deepEqual(actions.pop(), ['pin', 'saved', true]);
assert.equal(root.children.length, 0);
assert.equal(listeners.has('document:pointerdown'), false, 'dismissed menus release their global listeners');
context.managerChat.sessions[0].is_pinned = true;
context.showManagerChatContextMenu(row, 20, 40);
menu = root.children[0];
assert.equal(menu.children[0].textContent, '取消置顶');
menu.children[1].onclick();
assert.deepEqual(actions.pop(), ['rename', 'saved']);
context.showManagerChatContextMenu(row, 20, 40);
root.children[0].children[2].onclick();
assert.deepEqual(actions.pop(), ['delete', 'saved']);
context.managerChat.sessions[0].isDraft = true;
context.showManagerChatContextMenu(row, 20, 40);
assert.equal(root.children[0].children[0].disabled, true);
listeners.get('document:keydown')({type: 'keydown', key: 'Escape', preventDefault() {}});
assert.equal(root.children.length, 0);
assert.equal(document.activeElement, row);
listeners.get('list:keydown')({target: {closest: () => row}, key: 'F10', shiftKey: true, preventDefault() {}});
assert.equal(root.children.length, 1, 'Shift+F10 opens the same menu');
context.closeManagerChatContextMenu();
console.log('PASS chat context menu: pin/unpin, rename, delete, bounds, draft, keyboard and cleanup');
