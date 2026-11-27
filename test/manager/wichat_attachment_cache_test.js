const assert = require('node:assert/strict');
const { createAttachmentStore } = require('../../static/manager/wichat/wichat-attachments.js');

function memoryIndexedDB({ failWrite = false } = {}) {
  const records = new Map();
  let hasStore = false;
  return {
    records,
    open() {
      const request = {};
      queueMicrotask(() => {
        const database = {
          objectStoreNames: { contains: name => name === 'attachments' && hasStore },
          createObjectStore() { hasStore = true; },
          transaction() {
            const transaction = {};
            transaction.objectStore = () => ({
              get(key) {
                const lookup = {};
                queueMicrotask(() => { lookup.result = records.get(key) || null; lookup.onsuccess?.(); });
                return lookup;
              },
              put(record) {
                queueMicrotask(() => {
                  if (failWrite) {
                    transaction.error = new Error('quota exceeded');
                    transaction.onerror?.();
                    return;
                  }
                  records.set(record.key, record);
                  transaction.oncomplete?.();
                });
              },
            });
            return transaction;
          },
        };
        request.result = database;
        if (!hasStore) request.onupgradeneeded?.();
        request.onsuccess?.();
      });
      return request;
    },
  };
}

async function run() {
  const idb = memoryIndexedDB();
  let fetchCount = 0;
  const store = createAttachmentStore({
    indexedDB: idb,
    fetch: async () => {
      fetchCount++;
      return { status: 200, ok: true, blob: async () => new Blob(['attachment'], { type: 'text/plain' }) };
    },
  });

  const first = await store.getOrFetch('alice', 'file-1', 'notes.txt', 'text/plain');
  assert.equal(first.saved, true);
  assert.equal(first.cached, false);
  const cached = await store.getOrFetch('alice', 'file-1', 'notes.txt', 'text/plain', true);
  assert.equal(cached.cached, true, 'an expired attachment remains readable from the local cache');
  assert.equal(fetchCount, 1, 'cached reads do not contact the server');

  await store.savePreviewData('alice','file-1',{kind:'office',sections:[{title:'第一页',blocks:[]}]});
  const preview = await store.getOrFetch('alice','file-1','notes.txt','text/plain',true);
  assert.equal(preview.previewData.sections[0].title,'第一页');
  assert.equal(await store.savePreviewData('bob','file-1',{kind:'office'}),false,'preview writes do not create another account cache');

  await store.getOrFetch('bob', 'file-1', 'notes.txt', 'text/plain');
  assert.equal(fetchCount, 2, 'local attachments are isolated by logged-in username');

  const unavailable = createAttachmentStore({ indexedDB: memoryIndexedDB(), fetch: async () => { throw new Error('must not fetch'); } });
  await assert.rejects(unavailable.getOrFetch('alice', 'expired-id', 'old.txt', 'text/plain', true), error => error.code === 'ATTACHMENT_EXPIRED');

  const gone = createAttachmentStore({
    indexedDB: memoryIndexedDB(),
    fetch: async () => ({ status: 410, ok: false }),
  });
  await assert.rejects(gone.getOrFetch('alice', 'gone-id', 'old.txt', 'text/plain'), error => error.code === 'ATTACHMENT_EXPIRED');

  const full = createAttachmentStore({
    indexedDB: memoryIndexedDB({ failWrite: true }),
    fetch: async () => ({ status: 200, ok: true, blob: async () => new Blob(['still readable']) }),
  });
  const uncached = await full.getOrFetch('alice', 'large-id', 'large.bin', 'application/octet-stream');
  assert.equal(uncached.saved, false, 'a storage quota failure is exposed while keeping the downloaded blob usable');
  assert.equal(await uncached.blob.text(), 'still readable');

  console.log('PASS WiChat per-user attachment cache and expiration behavior');
}

run().catch(error => { console.error(error); process.exitCode = 1; });
