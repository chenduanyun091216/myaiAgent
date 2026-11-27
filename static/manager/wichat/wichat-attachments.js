(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.WiChatAttachments = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  const DB_NAME = 'jxai-wichat-attachments';
  const STORE_NAME = 'attachments';

  function attachmentKey(username, fileId) {
    return JSON.stringify([String(username || ''), String(fileId || '')]);
  }

  function expiredError() {
    const error = new Error('文件已过期');
    error.code = 'ATTACHMENT_EXPIRED';
    return error;
  }

  function createAttachmentStore(options = {}) {
    const indexedDB = options.indexedDB ?? globalThis.indexedDB;
    const fetchFile = options.fetch ?? globalThis.fetch;
    let databasePromise;

    function openDatabase() {
      if (!indexedDB) return Promise.reject(new Error('浏览器不支持本地附件存储'));
      if (databasePromise) return databasePromise;
      databasePromise = new Promise((resolve, reject) => {
        const request = indexedDB.open(DB_NAME, 1);
        request.onupgradeneeded = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains(STORE_NAME)) {
            database.createObjectStore(STORE_NAME, { keyPath: 'key' });
          }
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error || new Error('打开本地附件存储失败'));
        request.onblocked = () => reject(new Error('本地附件存储正在升级，请关闭其他管理台页面后重试'));
      }).catch(error => {
        databasePromise = null;
        throw error;
      });
      return databasePromise;
    }

    async function get(username, fileId) {
      const database = await openDatabase();
      return new Promise((resolve, reject) => {
        const request = database.transaction(STORE_NAME, 'readonly')
          .objectStore(STORE_NAME).get(attachmentKey(username, fileId));
        request.onsuccess = () => resolve(request.result || null);
        request.onerror = () => reject(request.error || new Error('读取本地附件失败'));
      });
    }

    async function put(record) {
      const database = await openDatabase();
      return new Promise((resolve, reject) => {
        const transaction = database.transaction(STORE_NAME, 'readwrite');
        transaction.objectStore(STORE_NAME).put(record);
        transaction.oncomplete = () => resolve(true);
        transaction.onerror = () => reject(transaction.error || new Error('保存本地附件失败'));
        transaction.onabort = () => reject(transaction.error || new Error('保存本地附件失败'));
      });
    }

    async function getOrFetch(username, fileId, name, type, expired = false) {
      try {
        const cached = await get(username, fileId);
        if (cached) return { ...cached, cached: true, saved: true };
      } catch (_) {
        if (expired) throw expiredError();
      }
      if (expired) throw expiredError();
      if (typeof fetchFile !== 'function') throw new Error('无法读取附件');
      const response = await fetchFile(
        `/myai/apijson/files/${encodeURIComponent(fileId)}/download`,
        { credentials: 'same-origin' },
      );
      if (response.status === 410) throw expiredError();
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || '读取附件失败');
      }
      const blob = await response.blob();
      const record = {
        key: attachmentKey(username, fileId),
        username: String(username || ''),
        fileId: String(fileId || ''),
        name: String(name || '聊天附件'),
        type: String(type || blob.type || 'application/octet-stream'),
        blob,
        cachedAt: Date.now(),
      };
      try {
        await put(record);
        return { ...record, cached: false, saved: true };
      } catch (cacheError) {
        return { ...record, cached: false, saved: false, cacheError };
      }
    }

    async function savePreviewText(username, fileId, previewText) {
      const record = await get(username, fileId);
      if (!record) return false;
      await put({ ...record, previewText: String(previewText || '') });
      return true;
    }

    async function savePreviewData(username, fileId, previewData) {
      const record = await get(username, fileId);
      if (!record) return false;
      await put({ ...record, previewData });
      return true;
    }

    return { get, put, getOrFetch, savePreviewText, savePreviewData };
  }

  const store = createAttachmentStore();
  return { attachmentKey, createAttachmentStore, expiredError, ...store };
});
