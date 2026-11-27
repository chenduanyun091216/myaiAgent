const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const transferSource = path.resolve(__dirname, '../../static/manager/wichat/transfer-data.js');
require(transferSource);

const protocol = WiChatTransferData;
const fingerprint = byte => 'v=0\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\na=fingerprint:sha-256 ' +
  Array(32).fill(byte).join(':') + '\r\n';

function channels(rewrite) {
  const pair = [0, 1].map(index => ({
    bufferedAmount: 0,
    send(message) {
      setImmediate(() => pair[1 - index].onmessage({ data: rewrite(index, message) }));
    },
  }));
  return pair;
}

async function roundTrip(contents, corrupt = false, receiverProtocol = protocol) {
  let changed = false;
  const [tx, rx] = channels((index, message) => {
    if (corrupt && index === 0 && !changed && message instanceof ArrayBuffer) {
      changed = true;
      const bytes = new Uint8Array(message.slice(0));
      bytes[0] ^= 1;
      return bytes.buffer;
    }
    return message;
  });
  const item = { name: 'test.bin', size: contents.length };
  const file = new Blob([contents]);
  let written = 0, senderProgress = 0, closed = false, committed = false, senderDone = false;
  let receiverDone, sender, receiver;
  const finished = new Promise((resolve, reject) => {
    receiverDone = resolve;
    sender = protocol.transfer(tx, {
      file, item, chunk: protocol.CHUNK,
      onProgress(bytes) {
        assert(bytes <= written, 'sender progress must lag local writes');
        senderProgress = bytes;
      },
      onDone() { senderDone = true; },
      onError: reject,
    });
    receiver = receiverProtocol.transfer(rx, {
      item,
      writer: {
        async write(bytes) {
          if (!corrupt) assert.deepEqual(Buffer.from(bytes), contents.subarray(written, written + bytes.byteLength));
          written += bytes.byteLength;
        },
        async close() { closed = true; },
      },
      onProgress() {},
      onSaved() { assert(closed); committed = true; },
      onDone: resolve,
      onError: reject,
    });
  });
  const timeout = setTimeout(() => receiverDone('timeout'), 5000);
  try {
    // No bytes before both users confirm.
    sender.confirm();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(written, 0);
    receiver.confirm();
    if (corrupt) {
      await assert.rejects(finished, /校验值/);
      assert.equal(closed, false);
      assert.equal(senderDone, false);
    } else {
      assert.equal(await finished, undefined);
      assert.equal(written, contents.length);
      assert.equal(senderProgress, written);
      assert(committed && senderDone);
    }
  } finally {
    clearTimeout(timeout);
    sender.stop();
    receiver.stop();
  }
}

(async () => {
  const offer = fingerprint('11'), answer = fingerprint('22');
  assert.notEqual(await protocol.connectionCode(offer, answer), await protocol.connectionCode(offer, fingerprint('12')));
  assert.throws(() => protocol.checkSdp(offer + 'a=candidate:1 1 udp 42 x 9 typ relay\r\n'), /中继/);
  await assert.rejects(protocol.checkDirect({ async getStats() { return new Map(); } }), /无法确认/);
  const blob = Buffer.from(Array.from({ length: 2_100_003 }, (_, index) => index % 251));
  await roundTrip(blob);
  await roundTrip(blob, true);
  await roundTrip(Buffer.alloc(0));
  {
    const frames = [];
    const channel = { send(frame) { frames.push(JSON.parse(frame).type); } };
    let settle, saved = false;
    const item = { name: 'test.bin', size: 0 };
    const receiver = protocol.transfer(channel, {
      item, writer: { close: () => new Promise(resolve => { settle = resolve; }) },
      onSaved() { saved = true; }, onError: error => { throw error; },
    });
    receiver.confirm();
    channel.onmessage({ data: JSON.stringify({ type: 'ready', ...item }) });
    channel.onmessage({ data: JSON.stringify({ type: 'end', size: 0, hash: '0'.repeat(64) }) });
    await new Promise(resolve => setImmediate(resolve));
    receiver.stop();
    settle();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(saved, false, 'cancelling during finalization must not trigger a download');
    assert.deepEqual(frames, ['ready']);
  }
  const vendor = path.resolve(__dirname, '../../static/manager/vendor/crypto-js-4.2.0');
  const http = vm.createContext({
    ArrayBuffer, Blob, DataView, Uint8Array, TextEncoder,
    crypto: { getRandomValues: bytes => crypto.getRandomValues(bytes) },
  });
  for (const filename of ['core.js', 'sha256.js']) {
    vm.runInContext(fs.readFileSync(path.join(vendor, filename), 'utf8'), http);
  }
  vm.runInContext(fs.readFileSync(transferSource, 'utf8'), http);
  assert.match(http.WiChatTransferData.randomId(), /^[a-f0-9]{32}$/);
  assert.equal(await http.WiChatTransferData.connectionCode(offer, answer), await protocol.connectionCode(offer, answer));
  await roundTrip(blob, false, http.WiChatTransferData);
  console.log('WiChat transfer checksum, write credit, verification and receipt passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
