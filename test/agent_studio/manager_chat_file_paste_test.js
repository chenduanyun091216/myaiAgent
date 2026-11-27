const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const input = {value: '', focus() {}, addEventListener(type, listener) { this[type] = listener; }};
const picker = {files: []};
const notice = {};
const list = {};
const row = {
  querySelector: () => picker,
  parentElement: {querySelector: () => notice, insertBefore() {}},
};
input.closest = () => row;
const managerChat = {};
const context = vm.createContext({
  managerChat,
  $: id => id === 'managerChatInput' ? input : {},
  document: {createElement: () => list},
  escapeHtml: String,
});
const source = path.join(__dirname, '../../static/manager/chat/attachments.js');
vm.runInContext(fs.readFileSync(source, 'utf8') + '\ninitManagerAttachments();', context);

const file = {name: 'notes.txt'};
let prevented = false;
assert.equal(typeof input.paste, 'function');
input.paste({clipboardData: {files: [file]}, preventDefault() { prevented = true; }});
assert.equal(prevented, true);
assert.equal(managerChat.pendingFiles[0].file, file);
assert.match(list.innerHTML, /notes\.txt/);

prevented = false;
input.paste({clipboardData: {files: []}, preventDefault() { prevented = true; }});
assert.equal(prevented, false);

picker.files = [{name: 'manual.pdf'}];
picker.onchange();
assert.equal(managerChat.pendingFiles[1].name, 'manual.pdf');
input.paste({clipboardData: {files: [{name: 'unsupported.exe'}]}, preventDefault() {}});
assert.equal(managerChat.pendingFiles.length, 2);
assert.match(notice.textContent, /unsupported\.exe/);
input.paste({clipboardData: {files: [], items: [{kind: 'file', getAsFile: () => ({name: 'copied.md'})}]}, preventDefault() {}});
assert.equal(managerChat.pendingFiles[2].name, 'copied.md');
console.log('PASS manager chat clipboard files use the attachment picker path');
