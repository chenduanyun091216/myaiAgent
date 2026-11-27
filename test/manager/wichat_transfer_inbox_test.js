const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

(async () => {
  let heartbeat, starts = 0, badges = 0;
  const item = { id: 'a'.repeat(32), name: 'large.bin', conversation: 'room', automatic: true, busy: false };
  const notices = [];
  const container = { replaceChildren() {} };
  const document = { hidden: false, addEventListener() {} };
  const window = {
    RTCPeerConnection() {}, addEventListener() {},
    createWiChatTransferSession({ invitation }) {
      assert.equal(invitation, item);
      return { start() { starts++; } };
    },
  };
  const env = {
    window, document, crypto: { subtle: {} },
    WiChatTransferStorage: { available: () => true, sweep: async () => {} },
    setInterval(callback) { heartbeat = callback; return 1; },
    clearInterval() {}, clearTimeout() {},
  };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, '../../static/manager/wichat/transfers.js'), 'utf8'), env);
  const mount = window.mountWiChatTransfers({
    panel: {}, container,
    context: () => ({ username: 'bob', conversation: '' }),
    exchange: async () => assert.fail('discovery must work outside an open conversation'),
    inbox: async () => ({ items: [item] }),
    notify: text => notices.push(text),
    onUnread: () => badges++,
  });
  mount.refresh();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(mount.unread(), 1);
  assert.equal(mount.unread('room'), 1);
  assert.equal(badges, 1);
  assert.equal(starts, 1);
  assert.match(notices[0], /正在接收/);
  await heartbeat();
  assert.equal(starts, 1, 'duplicate heartbeats cannot start another transfer');
  mount.markSeen('room');
  await heartbeat();
  assert.equal(mount.unread(), 0, 'the same invite cannot restore a cleared unread badge');
  console.log('PASS WiChat private invite unread, auto-claim and duplicate suppression');
})().catch(error => { console.error(error); process.exitCode = 1; });
