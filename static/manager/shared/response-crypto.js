/* AES API transport shared by Manager and standalone API pages. */
(function (root) {
  'use strict';
  const C = root.CryptoJS;
  const ECB = C.lib.BlockCipherMode.extend();
  ECB.Encryptor = ECB.extend({
    processBlock(words, offset) { this._cipher.encryptBlock(words, offset); }
  });
  ECB.Decryptor = ECB.extend({
    processBlock(words, offset) { this._cipher.decryptBlock(words, offset); }
  });
  const noPadding = {pad() {}, unpad() {}};
  const REQUEST_BYPASS_PATHS = new Set([
    '/myai/apijson/manager/login',
    '/myai/apijson/manager/register',
  ]);
  let activeKey;
  let managerSessionMode = false;
  let sessionKeyPromise = null;
  let sessionKeyGeneration = 0;

  function setKey(value) {
    const key = C.enc.Utf8.parse(String(value || ''));
    if (![16, 24, 32].includes(key.sigBytes)) {
      throw new Error('AES加密密钥必须是16、24或32个字节');
    }
    activeKey = key;
  }

  function clearKey() { activeKey = null; sessionKeyPromise = null; sessionKeyGeneration++; }

  async function loadSessionKey(nativeFetch = root.fetch.bind(root), refresh = false) {
    if (!managerSessionMode) return Boolean(activeKey);
    if (activeKey && !refresh) return true;
    if (sessionKeyPromise && !refresh) return sessionKeyPromise;
    const generation = ++sessionKeyGeneration;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    const request = (async () => {
      const response = await nativeFetch('/myai/apijson/manager/session-crypto-key', {
        credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}, signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.authenticated !== true || typeof data.key !== 'string') {
        if (generation === sessionKeyGeneration) activeKey = null;
        return false;
      }
      if (generation !== sessionKeyGeneration) return false;
      setKey(data.key);
      return true;
    })();
    sessionKeyPromise = request.catch(error => {
      if (controller.signal.aborted) throw new Error('管理台会话密钥加载超时，请重试');
      throw error;
    }).finally(() => {
      clearTimeout(timer);
      if (generation === sessionKeyGeneration) sessionKeyPromise = null;
    });
    return sessionKeyPromise;
  }

  function decryptText(value, key = activeKey) {
    if (!key) throw new Error('响应解密密钥未配置，请刷新页面');
    const normalized = String(value).trim().replace(/ /g, '+').replace(/-/g, '+').replace(/_/g, '/');
    const bare = normalized.replace(/=+$/, '');
    if (!bare || !/^[A-Za-z0-9+/]+={0,2}$/.test(normalized) || bare.length % 4 === 1) {
      throw new Error('响应密文不是有效的Base64');
    }
    const encoded = bare + '='.repeat((4 - bare.length % 4) % 4);
    if (normalized.includes('=') && normalized !== encoded) throw new Error('响应密文的Base64填充无效');
    const ciphertext = C.enc.Base64.parse(encoded);
    if (!ciphertext.sigBytes || ciphertext.sigBytes % 16 || C.enc.Base64.stringify(ciphertext) !== encoded) {
      throw new Error('响应密文长度或Base64编码无效');
    }
    try {
      const words = C.AES.decrypt(C.lib.CipherParams.create({ciphertext}), key, {mode: ECB, padding: noPadding});
      const bytes = words.words;
      const byteAt = index => (bytes[index >>> 2] >>> (24 - (index % 4) * 8)) & 255;
      const count = byteAt(words.sigBytes - 1);
      if (count < 1 || count > 16 || count > words.sigBytes) throw new Error('padding');
      for (let i = words.sigBytes - count; i < words.sigBytes; i++) {
        if (byteAt(i) !== count) throw new Error('padding');
      }
      words.sigBytes -= count;
      words.clamp();
      return C.enc.Utf8.stringify(words);
    } catch (_) {
      throw new Error('响应解密失败：密钥不匹配或密文损坏，请刷新页面核对配置');
    }
  }

  function decryptJson(value, key) {
    const text = decryptText(value, key);
    try { JSON.parse(text); } catch (_) { throw new Error('解密后的响应不是有效的JSON'); }
    return text;
  }

  function encryptText(value, key = activeKey) {
    if (!key) throw new Error('请求加密密钥未配置，请刷新页面核对应用配置');
    const encrypted = C.AES.encrypt(C.enc.Utf8.parse(String(value)), key, {mode: ECB, padding: C.pad.Pkcs7});
    return encrypted.ciphertext.toString(C.enc.Base64);
  }

  function requestPathIsEncrypted(path, method) {
    const normalized = path.replace(/\/$/, '') || '/';
    if (!(normalized === '/myai/apijson' || normalized.startsWith('/myai/apijson/')) || REQUEST_BYPASS_PATHS.has(normalized)) return false;
    if (normalized === '/myai/apijson/manager/users' && method === 'POST') return false;
    if (/^\/myai\/apijson\/manager\/users\/[^/]+$/.test(normalized) && method === 'PUT') return false;
    return true;
  }

  function jsonContentType(value) {
    const mediaType = String(value || '').split(';', 1)[0].trim().toLowerCase();
    return mediaType === 'application/json' || mediaType.endsWith('+json');
  }

  function encryptRequestBody(text, key = activeKey) {
    return encryptText(text, key);
  }

  async function prepareSwaggerRequest(request) {
    const url = new URL(request.url, root.location.href);
    const headers = new Headers(request.headers || {});
    if (url.origin !== root.location.origin
        || !(url.pathname === '/myai/apijson' || url.pathname.startsWith('/myai/apijson/'))) return request;
    headers.delete('X-Request-Encrypted');
    request.headers = Object.fromEntries(headers.entries());
    // Keep editor/Curl plaintext and preserve the response envelope for display.
    // The shared fetch wrapper still encrypts the actual request body.
    request.__jxaiSwaggerDisplay = true;
    return request;
  }

  function decryptSwaggerResponse(response) {
    const headers = new Headers(response.headers || {});
    if (headers.get('X-Data-Encrypted')?.toUpperCase() !== 'AES') return response;
    if (response.url) {
      const url = new URL(response.url, root.location.href);
      if (url.origin !== root.location.origin || !(url.pathname === '/myai/apijson' || url.pathname.startsWith('/myai/apijson/'))) return response;
    }
    if (typeof response.text === 'string') {
      try {
        const parsedText = JSON.parse(response.text);
        if (!parsedText || typeof parsedText.data !== 'string') return response;
      } catch (_) { return response; }
    }
    const source = response.body ?? response.data;
    let envelope = source;
    if (typeof source === 'string') {
      try { envelope = JSON.parse(source); } catch (_) { return response; }
    }
    if (!envelope || typeof envelope.data !== 'string' || typeof envelope.success !== 'boolean') return response;
    envelope.data = JSON.parse(decryptJson(envelope.data));
    response.body = envelope;
    response.data = envelope;
    response.text = JSON.stringify(envelope);
    return response;
  }

  function sseTransform(key) {
    const decoder = new TextDecoder('utf-8', {fatal: true});
    const encoder = new TextEncoder();
    let buffer = '', lines = [];
    function event(controller) {
      const data = [], fields = [];
      for (const line of lines) {
        const colon = line.indexOf(':');
        const field = colon < 0 ? line : line.slice(0, colon);
        if (field === 'data') {
          const value = colon < 0 ? '' : line.slice(colon + 1);
          data.push(value.startsWith(' ') ? value.slice(1) : value);
        } else fields.push(line);
      }
      lines = [];
      if (data.length) {
        const text = decryptText(data.join('\n'), key);
        if (text && text !== '[DONE]') {
          try { JSON.parse(text); } catch (_) { throw new Error('解密后的SSE data不是有效的JSON'); }
        }
        for (const line of text.split('\n')) fields.push('data: ' + line);
      }
      controller.enqueue(encoder.encode(fields.join('\n') + '\n\n'));
    }
    function consume(controller, final) {
      while (buffer) {
        const index = buffer.search(/[\r\n]/);
        if (index < 0 || (!final && buffer.slice(index) === '\r')) break;
        const width = buffer.slice(index, index + 2) === '\r\n' ? 2 : 1;
        const line = buffer.slice(0, index);
        buffer = buffer.slice(index + width);
        if (line) lines.push(line); else event(controller);
      }
      if (final && (buffer || lines.length)) {
        if (buffer) lines.push(buffer);
        buffer = '';
        event(controller);
      }
    }
    return new TransformStream({
      transform(chunk, controller) { buffer += decoder.decode(chunk, {stream: true}); consume(controller, false); },
      flush(controller) { buffer += decoder.decode(); consume(controller, true); }
    });
  }

  function decodedResponse(original, body, mediaType) {
    const headers = new Headers(original.headers);
    for (const name of ['content-length', 'etag', 'content-md5', 'digest']) headers.delete(name);
    headers.delete('X-Data-Encrypted');
    headers.set('Content-Type', mediaType);
    const response = new Response(body, {status: original.status, statusText: original.statusText, headers});
    for (const name of ['url', 'redirected', 'type']) {
      Object.defineProperty(response, name, {value: original[name]});
    }
    return response;
  }

  function install(value, useManagerSession = false) {
    // An old persisted key must not disable unrelated page features.
    managerSessionMode = useManagerSession === true;
    if (managerSessionMode) activeKey = null;
    else {
      try { setKey(value); } catch (_) { activeKey = null; }
    }
    const nativeFetch = root.fetch.bind(root);
    root.fetch = async function (input, options) {
      let request;
      const swaggerDisplay = options?.__jxaiSwaggerDisplay === true || input?.__jxaiSwaggerDisplay === true;
      try {
        const requestInput = typeof input === 'string' ? new URL(input, root.location.href).href : input;
        request = new Request(requestInput, options);
      }
      catch (_) { return nativeFetch(input, options); }
      const url = new URL(request.url, root.location.href);
      const method = request.method.toUpperCase();
      const apiPath = url.pathname === '/myai/apijson' || url.pathname.startsWith('/myai/apijson/');
      const credentialPath = url.pathname === '/myai/apijson/manager/login' || url.pathname === '/myai/apijson/manager/register';
      if (managerSessionMode && url.origin === root.location.origin && apiPath
          && url.pathname !== '/myai/apijson/manager/session-crypto-key') {
        const headers = new Headers(request.headers);
        if (credentialPath) headers.set('X-Manager-Crypto', 'credentials-v2');
        else {
          headers.set('X-Manager-Crypto', 'session-v1');
          if (!activeKey) await loadSessionKey(nativeFetch);
        }
        request = new Request(request, {headers});
      }
      const key = activeKey;
      if (request.body && url.origin === root.location.origin
          && requestPathIsEncrypted(url.pathname, method)
          && jsonContentType(request.headers.get('Content-Type'))) {
        const alreadyEncrypted = request.headers.get('X-Request-Encrypted')?.toUpperCase() === 'AES';
        if (!alreadyEncrypted && (!key || ![16, 24, 32].includes(key.sigBytes))) {
          throw new Error(managerSessionMode ? '管理台会话加密密钥不可用，请重新登录' : 'Cookie AES加密密钥无效，请检查应用配置');
        }
        const requestBody = await request.clone().text();
        if (!alreadyEncrypted) {
          const headers = new Headers(request.headers);
          headers.set('X-Request-Encrypted', 'AES');
          request = new Request(request, {headers, body: encryptRequestBody(requestBody, key)});
        }
      }
      const uploadProgress = options?.uploadProgress;
      const multipart = uploadProgress && options.body instanceof FormData;
      const response = uploadProgress && url.origin === root.location.origin && request.credentials !== 'omit'
        && root.managerUploadRequest && (multipart || typeof options.body === 'string')
        ? await root.managerUploadRequest(request, multipart ? options.body : await request.text(), uploadProgress)
        : await nativeFetch(request);
      if (url.origin !== root.location.origin || !apiPath || response.headers.get('X-Data-Encrypted')?.toUpperCase() !== 'AES') return response;
      if (!key || ![16, 24, 32].includes(key.sigBytes)) throw new Error('响应解密密钥不可用，请重新登录后重试');
      const mediaType = (response.headers.get('Content-Type') || '').split(';')[0].toLowerCase();
      if (mediaType === 'text/event-stream') {
        if (!response.body) throw new Error('加密SSE响应缺少数据流');
        return decodedResponse(response, response.body.pipeThrough(sseTransform(key)), 'text/event-stream; charset=utf-8');
      }
      const envelope = await response.json();
      if (!envelope || typeof envelope.data !== 'string' || typeof envelope.success !== 'boolean' || !Number.isInteger(envelope.code)) {
        throw new Error('加密响应格式无效');
      }
      envelope.data = JSON.parse(decryptJson(envelope.data, key));
      return decodedResponse(response, JSON.stringify(swaggerDisplay ? envelope : payload(envelope)), 'application/json; charset=utf-8');
    };

    const NativeEventSource = root.EventSource;
    if (NativeEventSource) {
      class DecryptingEventSource extends EventTarget {
        constructor(url, init = {}) {
          super();
          this.url = new URL(url, root.location.href).href;
          this.withCredentials = Boolean(init.withCredentials);
          this.readyState = DecryptingEventSource.CONNECTING;
          this.lastEventId = '';
          this.closed = false;
          this.controller = null;
          this.reconnectTimer = null;
          this.retry = 1000;
          this.handlers = {};
          for (const type of ['open', 'message', 'error']) {
            Object.defineProperty(this, `on${type}`, {
              configurable: true,
              get: () => this.handlers[type] || null,
              set: handler => {
                const previous = this.handlers[type];
                if (previous) this.removeEventListener(type, previous);
                this.handlers[type] = typeof handler === 'function' ? handler : null;
                if (this.handlers[type]) this.addEventListener(type, this.handlers[type]);
              },
            });
          }
          this.connect();
        }

        close() {
          this.closed = true;
          this.readyState = DecryptingEventSource.CLOSED;
          this.controller?.abort();
          clearTimeout(this.reconnectTimer);
        }

        async connect() {
          if (this.closed) return;
          this.controller = new AbortController();
          try {
            const headers = new Headers({Accept: 'text/event-stream'});
            if (this.lastEventId) headers.set('Last-Event-ID', this.lastEventId);
            const response = await root.fetch(this.url, {
              headers,
              credentials: this.withCredentials ? 'include' : 'same-origin',
              cache: 'no-store',
              signal: this.controller.signal,
            });
            if (response.status === 204) { this.close(); return; }
            if (!response.ok || !response.body) throw new Error('SSE连接失败');
            this.readyState = DecryptingEventSource.OPEN;
            this.dispatchEvent(new Event('open'));
            await this.read(response.body.getReader());
            if (!this.closed) throw new Error('SSE连接已关闭');
          } catch (error) {
            if (this.closed || error.name === 'AbortError') return;
            this.controller.abort();
            this.readyState = DecryptingEventSource.CONNECTING;
            this.dispatchEvent(new Event('error'));
            this.reconnectTimer = setTimeout(() => this.connect(), this.retry);
          }
        }

        async read(reader) {
          const decoder = new TextDecoder('utf-8');
          let buffer = '', eventName = 'message', data = [], lastId = this.lastEventId;
          const dispatch = () => {
            this.lastEventId = lastId;
            if (data.length) {
              this.dispatchEvent(new MessageEvent(eventName || 'message', {
                data: data.join('\n'), lastEventId: this.lastEventId,
                origin: root.location.origin,
              }));
            }
            eventName = 'message';
            data = [];
          };
          const consume = final => {
            while (buffer) {
              const index = buffer.search(/[\r\n]/);
              if (index < 0 || (!final && buffer.slice(index) === '\r')) break;
              const width = buffer.slice(index, index + 2) === '\r\n' ? 2 : 1;
              const line = buffer.slice(0, index);
              buffer = buffer.slice(index + width);
              if (!line) { dispatch(); continue; }
              if (line.startsWith(':')) continue;
              const colon = line.indexOf(':');
              const field = colon < 0 ? line : line.slice(0, colon);
              let value = colon < 0 ? '' : line.slice(colon + 1);
              if (value.startsWith(' ')) value = value.slice(1);
              if (field === 'event') eventName = value;
              else if (field === 'data') data.push(value);
              else if (field === 'id' && !value.includes('\0')) lastId = value;
              else if (field === 'retry' && /^[0-9]+$/.test(value)) this.retry = Number(value);
            }
            if (final && (buffer || data.length)) {
              if (buffer) {
                const line = buffer;
                buffer = '';
                if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
              }
              dispatch();
            }
          };
          while (!this.closed) {
            const {value, done} = await reader.read();
            buffer += decoder.decode(value || new Uint8Array(), {stream: !done});
            consume(done);
            if (done) return;
          }
        }
      }
      DecryptingEventSource.CONNECTING = 0;
      DecryptingEventSource.OPEN = 1;
      DecryptingEventSource.CLOSED = 2;
      root.EventSource = function (url, init) {
        const parsed = new URL(url, root.location.href);
        if (parsed.origin === root.location.origin && parsed.pathname.startsWith('/myai/apijson/')) {
          return new DecryptingEventSource(url, init);
        }
        return new NativeEventSource(url, init);
      };
      root.EventSource.CONNECTING = NativeEventSource.CONNECTING;
      root.EventSource.OPEN = NativeEventSource.OPEN;
      root.EventSource.CLOSED = NativeEventSource.CLOSED;
    }
  }

  // Page models keep their named business fields; the HTTP contract stays an envelope.
  function payload(envelope) {
    if (!envelope || typeof envelope.success !== 'boolean' || !Number.isInteger(envelope.code) || !Object.hasOwn(envelope, 'data')) return envelope;
    const data = envelope.data;
    const result = data && typeof data === 'object' && !Array.isArray(data) ? {...data} : {};
    if (!Object.hasOwn(result, 'data')) result.data = data;
    Object.assign(result, {success: envelope.success, code: envelope.code, message: envelope.message});
    if (!envelope.success && !result.error) result.error = envelope.message;
    if (Object.hasOwn(envelope, 'pageSize')) {
      Object.assign(result, {pageSize: envelope.pageSize, pageNum: envelope.pageNum, total: envelope.total,
        page_size: envelope.pageSize, page: envelope.pageNum});
    }
    return result;
  }

  async function readJson(response) { return response.json(); }

  function getKey() { return activeKey ? C.enc.Utf8.stringify(activeKey) : null; }

  root.JxaiResponseCrypto = {install, setKey, clearKey, getKey, loadSessionKey, decryptText, decryptJson, encryptText, encryptRequestBody, prepareSwaggerRequest, decryptSwaggerResponse, sseTransform, payload, readJson};
})(window);
