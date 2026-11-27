const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

async function testClose(receiving) {
  let nextId = 0, release, closed = 0;
  const elements = new Map();
  const panel = {
    hidden: true,
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, { dataset: {}, removeAttribute() {} });
      return elements.get(selector);
    },
  };
  const actions = [];
  const window = {};
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, '../../static/manager/wichat/transfer-session.js'), 'utf8'), {
    window, WiChatTransferData: { randomId: () => String(++nextId) },
    setTimeout: () => 1, clearTimeout() {},
  });
  const session = window.createWiChatTransferSession({
    panel,
    ...(receiving ? { invitation: { id: 'invite', name: 'example.bin', size: 512 * 1024 ** 2 } } :
      { file: { name: 'example.bin', size: 512 * 1024 ** 2 } }),
    async exchange(payload) {
      actions.push(payload.action);
      if (payload.action === 'create') return { item: { name: 'example.bin', size: 512 * 1024 ** 2 } };
      if (payload.action === 'claim') return {};
      if (payload.action === 'poll') return { peer: null };
      return new Promise(resolve => { release = resolve; });
    },
    notify: text => assert.fail(text),
    onClose() { closed++; },
  });
  await session.start();
  assert.equal(panel.hidden, false);
  panel.querySelector('[data-transfer-cancel]').onclick();
  assert.equal(panel.hidden, true, 'one click hides the panel before server cleanup');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(actions, [receiving ? 'claim' : 'create', 'poll', 'cancel']);
  release({ cancelled: true });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(closed, 1);
}

async function testRemoteChannelError(cancelled) {
  const elements = new Map(), notices = [];
  const panel = { querySelector(selector) {
    if (!elements.has(selector)) elements.set(selector, { dataset: {}, removeAttribute() {} });
    return elements.get(selector);
  } };
  const window = {};
  const channel = { label: 'wichat-file-v1', ordered: true, maxRetransmits: null, maxPacketLifeTime: null, readyState: 'connecting' };
  let polls = 0;
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, '../../static/manager/wichat/transfer-session.js'), 'utf8'), {
    window, WiChatTransferData: { randomId: () => 'x', checkSdp: sdp => sdp },
    RTCPeerConnection: class {
      iceGatheringState = 'complete';
      localDescription = { sdp: 'offer' };
      createDataChannel() { return channel; }
      async setLocalDescription() {}
      close() {}
    },
    setTimeout: () => 1, clearTimeout() {},
  });
  const file = { name: 'example.bin', size: 512 * 1024 ** 2 };
  const session = window.createWiChatTransferSession({
    panel, file,
    async exchange({ action }) {
      if (action === 'create') return { item: { ...file, automatic: true } };
      if (action === 'poll') return ++polls === 1 ? { peer: 'peer' } : { cancelled };
      return {};
    },
    notify: text => notices.push(text),
    onClose() {},
  });
  await session.start();
  await new Promise(resolve => setImmediate(resolve));
  channel.onerror();
  channel.onclose();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(notices, [cancelled ? '对方已取消直连' : '直传通道出错']);
  assert.equal(polls, 2, 'simultaneous error and close share one status check');
}

(async () => {
  await testClose(false);
  await testClose(true);
  await testRemoteChannelError(true);
  await testRemoteChannelError(false);
  console.log('PASS WiChat cancellation and genuine channel errors are distinguished');
})().catch(error => { console.error(error); process.exitCode = 1; });
