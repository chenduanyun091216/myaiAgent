importScripts('storage.js');

const APP_ORIGIN = 'http://127.0.0.1:28091';
const ALLOW_CUSTOM_ORIGIN = true;
const APP_PATH = '/myai/manager';

function fail(message, name = 'Error', code = '') {
  return { ok: false, error: { name, message, code } };
}

async function checkAppSender(sender) {
  try {
    const url = new URL(sender.url || '');
    if (url.pathname !== APP_PATH && !url.pathname.startsWith(`${APP_PATH}/`)) return false;
    if (url.origin === APP_ORIGIN) return true;
    if (!ALLOW_CUSTOM_ORIGIN) return false;
    const settings = await chrome.storage.local.get('customAppOrigin');
    if (url.origin !== settings.customAppOrigin) return false;
    return chrome.permissions.contains({ origins: [`${url.origin}/*`] });
  } catch (_) {
    return false;
  }
}

function pathParts(path, allowRoot = false) {
  if (allowRoot && path === '') return [];
  if (typeof path !== 'string' || !path || path.length > 512 || path.startsWith('/') || path.includes('\\')) {
    throw Object.assign(new Error('本地文件路径无效。'), { name: 'SecurityError' });
  }
  const parts = path.split('/');
  if (parts.some(part => !part || part === '.' || part === '..' || /[:*?"<>|]/.test(part))) {
    throw Object.assign(new Error('本地文件路径包含不允许的部分。'), { name: 'SecurityError' });
  }
  return parts;
}

function bytesToBase64(bytes) {
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
}

function base64ToBytes(value) {
  const binary = atob(String(value || ''));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

async function sha256(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('');
}

function ownerKey(userKey) {
  const owner = String(userKey || '');
  if (!owner || owner.length > 128 || owner.trim() !== owner || /[\u0000-\u001f\u007f]/.test(owner)) {
    throw Object.assign(new Error('当前登录用户无效。'), { name: 'SecurityError' });
  }
  return encodeURIComponent(owner);
}

function bindingKey(agentId, userKey) {
  if (!/^\d+$/.test(String(agentId))) throw Object.assign(new Error('Agent 标识无效。'), { name: 'SecurityError' });
  return `agent:${ownerKey(userKey)}:${agentId}`;
}

function fingerprintCacheKey(agentId, userKey) {
  return `fingerprints:${bindingKey(agentId, userKey)}`;
}

function normalizeFingerprintCache(files) {
  if (!Array.isArray(files) || files.length > 1000) throw Object.assign(new Error('本地文件指纹缓存无效。'), { name: 'SecurityError' });
  const normalized = [];
  const paths = new Set();
  for (const item of files) {
    if (!item || typeof item.path !== 'string' || !/^[a-f0-9]{64}$/.test(String(item.hash || '')) ||
        !Number.isSafeInteger(item.size) || item.size < 0 || item.size > 64 * 1024 * 1024 ||
        !Number.isFinite(item.modified) || item.modified < 0) {
      throw Object.assign(new Error('本地文件指纹缓存条目无效。'), { name: 'SecurityError' });
    }
    const path = pathParts(item.path).join('/');
    if (paths.has(path)) throw Object.assign(new Error('本地文件指纹缓存包含重复路径。'), { name: 'SecurityError' });
    paths.add(path);
    normalized.push({ path, hash: item.hash, size: item.size, modified: item.modified });
  }
  return normalized;
}

function normalizeFingerprintRecord(record) {
  const value = Array.isArray(record) ? { files: record, checkedAt: 0 } : record;
  if (!value || !Number.isSafeInteger(value.checkedAt) || value.checkedAt < 0 || value.checkedAt > Date.now() + 60000) {
    throw Object.assign(new Error('本地文件完整校验时间无效。'), { name: 'SecurityError' });
  }
  return { files: normalizeFingerprintCache(value.files), checkedAt: value.checkedAt };
}

async function getBinding(agentId, userKey) {
  const key = bindingKey(agentId, userKey);
  const binding = await JxaiLocalFileStorage.read(key);
  if (!binding?.handle) throw Object.assign(new Error('尚未绑定本地项目文件夹。'), { code: 'NOT_BOUND' });
  const permission = await binding.handle.queryPermission({ mode: 'readwrite' });
  if (permission !== 'granted') throw Object.assign(new Error('本地目录权限需要恢复，请在 Agent 配置中重新授权。'), { code: 'PERMISSION_REQUIRED' });
  return binding;
}

async function directoryAt(root, path, create = false) {
  let current = root;
  for (const part of pathParts(path, true)) current = await current.getDirectoryHandle(part, { create });
  return current;
}

async function fileAt(root, path, create = false) {
  const parts = pathParts(path);
  const parent = await directoryAt(root, parts.slice(0, -1).join('/'), create);
  return parent.getFileHandle(parts[parts.length - 1], { create });
}

async function stat(agentId, userKey, path, kind) {
  const binding = await getBinding(agentId, userKey);
  const parts = pathParts(path);
  if (kind === 'directory') {
    const handle = await directoryAt(binding.handle, path);
    return { kind: 'directory', name: handle.name || parts.at(-1) || binding.name };
  }
  const handle = await fileAt(binding.handle, path);
  const file = await handle.getFile();
  return { kind: 'file', name: file.name, size: file.size, lastModified: file.lastModified };
}

async function list(agentId, userKey, path) {
  const binding = await getBinding(agentId, userKey);
  const directory = await directoryAt(binding.handle, path || '');
  const handles = [];
  for await (const [name, handle] of directory.entries()) handles.push({ name, handle });
  const entries = [];
  for (let offset = 0; offset < handles.length; offset += 32) {
    const batch = await Promise.all(handles.slice(offset, offset + 32).map(async ({ name, handle }) => {
      if (handle.kind === 'directory') return { name, kind: 'directory' };
      const file = await handle.getFile();
      return { name, kind: 'file', size: file.size, lastModified: file.lastModified };
    }));
    entries.push(...batch);
  }
  return { entries };
}

async function readFile(agentId, userKey, path) {
  const binding = await getBinding(agentId, userKey);
  const handle = await fileAt(binding.handle, path);
  const file = await handle.getFile();
  const bytes = new Uint8Array(await file.arrayBuffer());
  return { name: file.name, size: file.size, lastModified: file.lastModified, contentBase64: bytesToBase64(bytes), sha256: await sha256(bytes) };
}

async function writeFile(agentId, userKey, path, contentBase64, expectedHash) {
  if (typeof expectedHash !== 'string') throw Object.assign(new Error('本地写入必须携带已读取版本的哈希。'), { name: 'SecurityError', code: 'WRITE_PRECONDITION_REQUIRED' });
  const binding = await getBinding(agentId, userKey);
  const bytes = base64ToBytes(contentBase64);
  const parts = pathParts(path);
  const parent = await directoryAt(binding.handle, parts.slice(0, -1).join('/'), true);
  const filename = parts[parts.length - 1];
  let current = null;
  try { current = await parent.getFileHandle(filename); }
  catch (error) { if (error.name !== 'NotFoundError') throw error; }
  const currentHash = current ? await sha256(new Uint8Array(await (await current.getFile()).arrayBuffer())) : '';
  if (typeof expectedHash === 'string' && currentHash !== expectedHash) {
    throw Object.assign(new Error('本地文件在写入前已变化，未覆盖。'), { name: 'ConflictError', code: 'LOCAL_VERSION_CHANGED' });
  }
  const target = current || await parent.getFileHandle(filename, { create: true });
  const writable = await target.createWritable();
  try {
    await writable.write(bytes);
    await writable.close();
  } catch (error) {
    await writable.abort?.();
    throw error;
  }
  const writtenHash = await sha256(new Uint8Array(await (await target.getFile()).arrayBuffer()));
  if (writtenHash !== await sha256(bytes)) throw Object.assign(new Error('写入后本地文件校验失败。'), { name: 'ConflictError', code: 'WRITE_VERIFY_FAILED' });
  return { sha256: writtenHash };
}

async function removeEntry(agentId, userKey, path, recursive = false, expectedHash = undefined) {
  const binding = await getBinding(agentId, userKey);
  const parts = pathParts(path);
  const parent = await directoryAt(binding.handle, parts.slice(0, -1).join('/'));
  const name = parts[parts.length - 1];
  if (typeof expectedHash === 'string') {
    const file = await parent.getFileHandle(name);
    const actual = await sha256(new Uint8Array(await (await file.getFile()).arrayBuffer()));
    if (actual !== expectedHash) throw Object.assign(new Error('本地文件在删除前已变化，未删除。'), { name: 'ConflictError', code: 'LOCAL_VERSION_CHANGED' });
  } else {
    if (recursive) throw Object.assign(new Error('扩展不允许递归删除本地目录。'), { name: 'SecurityError' });
    let directory;
    try { directory = await parent.getDirectoryHandle(name); }
    catch (error) {
      if (error.name === 'TypeMismatchError') throw Object.assign(new Error('删除文件必须携带已读取版本的哈希。'), { name: 'SecurityError', code: 'DELETE_PRECONDITION_REQUIRED' });
      throw error;
    }
    for await (const _ of directory.entries()) throw Object.assign(new Error('目录中仍有文件，未删除。'), { name: 'InvalidModificationError' });
  }
  await parent.removeEntry(name, { recursive: false });
  return { removed: true };
}

async function ensureDirectory(agentId, userKey, path) {
  const binding = await getBinding(agentId, userKey);
  await directoryAt(binding.handle, path, true);
  return { created: true };
}

async function route(operation, payload) {
  switch (operation) {
    case 'ping': return { available: true };
    case 'select-directory': {
      if (!/^[\w-]{16,80}$/.test(String(payload.pendingId || ''))) throw Object.assign(new Error('目录绑定请求无效。'), { name: 'SecurityError' });
      ownerKey(payload.userKey);
      await JxaiLocalFileStorage.cleanupStalePending();
      const senderTabId = payload.tabId;
      const requestId = payload.requestId;
      if (!Number.isInteger(senderTabId) || typeof requestId !== 'string') throw Object.assign(new Error('目录绑定请求已失效。'), { name: 'SecurityError' });
      const url = new URL(chrome.runtime.getURL('directory.html'));
      url.searchParams.set('mode', 'select');
      url.searchParams.set('pendingId', payload.pendingId);
      url.searchParams.set('userKey', payload.userKey);
      url.searchParams.set('requestId', requestId);
      url.searchParams.set('tabId', String(senderTabId));
      await chrome.tabs.create({ url: url.href, active: true });
      return { pending: true };
    }
    case 'request-permission': {
      const key = bindingKey(payload.agentId, payload.userKey);
      if (!(await JxaiLocalFileStorage.read(key))?.handle) throw Object.assign(new Error('尚未绑定本地项目文件夹。'), { code: 'NOT_BOUND' });
      const url = new URL(chrome.runtime.getURL('directory.html'));
      url.searchParams.set('mode', 'permission');
      url.searchParams.set('agentId', String(payload.agentId));
      url.searchParams.set('userKey', payload.userKey);
      url.searchParams.set('requestId', payload.requestId);
      url.searchParams.set('tabId', String(payload.tabId));
      await chrome.tabs.create({ url: url.href, active: true });
      return { pending: true };
    }
    case 'get-binding': {
      const binding = await JxaiLocalFileStorage.read(bindingKey(payload.agentId, payload.userKey));
      if (!binding?.handle) return { bound: false };
      return { bound: true, name: binding.name || binding.handle.name, permission: await binding.handle.queryPermission({ mode: 'readwrite' }) };
    }
    case 'bind-pending': {
      if (!/^\d+$/.test(String(payload.agentId || '')) || !/^[\w-]{16,80}$/.test(String(payload.pendingId || ''))) throw Object.assign(new Error('目录绑定信息无效。'), { name: 'SecurityError' });
      const key = bindingKey(payload.agentId, payload.userKey);
      if ((await JxaiLocalFileStorage.read(key))?.handle) throw Object.assign(new Error('工作型智能体创建后不能更换项目文件夹；请新建智能体。'), { name: 'SecurityError', code: 'BINDING_IMMUTABLE' });
      const pending = await JxaiLocalFileStorage.read(`pending:${payload.pendingId}`);
      if (!pending?.handle) throw Object.assign(new Error('待绑定的本地目录已失效，请重新选择。'), { code: 'PENDING_BINDING_MISSING' });
      if (pending.userKey !== payload.userKey) throw Object.assign(new Error('当前登录用户与目录选择时不一致，请重新选择目录。'), { name: 'SecurityError', code: 'USER_MISMATCH' });
      const record = { handle: pending.handle, name: pending.name, userKey: payload.userKey };
      await JxaiLocalFileStorage.remove(fingerprintCacheKey(payload.agentId, payload.userKey));
      await JxaiLocalFileStorage.write(key, record);
      await JxaiLocalFileStorage.remove(`pending:${payload.pendingId}`);
      return { bound: true, name: record.name };
    }
    case 'discard-pending':
      if (!/^[\w-]{16,80}$/.test(String(payload.pendingId || ''))) throw Object.assign(new Error('目录绑定信息无效。'), { name: 'SecurityError' });
      await JxaiLocalFileStorage.remove(`pending:${payload.pendingId}`);
      return { discarded: true };
    case 'unbind':
      await JxaiLocalFileStorage.remove(bindingKey(payload.agentId, payload.userKey));
      await JxaiLocalFileStorage.remove(fingerprintCacheKey(payload.agentId, payload.userKey));
      return { bound: false };
    case 'permission': {
      const binding = await JxaiLocalFileStorage.read(bindingKey(payload.agentId, payload.userKey));
      if (!binding?.handle) return { permission: 'denied', bound: false };
      return { permission: await binding.handle.queryPermission({ mode: 'readwrite' }), bound: true };
    }
    case 'list': return list(payload.agentId, payload.userKey, payload.path || '');
    case 'fingerprints-read': {
      await getBinding(payload.agentId, payload.userKey);
      const record = await JxaiLocalFileStorage.read(fingerprintCacheKey(payload.agentId, payload.userKey));
      if (!record) return { cached: false, files: [], checkedAt: 0 };
      try { return { cached: true, ...normalizeFingerprintRecord(record) }; }
      catch (_) {
        await JxaiLocalFileStorage.remove(fingerprintCacheKey(payload.agentId, payload.userKey));
        return { cached: false, files: [], checkedAt: 0 };
      }
    }
    case 'fingerprints-write': {
      await getBinding(payload.agentId, payload.userKey);
      const files = normalizeFingerprintCache(payload.files);
      const checkedAt = payload.checkedAt || 0;
      const record = normalizeFingerprintRecord({ files, checkedAt });
      await JxaiLocalFileStorage.write(fingerprintCacheKey(payload.agentId, payload.userKey), record);
      return { cached: true, count: files.length };
    }
    case 'stat': return stat(payload.agentId, payload.userKey, payload.path, payload.kind);
    case 'read': return readFile(payload.agentId, payload.userKey, payload.path);
    case 'write': return writeFile(payload.agentId, payload.userKey, payload.path, payload.contentBase64, payload.expectedHash);
    case 'remove': return removeEntry(payload.agentId, payload.userKey, payload.path, payload.recursive, payload.expectedHash);
    case 'mkdir': return ensureDirectory(payload.agentId, payload.userKey, payload.path);
    default: throw Object.assign(new Error('本地文件扩展不支持此操作。'), { name: 'SecurityError' });
  }
}

async function completeDirectoryMessage(message, sender) {
  if (!sender.url?.startsWith(chrome.runtime.getURL('directory.html'))) return;
  const tabId = Number(message.tabId);
  if (!Number.isInteger(tabId) || typeof message.requestId !== 'string') return;
  let delivered = false;
  try {
    await chrome.tabs.sendMessage(tabId, {
      source: 'agent-studio-extension-event',
      requestId: message.requestId,
      response: message.response,
    });
    delivered = true;
  } catch (_) {}
  if (!delivered && message.response?.data?.bindingId) {
    try { await JxaiLocalFileStorage.remove(`pending:${message.response.data.bindingId}`); } catch (_) {}
  }
  try { await chrome.tabs.remove(sender.tab.id); } catch (_) {}
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.source === 'agent-studio-directory') {
    completeDirectoryMessage(message, sender).then(() => sendResponse({ ok: true })).catch(() => sendResponse(fail('无法返回 Agent Studio 页面。')));
    return true;
  }
  if (message?.source !== 'agent-studio-page') {
    sendResponse(fail('不允许此网页访问本地项目目录。', 'SecurityError', 'ORIGIN_NOT_ALLOWED'));
    return false;
  }
  const payload = { ...(message.payload || {}), requestId: message.requestId, tabId: sender.tab?.id };
  checkAppSender(sender).then(allowed => {
    if (!allowed) {
      sendResponse(fail('不允许此网页访问本地项目目录。', 'SecurityError', 'ORIGIN_NOT_ALLOWED'));
      return;
    }
    route(message.operation, payload).then(data => sendResponse(data?.pending ? data : { ok: true, data })).catch(error => {
      sendResponse(fail(error.message || '本地文件操作失败。', error.name || 'Error', error.code || ''));
    });
  }).catch(error => {
    sendResponse(fail(error.message || '无法校验网页来源。', 'SecurityError', 'ORIGIN_NOT_ALLOWED'));
  });
  return true;
});

// Reconcile on every worker start: reloading an unpacked extension can lose dynamic scripts.
let registrationRecovery = null;
function restoreCustomSiteScript() {
  if (!ALLOW_CUSTOM_ORIGIN) return Promise.resolve();
  if (registrationRecovery) return registrationRecovery;
  registrationRecovery = (async () => {
    const settings = await chrome.storage.local.get('customAppOrigin');
    const origin = settings.customAppOrigin;
    if (!origin || origin === APP_ORIGIN) return;
    const url = new URL(origin);
    if (!['http:', 'https:'].includes(url.protocol) || url.origin !== origin) return;
    if (!await chrome.permissions.contains({ origins: [`${origin}/*`] })) return;
    let hash = 2166136261;
    for (const character of origin) {
      hash ^= character.charCodeAt(0);
      hash = Math.imul(hash, 16777619);
    }
    const id = `myai-agent-studio-custom-${(hash >>> 0).toString(16)}`;
    if ((await chrome.scripting.getRegisteredContentScripts({ ids: [id] })).length) return;
    await chrome.scripting.registerContentScripts([{
      id,
      matches: [`${origin}${APP_PATH}*`],
      js: ['content-script.js'],
      runAt: 'document_start',
      persistAcrossSessions: true,
    }]);
  })().catch(() => {
    console.warn('Agent Studio 测试站点桥接恢复失败，请在扩展选项中重新保存测试地址。');
  }).finally(() => { registrationRecovery = null; });
  return registrationRecovery;
}

chrome.runtime.onInstalled.addListener(restoreCustomSiteScript);
chrome.runtime.onStartup.addListener(restoreCustomSiteScript);
restoreCustomSiteScript();
