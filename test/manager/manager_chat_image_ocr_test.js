const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const attachments = fs.readFileSync('static/manager/chat/attachments.js', 'utf8');
const scriptsTemplate = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.match(attachments, /上传文档、文本文件或图片/);
assert.match(attachments, /input\.multiple=true/);
assert.ok(scriptsTemplate.indexOf('chat/attachments.js') < scriptsTemplate.indexOf('manager-core.js'), 'attachment initializers load before their calls in the manager controller');

const input = {files: [], value: '', focusCount: 0, focus() { this.focusCount++; }, addEventListener() {}};
const notice = {hidden: true, textContent: ''};
let list;
const row = {
  parentElement: {
    querySelector: selector => selector === '.manager-file-notice' ? notice : null,
    insertBefore(node) { list = node; },
  },
  querySelector: selector => selector === 'input[type=file]' ? input : null,
};
input.closest = selector => selector === '.chat-compose-row' ? row : null;
const managerChat = {};
const sandbox = {
  managerChat,
  $: id => id === 'managerChatInput' ? input : {},
  document: {createElement: () => ({className: '', innerHTML: '', onclick: null})},
  escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;'),
};
vm.createContext(sandbox);
vm.runInContext(attachments, sandbox);
sandbox.initManagerAttachments();
for (const extension of ['docx', 'pptx', 'xls', 'xlsx', 'xlsm', 'png', 'jpg', 'jpeg', 'pdf']) {
  assert.ok(input.accept.split(',').includes('.' + extension));
}
assert.ok(input.accept.split(',').includes('image/*'));
input.files = [{name: 'invoice.png'}, {name: 'payload.exe'}, {name: '<statement>.pdf'}];
input.onchange();
assert.equal(JSON.stringify(managerChat.pendingFiles.map(item => item.name)), JSON.stringify(['invoice.png', '<statement>.pdf']));
assert.match(notice.textContent, /payload\.exe/);
assert.match(list.innerHTML, /&lt;statement&gt;\.pdf/);
list.onclick({target: {closest: selector => selector === '[data-attachment-index]' ? {dataset: {attachmentIndex: '0'}} : null}});
assert.equal(JSON.stringify(managerChat.pendingFiles.map(item => item.name)), JSON.stringify(['<statement>.pdf']));
input.files = Array.from({length: 10}, (_, index) => ({name: `file-${index}.txt`}));
input.onchange();
assert.equal(managerChat.pendingFiles.length, 10);
assert.equal(notice.textContent, '一次最多添加10个附件');
assert.equal(notice.hidden, false);

console.log('PASS manager chat image selection uses local OCR');
