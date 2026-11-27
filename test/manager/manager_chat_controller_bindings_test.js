const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const source = core.includes('initManagerChatControls();')
  ? core.split('\n').filter(line => line.startsWith('initManagerChatControls();')
    || line.startsWith("$('managerChatNew').onclick=")
    || line.startsWith("document.querySelector('[data-view=\"chat\"]')")
    || line.startsWith("if($('managerChatSend'))")
    || line.startsWith("const managerChatStreamBindingRoot=")).join('\n')
  : fs.readFileSync('static/manager/chat/controller-bindings.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
if (fs.existsSync('static/manager/chat/controller-bindings.js')) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('chat/controller-bindings.js'), 'chat bindings load after manager state initialization');
  assert.ok(scripts.indexOf('chat/controller-bindings.js') < scripts.indexOf('chat/references.js'), 'chat controls initialize before RAG render extensions');
}

const calls = [];
const listeners = {};
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, {id, value: '', checked: false, style: {}, scrollHeight: 300, scrollTop: 0, onclick: null, addEventListener(type, callback) { listeners[`${id}:${type}`] = callback; }});
  return elements.get(id);
};
let observerCallback;
const session = {session_id: 's1', mode: 'search', sql_mode: 'toolkit', messages: []};
const managerChat = {currentId: 's1', sessions: [session], activeRuns: new Map(), selectedIds: [], batchMode: false, mode: 'search', sqlMode: 'toolkit'};
const context = {
  managerChat,
  managerChatStreamEnabled: true,
  managerChatInputMinHeight: 0,
  initManagerChatControls: () => calls.push('init-controls'),
  deleteSelectedManagerChats: () => calls.push('delete-selected'),
  deleteManagerChat: id => calls.push(['delete', id]),
  renameManagerChat: id => calls.push(['rename', id]),
  newManagerChat: () => calls.push('new-chat'),
  sendManagerChat: () => calls.push('send-direct'),
  sendManagerChatStream: () => calls.push('send-stream'),
  managerChatCurrent: () => session,
  applyManagerChatMode: value => calls.push(['apply-mode', value?.session_id]),
  persistManagerChatMode: () => calls.push('persist-mode'),
  loadManagerChatMessages: () => calls.push('load-messages'),
  renderManagerChat: () => calls.push('render'),
  requestAnimationFrame: callback => callback(),
  document: {
    querySelector: selector => selector === '#view-chat' ? {addEventListener(type, callback) { listeners[`view-chat:${type}`] = callback; }}
      : selector === '[data-view="chat"]' ? {addEventListener(type, callback) { listeners[`chat-nav:${type}`] = callback; }} : null,
  },
  MutationObserver: class { constructor(callback) { observerCallback = callback; } observe() {} },
  $: element,
};
vm.runInNewContext(source, context);

assert.ok(calls.includes('init-controls'));
element('managerChatBatchToggle').onclick();
assert.equal(managerChat.batchMode, true);
assert.ok(calls.includes('render'));
managerChat.selectedIds.push('s1');
element('managerChatBatchToggle').onclick();
assert.ok(calls.includes('delete-selected'));
managerChat.selectedIds = [];
element('managerChatBatchToggle').onclick();
assert.equal(managerChat.batchMode, false);

let prevented = false, stopped = false;
const selectEvent = {target: {closest: selector => selector === '[data-select]' ? {dataset: {select: 's2'}} : null}, preventDefault() {prevented = true;}, stopPropagation() {stopped = true;}};
listeners['managerChatSessions:click'](selectEvent);
assert.deepEqual(Array.from(managerChat.selectedIds), ['s2']);
assert.ok(prevented && stopped);

element('managerChatNew').onclick();
assert.ok(calls.includes('new-chat'));
element('managerChatSend').onclick();
assert.ok(calls.includes('send-stream'));
listeners['managerChatInput:keydown']({isComposing: false, keyCode: 0, key: 'Enter', shiftKey: false, preventDefault() {prevented = true;}});
assert.equal(calls.filter(call => call === 'send-stream').length, 2);
listeners['managerChatInput:keydown']({isComposing: true, keyCode: 229, key: 'Enter', shiftKey: false, preventDefault() {throw new Error('composition must not submit');}});
listeners['managerChatInput:keydown']({isComposing: false, keyCode: 0, key: 'Enter', shiftKey: true, preventDefault() {throw new Error('Shift+Enter must not submit');}});
assert.equal(element('managerChatInput').style.height, undefined, 'keyboard handlers must preserve the fixed CSS composer height');

element('managerChatMode').onclick({target: {closest: () => ({dataset: {mode: 'llm'}})}});
assert.equal(managerChat.mode, 'llm');
assert.equal(session.mode, 'llm');
assert.ok(calls.includes('persist-mode'));
element('managerChatEngineMode').onclick({target: {closest: () => ({dataset: {engine: 'agent'}})}});
assert.equal(managerChat.sqlMode, 'agent');
assert.equal(session.sql_mode, 'agent');

const persistedBeforeDatabaseChange = calls.filter(call => call === 'persist-mode').length;
listeners['managerChatDatabaseSearch:change']();
assert.equal(calls.filter(call => call === 'persist-mode').length, persistedBeforeDatabaseChange + 1);

element('managerChatSessions').onclick({target: {closest: () => ({dataset: {session: 's1'}})}});
assert.ok(calls.includes('load-messages'));
element('managerChatMessages').scrollHeight = 240;
listeners['chat-nav:click']();
assert.equal(element('managerChatMessages').scrollTop, 240);
element('managerChatSend').onclick = null;
observerCallback();
assert.equal(element('managerChatSend').onclick, context.sendManagerChatStream);
console.log('PASS chat session, batch, composer, mode, send, and render binding contracts');
