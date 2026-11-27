/* Chromium's sandboxed temporary filesystem is available on ordinary HTTP. */
(() => {
  const directoryName = 'wichat-direct-transfer';
  const maxAge = 24 * 60 * 60 * 1000;
  const call = (target, method, ...args) => new Promise((resolve, reject) => target[method](...args, resolve, reject));

  async function directory(size) {
    const fs = await call(window, 'webkitRequestFileSystem', window.TEMPORARY, size);
    return call(fs.root, 'getDirectory', directoryName, { create: true });
  }

  async function sweep() {
    const root = await directory(0);
    const reader = root.createReader();
    for (;;) {
      const entries = await call(reader, 'readEntries');
      if (!entries.length) return;
      for (const entry of entries) {
        if (!entry.isFile || !/^[a-f0-9]{32}\.part$/.test(entry.name)) continue;
        try {
          const meta = await call(entry, 'getMetadata');
          if (Date.now() - meta.modificationTime.getTime() > maxAge) await call(entry, 'remove');
        } catch (_) { /* Another tab may have removed it. */ }
      }
    }
  }

  async function open(size) {
    let entry;
    try {
      const root = await directory(size);
      entry = await call(root, 'getFile', WiChatTransferData.randomId() + '.part', { create: true, exclusive: true });
      const writer = await call(entry, 'createWriter');
      let url = '', pending, removed = false;
      return {
        async write(bytes) {
          if (removed) throw new Error('本地临时文件已关闭');
          pending = new Promise((resolve, reject) => {
            writer.onwriteend = () => {
              if (writer.error) reject(writer.error);
              else resolve();
            };
            writer.write(new Blob([bytes]));
          });
          try { await pending; }
          catch (_) { throw new Error('写入本机失败，请检查浏览器存储空间'); }
          finally { pending = null; }
        },
        async close(cancelled) {
          const file = await call(entry, 'file');
          if (cancelled()) return null;
          if (file.size !== size) throw new Error('本地临时文件大小不一致');
          url = URL.createObjectURL(file);
          return url;
        },
        async discard() {
          if (removed) return;
          removed = true;
          // The data channel is already stopped. Drain the current write before removing its file.
          if (pending) await pending.catch(() => {});
          if (url) URL.revokeObjectURL(url);
          await call(entry, 'remove').catch(() => {});
        },
      };
    } catch (_) {
      if (entry) await call(entry, 'remove').catch(() => {});
      throw new Error('无法创建本地临时文件，请检查浏览器权限和可用磁盘空间');
    }
  }

  window.WiChatTransferStorage = { open, sweep, available: () => typeof window.webkitRequestFileSystem === 'function' };
})();
