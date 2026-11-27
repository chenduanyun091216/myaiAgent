(() => {
  const channel = 'myai-agent-studio-local-files';
  const pending = new Map();
  let probeResult = null;
  let probeExpiresAt = 0;
  let lastProbeError = null;

  function requestId() {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return [...bytes].map(value => value.toString(16).padStart(2, '0')).join('');
  }

  function bridgeError(value) {
    const error = new Error(value?.message || '本地文件扩展操作失败。');
    error.name = value?.name || 'Error';
    error.code = value?.code || '';
    return error;
  }

  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const message = event.data;
    if (!message || message.channel !== channel) return;
    if (message.type === 'ready') {
      probeResult = null;
      probeExpiresAt = 0;
      return;
    }
    if (!['pending', 'response'].includes(message.type)) return;
    const item = pending.get(message.requestId);
    if (!item) return;
    if (message.type === 'pending') return;
    clearTimeout(item.timer);
    pending.delete(message.requestId);
    if (!message.ok) item.reject(bridgeError(message.error));
    else item.resolve(message.data || {});
  });

  function call(operation, payload = {}, { timeout = 15000 } = {}) {
    const id = requestId();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        const error = new Error(operation === 'ping'
          ? '本地文件扩展未响应：请确认扩展已启用并允许访问当前站点；测试版可在扩展选项中重新保存当前地址，然后刷新页面。'
          : '本地文件扩展响应超时，请确认扩展已启用后重试。');
        error.code = 'LOCAL_FILE_BRIDGE_UNAVAILABLE';
        reject(error);
      }, timeout);
      pending.set(id, { resolve, reject, timer });
      window.postMessage({ channel, type: 'request', requestId: id, operation, payload }, location.origin);
    });
  }

  async function available({ force = false } = {}) {
    if (!force && Date.now() < probeExpiresAt) return probeResult;
    try {
      await call('ping', {}, { timeout: 3000 });
      probeResult = true;
      lastProbeError = null;
    } catch (error) {
      probeResult = false;
      lastProbeError = error;
    }
    probeExpiresAt = Date.now() + (probeResult ? 10000 : 1000);
    return probeResult;
  }

  function validateName(name) {
    const part = String(name || '');
    if (!part || part === '.' || part === '..' || part.includes('/') || part.includes('\\') || /[:*?"<>|]/.test(part)) {
      throw new Error('本地文件路径无效。');
    }
    return part;
  }

  function join(parent, name) {
    const part = validateName(name);
    return parent ? `${parent}/${part}` : part;
  }

  function bytesToBase64(value) {
    const bytes = value instanceof Uint8Array ? value : value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value);
    let binary = '';
    for (let offset = 0; offset < bytes.length; offset += 0x8000) binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    return btoa(binary);
  }

  function base64ToArrayBuffer(value) {
    const binary = atob(value || '');
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
    return bytes.buffer;
  }

  function makeFileHandle(agentId, userKey, bindingId, path, metadata = null, create = false) {
    let currentMetadata = metadata;
    let lastHash = '';
    const handle = {
      kind: 'file',
      name: path.split('/').pop(),
      bridgeAgentId: String(agentId),
      bridgeBindingId: bindingId,
      bridgePath: path,
      async getFile() {
        if (!currentMetadata) currentMetadata = await call('stat', { agentId, userKey, path, kind: 'file' });
        let content = null;
        return {
          name: currentMetadata.name || handle.name,
          size: currentMetadata.size || 0,
          lastModified: currentMetadata.lastModified || 0,
          async arrayBuffer() {
            if (!content) {
              const result = await call('read', { agentId, userKey, path });
              content = base64ToArrayBuffer(result.contentBase64);
              lastHash = result.sha256;
              this.__localBridgeHash = lastHash;
            }
            return content.slice(0);
          },
          async text() { return new TextDecoder().decode(await this.arrayBuffer()); },
        };
      },
      async createWritable(options = {}) {
        let data = null;
        return {
          async write(value) {
            if (value instanceof Blob) data = new Uint8Array(await value.arrayBuffer());
            else if (value instanceof Uint8Array) data = value;
            else if (value instanceof ArrayBuffer) data = new Uint8Array(value);
            else throw new TypeError('不支持的本地文件数据类型。');
          },
          async close() {
            if (!data) data = new Uint8Array();
            const expectedHash = Object.prototype.hasOwnProperty.call(options, 'expectedHash')
              ? options.expectedHash
              : (lastHash || (create ? '' : undefined));
            const result = await call('write', { agentId, userKey, path, contentBase64: bytesToBase64(data), expectedHash });
            lastHash = result.sha256;
            currentMetadata = null;
          },
          async abort() { data = null; },
        };
      },
    };
    return handle;
  }

  function makeDirectoryHandle(agentId, userKey, bindingId, path, name) {
    return {
      kind: 'directory',
      name,
      bridgeAgentId: String(agentId),
      bridgeBindingId: bindingId,
      bridgePath: path,
      async queryPermission() {
        const result = await call('permission', { agentId, userKey });
        return result.permission;
      },
      async requestPermission() {
        await call('request-permission', { agentId, userKey }, { timeout: 120000 });
        return 'granted';
      },
      async *entries() {
        const result = await call('list', { agentId, userKey, path });
        for (const entry of result.entries || []) {
          const childPath = join(path, entry.name);
          yield [entry.name, entry.kind === 'directory'
            ? makeDirectoryHandle(agentId, userKey, bindingId, childPath, entry.name)
            : makeFileHandle(agentId, userKey, bindingId, childPath, entry, false)];
        }
      },
      async getDirectoryHandle(childName, options = {}) {
        const childPath = join(path, childName);
        if (options.create) await call('mkdir', { agentId, userKey, path: childPath });
        else await call('stat', { agentId, userKey, path: childPath, kind: 'directory' });
        return makeDirectoryHandle(agentId, userKey, bindingId, childPath, childName);
      },
      async getFileHandle(childName, options = {}) {
        const childPath = join(path, childName);
        let metadata = null;
        try { metadata = await call('stat', { agentId, userKey, path: childPath, kind: 'file' }); }
        catch (error) { if (!options.create || error.name !== 'NotFoundError') throw error; }
        return makeFileHandle(agentId, userKey, bindingId, childPath, metadata, Boolean(options.create && !metadata));
      },
      async removeEntry(childName, options = {}) {
        return call('remove', { agentId, userKey, path: join(path, childName), recursive: Boolean(options.recursive), expectedHash: options.expectedHash });
      },
      async isSameEntry(other) { return Boolean(other?.bridgeBindingId === bindingId && other?.bridgePath === path); },
    };
  }

  async function getBinding(agentId, userKey) {
    if (!await available()) return null;
    const result = await call('get-binding', { agentId, userKey });
    if (!result.bound) return null;
    return makeDirectoryHandle(String(agentId), userKey, `agent:${agentId}`, '', result.name);
  }

  window.AgentStudioLocalFileBridge = {
    available,
    getLastError() { return lastProbeError; },
    async selectDirectory(pendingId, userKey) {
      const result = await call('select-directory', { pendingId, userKey }, { timeout: 180000 });
      return { ...result, bridgePending: true, bridgeBindingId: result.bindingId };
    },
    getBinding,
    async getFingerprintCache(agentId, userKey) {
      return call('fingerprints-read', { agentId, userKey });
    },
    async saveFingerprintCache(agentId, userKey, files, checkedAt) {
      return call('fingerprints-write', { agentId, userKey, files, checkedAt });
    },
    async bindPending(agentId, pendingId, userKey) { return call('bind-pending', { agentId, pendingId, userKey }); },
    async discardPending(pendingId) { if (await available()) return call('discard-pending', { pendingId }); },
    async unbind(agentId, userKey) { if (await available()) return call('unbind', { agentId, userKey }); },
  };
})();
