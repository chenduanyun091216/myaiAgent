const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const attachments = fs.readFileSync('static/manager/chat/attachments.js', 'utf8');
const wichat = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const first = {name: 'first.txt', size: 12};
const second = {name: 'second.pdf', size: 34};

let paste, prevented = false;
const chat = vm.createContext({});
vm.runInContext(attachments, chat);
const pending = [];
chat.bindChatFileSelection({addEventListener: (_, handler) => { paste = handler; }}, {},
  files => chat.addChatAttachmentFiles(pending, files));
paste({clipboardData: {files: [first], items: [{kind: 'string'}, ...[first, second].map(file => ({
  kind: 'file', getAsFile: () => file,
}))]}, preventDefault() { prevented = true; }});
assert.equal(prevented, true);
assert.deepEqual(pending.map(item => item.file), [first, second]);
prevented = false;
paste({clipboardData: {files: [], items: [{kind: 'string'}]}, preventDefault() { prevented = true; }});
assert.equal(prevented, false);

async function verifyWiChatBatch() {
  const input = {value: '说明', focus() {}}, reply = {hidden: false};
  const state = {
    current: 'private', conversations:[{id:'private',kind:'direct'}], pending: null, pendingConversationId: '', reply: {id: 7},
    pendingByConversation: new Map(), draftByConversation: new Map(),
  };
  const sent = [], notices = [];
  let fail = true;
  const sandbox = vm.createContext({
    transferPromptOpen:false,transfers:null,state, syncGeneration: 0, attachmentMaxBytes: 100, attachmentOversizeMessage: '附件过大',
    $: id => id === 'wichat-input' ? input : reply,
    isAbaoConversation: () => false, pendingMatchesConversation: () => true,
    renderPending() {}, notify: message => notices.push(message), refresh() {},
    async saveOutgoingMessage(id, text, replyId, file) {
      assert.equal(id, 'private');
      if (file === second && fail) throw new Error('upload failed');
      sent.push({file, text, replyId});
      return {message_id: sent.length};
    },
  });
  const readFunction = (start, next) => wichat.slice(wichat.indexOf(start), wichat.indexOf(next));
  vm.runInContext(readFunction('  async function sendMessage(', '  async function loadMembersForCurrent(')
    + readFunction('  function replacePendingFiles(', '  const captureShortcutKey='), sandbox);
  let wiChatPaste;
  chat.bindFilePaste({addEventListener: (_, handler) => { wiChatPaste = handler; }}, sandbox.addPendingFiles);
  wiChatPaste({clipboardData: {files: [first, {name: 'oversize.zip', size: 101}, second]}, preventDefault() {}});
  assert.deepEqual(Array.from(state.pending), [first, second]);
  assert.equal(notices.shift(), '当前浏览器不支持大文件直连，请使用支持该功能的Chrome或Edge');
  await sandbox.sendMessage();
  assert.deepEqual(sent, [{file: first, text: '说明', replyId: 7}]);
  assert.deepEqual(Array.from(state.pending), [second]);
  assert.match(notices[0], /upload failed/);
  assert.equal(input.value, '');
  fail = false;
  await sandbox.sendMessage();
  assert.deepEqual(sent[1], {file: second, text: '', replyId: null});
  assert.equal(state.pending, null);
  assert.equal(state.pendingByConversation.has('private'), false);
}

verifyWiChatBatch().then(() => console.log('PASS chat file paste and WiChat partial-send retry')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
