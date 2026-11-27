const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname, '../../static/manager/wichat/wichat.js'), 'utf8');
const selection = source.slice(source.indexOf('  function addPendingFiles('), source.indexOf('  const captureShortcutKey'));
const MiB = 1024 * 1024;
const limit = 256 * MiB;
const max = 8 * 1024 * MiB;

async function run() {
  const conversation = { id: 'room', kind: 'direct' };
  const state = { current: 'room', user: { username: 'alice' }, conversations: [conversation], pending: [] };
  const prompts = [], sent = [], notices = [];
  let settle;
  const env = vm.createContext({
    state, transferPromptOpen: false, attachmentMaxBytes: limit, WiChatTransferData: { MAX_SIZE: max },
    transfers: { supported: () => true, busy: () => false, send: (...args) => sent.push(args) },
    $: () => ({ hidden: false, focus() {} }),
    esc: text => text.replaceAll('<','&lt;'),
    showDialog: (...args) => { prompts.push(args); return new Promise(resolve => { settle = resolve; }); },
    notify: text => notices.push(text),
    replacePendingFiles: files => { state.pending = files; },
  });
  vm.runInContext(selection, env);
  const small = { name: 'exact.bin', size: limit };
  const big = { name: '<large>.bin', size: limit + 1 };
  env.addPendingFiles([small, big]);
  assert.equal(state.pending.length, 1);
  assert.equal(state.pending[0], small);
  assert.equal(prompts.length, 1);
  assert.match(prompts[0][0], /超过256 MiB/);
  assert.match(prompts[0][1], /&lt;large>/);
  assert.equal(sent.length, 0);
  settle(null);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(sent.length, 0);
  env.addPendingFiles([big]);
  settle({});
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(sent, [['room', big]]);
  env.addPendingFiles([big]);
  state.user = { username: 'bob' };
  settle({});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(sent.length, 1, 'a stale prompt cannot send on behalf of a new login');
  env.addPendingFiles([{ name: 'too-large.bin', size: max + 1 }]);
  assert.match(notices.at(-1), /8 GiB/);
  conversation.kind = 'group';
  env.addPendingFiles([big, { name: 'group-ordinary.bin', size: limit }]);
  assert.match(notices.at(-1), /群聊.*私聊/);
  assert.equal(prompts.length, 3, 'groups do not open the direct transfer dialog');
  assert.equal(state.pending.at(-1).name, 'group-ordinary.bin');
  console.log('PASS WiChat file selection threshold, cancellation and approved direct send');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
