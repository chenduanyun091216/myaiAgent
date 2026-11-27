const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

async function discardDuringWrite(fails) {
  let removed = false, aborted = false;
  const writer = {
    WRITING: 1, readyState: 1,
    write() {},
    abort() { aborted = true; },
  };
  const entry = {
    createWriter(resolve) { resolve(writer); },
    remove(resolve) { removed = true; resolve(); },
  };
  const root = { getDirectory(_name, _options, resolve) {
    resolve({ getFile(_name, _options, done) { done(entry); } });
  } };
  const window = { webkitRequestFileSystem(_type, _size, resolve) { resolve({ root }); } };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, '../../static/manager/wichat/transfer-storage.js'), 'utf8'), {
    window, WiChatTransferData: { randomId: () => 'a'.repeat(32) }, Blob,
  });
  const storage = await window.WiChatTransferStorage.open(1);
  const write = storage.write(new Uint8Array([1])).catch(error => error);
  const cleanup = storage.discard();
  assert.equal(aborted, false, 'cancelling must let the in-flight native write settle');
  if (fails) {
    writer.error = new Error('disk write failed');
    writer.onerror?.();
  }
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(removed, false, 'the file must stay until the native write finishes');
  writer.readyState = 2;
  writer.onwriteend();
  assert.equal(Boolean(await write), fails);
  await cleanup;
  assert.equal(removed, true);
}

(async () => {
  await discardDuringWrite(false);
  await discardDuringWrite(true);
  console.log('PASS WiChat discards only after the in-flight native write completes');
})().catch(error => { console.error(error); process.exitCode = 1; });
