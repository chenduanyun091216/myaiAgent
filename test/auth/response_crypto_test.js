const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
const key = '0123456789abcdef';
function encrypt(text, secret = key) {
  const cipher = crypto.createCipheriv(`aes-${Buffer.byteLength(secret) * 8}-ecb`, Buffer.from(secret), null);
  return Buffer.concat([cipher.update(text, 'utf8'), cipher.final()]).toString('base64');
}
let nativeResponse;
let nativeRequest;
class NativeEventSource {}
NativeEventSource.CONNECTING = 0;
NativeEventSource.OPEN = 1;
NativeEventSource.CLOSED = 2;
  const context = vm.createContext({URL, Request, Response, Headers, FormData, TextDecoder, TextEncoder, TransformStream,
  EventTarget, Event, MessageEvent, AbortController, setTimeout, clearTimeout, EventSource: NativeEventSource,
  location: new URL('http://localhost/jxai/manager'), fetch: async request => { nativeRequest = request; return nativeResponse; }});
context.window = context;
context.self = context;
context.crypto = crypto.webcrypto;
for (const name of ['core', 'enc-base64', 'hmac', 'sha256', 'cipher-core', 'aes']) {
  vm.runInContext(fs.readFileSync(path.join(root, `static/manager/vendor/crypto-js-4.2.0/${name}.js`), 'utf8'), context);
}
vm.runInContext(fs.readFileSync(path.join(root, 'static/manager/vendor/jsencrypt-3.5.4/jsencrypt.min.js'), 'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(root, 'static/manager/shared/response-crypto.js'), 'utf8'), context);
const api = context.JxaiResponseCrypto;

async function main() {
  api.install(key);
  for (const secret of [key, '0123456789abcdef01234567', '0123456789abcdef0123456789abcdef', '中文中文中文中文']) {
    api.setKey(secret);
    const text = JSON.stringify({中文: '😀', items: [null, false, 1]});
    assert.equal(api.decryptJson(encrypt(text, secret)), text);
  }
  api.setKey(key);
  assert.equal(api.decryptText(encrypt('')), '');
  const sample = encrypt('中文 test');
  assert.equal(api.decryptText(sample.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')), '中文 test');
  for (const input of ['!!!', 'A', 'AAAA', sample + '=', sample.slice(0, -4)]) {
    assert.throws(() => api.decryptText(input));
  }
  assert.throws(() => api.decryptText(encrypt('sensitive', 'fedcba9876543210')), /解密失败/);
  assert.throws(() => api.decryptJson(encrypt('not json')), /JSON/);
  assert.throws(() => api.setKey('too short'), /字节/);
  // Valid AES with deliberately invalid PKCS7 padding must fail.
  const cipher = crypto.createCipheriv('aes-128-ecb', Buffer.from(key), null);
  cipher.setAutoPadding(false);
  assert.throws(() => api.decryptText(Buffer.concat([cipher.update(Buffer.alloc(16)), cipher.final()]).toString('base64')), /解密失败/);

  nativeResponse = new Response(JSON.stringify({success:false,code:-1,message:'无权访问',data:encrypt('{"error_code":"DENIED"}')}), {status:403,headers:{'X-Data-Encrypted':'AES','Content-Type':'application/json'}});
  const response = await context.fetch('/jxai/apijson/example');
  assert.equal(response.status, 403);
  assert.deepEqual(await response.clone().json(), {success:false,code:-1,message:'无权访问',error:'无权访问',error_code:'DENIED',data:{error_code:'DENIED'}});
  assert.equal((await api.readJson(response.clone())).error, '无权访问');
  assert.equal(response.headers.get('X-Data-Encrypted'), null, 'decoded fetch responses no longer advertise wire encryption');

  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"data":{"ids":["1"]},"collection_name":"docs"}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  assert.equal((await api.readJson(await context.fetch('/jxai/apijson/example'))).collection_name, 'docs', 'readJson preserves metadata after fetch has decoded the envelope');

  const requestBody = JSON.stringify({question: '中文', page: 2});
  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"accepted":true}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  const encryptedRequestResponse = await context.fetch('/jxai/apijson/echo?keep=1', {
    method: 'POST', headers: {'Content-Type':'application/json', 'X-Trace':'visible'}, body: requestBody,
  });
  assert.equal(nativeRequest.url, 'http://localhost/jxai/apijson/echo?keep=1');
  assert.equal(nativeRequest.headers.get('X-Request-Encrypted'), 'AES');
  assert.equal(nativeRequest.headers.get('X-Trace'), 'visible');
  const encryptedBody = await nativeRequest.clone().text();
  assert.equal(api.decryptText(encryptedBody), requestBody);
  assert.equal(api.encryptText(requestBody), encrypt(requestBody), 'CryptoJS request encryption matches standard AES-ECB/PKCS7');
  assert.equal((await encryptedRequestResponse.json()).data.accepted, true);

  const encryptedAliases = [
    '/jxai/apijson/scene/objs/search_cj', '/jxai/apijson/templates/chat',
    '/jxai/apijson/sessions/chat', '/jxai/apijson/sessions/chat/config',
    '/jxai/apijson/sessions/chat/stream', '/jxai/apijson/sessions/get',
    '/jxai/apijson/sessions/list', '/jxai/apijson/sessions/user/delete',
    '/jxai/apijson/sessions/user/list', '/jxai/apijson/sessions/user/mode',
    '/jxai/apijson/sessions/user/rename',
  ];
  for (const url of encryptedAliases) {
    nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"alias":true}')}), {
      headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
    });
    const aliasResponse = await context.fetch(url, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
    });
    assert.equal(nativeRequest.headers.get('X-Request-Encrypted'), 'AES', url);
    assert.equal(api.decryptText(await nativeRequest.clone().text()), '{}', url);
    assert.equal((await aliasResponse.json()).data.alias, true, url);
  }
  const plaintextAliases = [
    '/jxai/apijson/scene/obj/search_cj', '/jxai/apijson/template/chat',
    '/jxai/apijson/session/chat', '/jxai/apijson/session/chat/config',
    '/jxai/apijson/session/chat/stream', '/jxai/apijson/session/get',
    '/jxai/apijson/session/list', '/jxai/apijson/session/user/delete',
    '/jxai/apijson/session/user/list', '/jxai/apijson/session/user/mode',
    '/jxai/apijson/session/user/rename',
  ];
  for (const url of plaintextAliases) {
    nativeResponse = new Response('{"legacy":true}');
    assert.equal(await context.fetch(url, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
    }), nativeResponse, url);
    assert.equal(nativeRequest.headers.has('X-Request-Encrypted'), false, url);
  }

  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"authenticated":true}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  await context.fetch('/jxai/apijson/manager/session-status', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}',
  });
  assert.equal(nativeRequest.headers.get('X-Request-Encrypted'), 'AES');
  assert.equal(api.decryptText(await nativeRequest.clone().text()), '{}');

  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"user":{"username":"demo"}}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  const loginResponse = await context.fetch('/jxai/apijson/manager/login', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({credentials:{version:1,data:'cbc'}}),
  });
  assert.equal(nativeRequest.headers.has('X-Request-Encrypted'), false);
  assert.equal((await loginResponse.json()).user.username, 'demo');

  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"updated":true}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  await context.fetch('/jxai/apijson/manager/users/demo', {
    method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({full_name:'Demo'}),
  });
  assert.equal(nativeRequest.headers.has('X-Request-Encrypted'), false, 'mixed profile/password update remains excluded');

  const form = new FormData();
  form.append('file', new Blob(['content']), 'test.txt');
  nativeResponse = new Response('{"uploaded":true}');
  await context.fetch('/jxai/apijson/manager/wichat/upload', {method:'POST', body:form});
  assert.equal(nativeRequest.headers.has('X-Request-Encrypted'), false, 'multipart upload remains untouched');

  const uploadProgress = {label:'test.txt'};
  context.managerUploadRequest = async (request, body, progress) => {
    assert.equal(progress, uploadProgress);
    if (body instanceof FormData) {
      assert.equal(body, form);
      assert.equal(request.headers.has('X-Request-Encrypted'), false);
    } else {
      assert.equal(request.headers.get('X-Request-Encrypted'), 'AES');
      assert.equal(api.decryptText(body), JSON.stringify({changes:[]}));
    }
    return new Response(JSON.stringify({success:true,code:0,data:encrypt('{"uploaded":true}')}), {
      headers:{'X-Data-Encrypted':'AES','Content-Type':'application/json'}
    });
  };
  const uploaded = await context.fetch('/jxai/apijson/manager/wichat/upload', {method:'POST', body:form, uploadProgress});
  assert.equal((await uploaded.json()).uploaded, true);
  const synced = await context.fetch('/jxai/apijson/manager/agent-studio/agents/7/workspace/sync', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({changes:[]}), uploadProgress
  });
  assert.equal((await synced.json()).uploaded, true);
  delete context.managerUploadRequest;

  const swaggerRequest = {
    url: 'http://localhost/jxai/apijson/echo?keep=2', method: 'POST',
    headers: {'Content-Type':'application/json'}, body: JSON.stringify({swagger:true}),
  };
  await api.prepareSwaggerRequest(swaggerRequest);
  assert.equal(swaggerRequest.headers['x-request-encrypted'], undefined);
  assert.equal(swaggerRequest.body, JSON.stringify({swagger:true}));
  assert.equal(swaggerRequest.__jxaiSwaggerDisplay, true);
  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"swagger":true}')}), {
    headers: {'X-Data-Encrypted':'AES','Content-Type':'application/json'},
  });
  const swaggerFetchResponse = await context.fetch(swaggerRequest.url, swaggerRequest);
  assert.equal(api.decryptText(await nativeRequest.clone().text()), swaggerRequest.body, 'Swagger encrypts the actual request while keeping its editable JSON');
  assert.equal(nativeRequest.headers.get('X-Request-Encrypted'), 'AES');
  assert.equal(swaggerRequest.body, JSON.stringify({swagger:true}), 'Swagger editor and Curl keep the plaintext body');
  const swaggerPayload = await swaggerFetchResponse.json();
  assert.equal(swaggerPayload.data.swagger, true, 'Swagger fetch still receives a decrypted response');
  assert.equal(Object.hasOwn(swaggerPayload, 'swagger'), false, 'Swagger keeps the response envelope instead of the Manager compatibility view');
  const swaggerResponse = api.decryptSwaggerResponse({
    url: 'http://localhost/jxai/apijson/echo', headers: {'X-Data-Encrypted':'AES'},
    body: {success:true,code:0,message:'成功',data:encrypt('{"swagger":true}')},
  });
  assert.equal(swaggerResponse.body.data.swagger, true);
  assert.equal(Object.hasOwn(swaggerResponse.body, 'swagger'), false);

  const swaggerGet = {url:'http://localhost/jxai/apijson/check', method:'GET', headers:{}};
  await api.prepareSwaggerRequest(swaggerGet);
  assert.equal(swaggerGet.__jxaiSwaggerDisplay, true, 'bodyless Swagger requests also retain the readable response envelope');

  nativeResponse = new Response('{"plain":true}');
  assert.equal(await context.fetch('/jxai/manager/example'), nativeResponse);
  nativeResponse = new Response(encrypt('{"ok":true}'), {headers: {'X-Data-Encrypted': 'AES'}});
  assert.equal(await context.fetch('/jxai/apijson-other'), nativeResponse);
  assert.equal(await context.fetch('https://upstream.example/jxai/apijson/example'), nativeResponse, 'unrelated origins keep their own response transport');

  const view = api.payload({success:true,code:0,message:'查询成功',data:{data:{ids:['1']},collection_name:'docs'},pageSize:10,pageNum:2,total:25});
  assert.equal(view.data.ids[0], '1');
  assert.equal(view.page, 2);
  assert.equal(view.total, 25);
  const oldKey = key;
  const newKey = 'fedcba9876543210';
  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'操作成功',data:encrypt(JSON.stringify({config:{cookie_aes_key_configured:true}}))}), {headers:{'X-Data-Encrypted':'AES','Content-Type':'application/json'}});
  await context.fetch('/jxai/apijson/manager/app-config', {method: 'PUT'});
  assert.equal(api.getKey(), oldKey, 'app-config never returns a replacement master AES key');
  const repairResponse = new Response(JSON.stringify({success:true,code:0,message:'操作成功',data:encrypt(JSON.stringify({config:{cookie_aes_key:newKey}}), newKey)}), {headers:{'X-Data-Encrypted':'AES'}});
  const repairContext = vm.createContext({CryptoJS:context.CryptoJS,URL,Request,Response,Headers,FormData,TextDecoder,TextEncoder,TransformStream,
    location:new URL('http://localhost/jxai/manager'),fetch:async()=>repairResponse});
  repairContext.window = repairContext;
  vm.runInContext(fs.readFileSync(path.join(root,'static/manager/shared/response-crypto.js'),'utf8'),repairContext);
  repairContext.JxaiResponseCrypto.install('invalid');
  const repairRequest = {url:'http://localhost/jxai/apijson/manager/app-config',method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({cookie_aes_key:newKey})};
  await repairContext.JxaiResponseCrypto.prepareSwaggerRequest(repairRequest);
  await assert.rejects(() => repairContext.fetch(repairRequest.url, repairRequest), /Cookie AES\s*加密密钥无效/);
  assert.equal(repairContext.JxaiResponseCrypto.getKey(), null, 'invalid keys cannot enable plaintext configuration writes');

  // Login credentials use browser-safe RSA-OAEP/AES-CBC/HMAC without SubtleCrypto.
  const coreBaseSource = fs.readFileSync(path.join(root, 'static/manager/manager-core-base.js'), 'utf8');
  const credentialFunctions = coreBaseSource.split('\n').filter(line => line.startsWith('function bytesToBase64(') || line.startsWith('function encryptManagerCredentials(')).join('\n');
  const pair = crypto.generateKeyPairSync('rsa', {modulusLength:2048, publicKeyEncoding:{type:'spki',format:'pem'}, privateKeyEncoding:{type:'pkcs8',format:'pem'}});
  const insecureContext = vm.createContext({CryptoJS:context.CryptoJS,crypto:{getRandomValues(array){const bytes=crypto.randomBytes(array.byteLength);new Uint8Array(array.buffer,array.byteOffset,array.byteLength).set(bytes);return array;}},Uint8Array,Uint32Array,btoa,location:new URL('http://production.example/jxai/manager')});
  insecureContext.window=insecureContext;
  insecureContext.self=insecureContext;
  vm.runInContext(fs.readFileSync(path.join(root,'static/manager/vendor/jsencrypt-3.5.4/jsencrypt.min.js'),'utf8'),insecureContext);
  vm.runInContext('const managerLoginPublicKey='+JSON.stringify(pair.publicKey)+';\n'+credentialFunctions,insecureContext);
  const credentials = insecureContext.encryptManagerCredentials('contractuser', 'Contract123');
  assert.equal(credentials.version, 2);
  const wrappedText = crypto.privateDecrypt({key:pair.privateKey,padding:crypto.constants.RSA_PKCS1_OAEP_PADDING,oaepHash:'sha256'},Buffer.from(credentials.key,'base64')).toString('ascii');
  const keyMaterial = Buffer.from(wrappedText,'base64');
  assert.equal(keyMaterial.length,64);
  const mac = crypto.createHmac('sha256',keyMaterial.subarray(32)).update(`jxai-manager-credentials-v2:${credentials.iv}:${credentials.data}`).digest();
  assert.equal(crypto.timingSafeEqual(mac,Buffer.from(credentials.mac,'base64')),true);
  const decipher = crypto.createDecipheriv('aes-256-cbc',keyMaterial.subarray(0,32),Buffer.from(credentials.iv,'base64'));
  const clearCredentials = Buffer.concat([decipher.update(Buffer.from(credentials.data,'base64')),decipher.final()]).toString();
  assert.deepEqual(JSON.parse(clearCredentials), {username:'contractuser', password:'Contract123'});
  assert.equal('subtle' in insecureContext.crypto,false,'HTTP credential encryption does not depend on SubtleCrypto');

  const sessionKey = '0123456789abcdef0123456789abcdef';
  let sessionRequest;
  let sessionApi;
  const sessionContext = vm.createContext({URL,Request,Response,Headers,FormData,TextDecoder,TextEncoder,TransformStream,
    EventTarget,Event,MessageEvent,AbortController,setTimeout,clearTimeout,EventSource:NativeEventSource,
    location:new URL('http://production.example/jxai/manager'),fetch:async request=>{
      const requestUrl = new URL(typeof request==='string'?request:request.url,'http://production.example');
      if(requestUrl.pathname==='/jxai/apijson/manager/session-crypto-key') return new Response(JSON.stringify({authenticated:true,key:sessionKey}),{headers:{'Cache-Control':'no-store'}});
      sessionRequest=request;
      return new Response(JSON.stringify({success:true,code:0,message:'成功',data:encrypt('{"session":true}',sessionKey)}),{headers:{'X-Data-Encrypted':'AES','Content-Type':'application/json'}});
    }});
  sessionContext.window=sessionContext;
  sessionContext.self=sessionContext;
  for(const name of ['core','enc-base64','hmac','sha256','cipher-core','aes']) vm.runInContext(fs.readFileSync(path.join(root,`static/manager/vendor/crypto-js-4.2.0/${name}.js`),'utf8'),sessionContext);
  vm.runInContext(fs.readFileSync(path.join(root,'static/manager/shared/response-crypto.js'),'utf8'),sessionContext);
  sessionApi=sessionContext.JxaiResponseCrypto;
  sessionApi.install('',true);
  const sessionResponse=await sessionContext.fetch('/jxai/apijson/example',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  assert.equal(sessionRequest.headers.get('X-Manager-Crypto'),'session-v1');
  assert.equal(sessionRequest.headers.get('X-Request-Encrypted'),'AES');
  assert.equal(sessionApi.decryptText(await sessionRequest.clone().text()),'{}');
  assert.equal((await sessionResponse.json()).session,true,'Manager API request/response uses the authenticated session key over HTTP');
  sessionApi.clearKey();
  let finishUnauthenticatedKeyRequest;
  const staleKeyRequest=sessionApi.loadSessionKey(()=>new Promise(resolve=>{finishUnauthenticatedKeyRequest=resolve;}));
  const refreshedKeyRequest=sessionApi.loadSessionKey(async()=>new Response(JSON.stringify({authenticated:true,key:sessionKey})) ,true);
  assert.equal(await refreshedKeyRequest,true,'login refreshes an in-flight unauthenticated key lookup');
  finishUnauthenticatedKeyRequest(new Response(JSON.stringify({authenticated:false}),{status:401}));
  await staleKeyRequest;
  assert.equal(sessionApi.decryptText(encrypt('{"session":true}',sessionKey)), '{"session":true}', 'stale key lookup cannot clear the authenticated session key');
  api.setKey(oldKey);

  // Invalid stored settings must still permit a validated repair response.
  api.setKey(oldKey);
  let finish;
  nativeResponse = new Promise(resolve => { finish = resolve; });
  const inFlight = context.fetch('/jxai/apijson/example');
  api.setKey(newKey);
  finish(new Response(JSON.stringify({success:true,code:0,message:'查询成功',data:encrypt('{"items":[]}')}), {headers:{'X-Data-Encrypted':'AES'}}));
  assert.equal((await (await inFlight).json()).data.items.length, 0);
  api.setKey(oldKey);

  const stream = new TransformStream();
  nativeResponse = new Response(stream.readable, {headers: {'X-Data-Encrypted': 'AES', 'Content-Type': 'text/event-stream'}});
  const sse = await context.fetch('/jxai/apijson/sessions/chat/stream', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
  });
  assert.equal(nativeRequest.headers.get('X-Request-Encrypted'), 'AES', 'new Manager SSE route encrypts JSON requests');
  const reader = sse.body.getReader();
  const writer = stream.writable.getWriter();
  const frame = ': ping\r\n\r\nevent: delta\r\nid: 1\r\ndata: ' + encrypt('{"content":"中文😀"}') + '\r\n\r\n';
  const write = (async () => {
    for (const byte of new TextEncoder().encode(frame)) await writer.write(Uint8Array.of(byte));
  })();
  assert.equal(new TextDecoder().decode((await reader.read()).value), ': ping\n\n');
  assert.equal(new TextDecoder().decode((await reader.read()).value), 'event: delta\nid: 1\ndata: {"content":"中文😀"}\n\n');
  await write;
  // A key change does not invalidate an already-started stream.
  api.setKey(newKey);
  const finalWrite = writer.write(new TextEncoder().encode('event: done\ndata: ' + encrypt('{"ok":true}') + '\n\n'));
  assert.equal(new TextDecoder().decode((await reader.read()).value), 'event: done\ndata: {"ok":true}\n\n');
  await finalWrite;
  const close = writer.close();
  assert.equal((await reader.read()).done, true);
  await close;
  api.setKey(key);

  nativeResponse = new Response('event: changed\nid: 42\ndata: ' + encrypt('{"revision":"42"}') + '\n\n', {
    headers: {'X-Data-Encrypted': 'AES', 'Content-Type': 'text/event-stream'},
  });
  const eventSource = new context.EventSource('/jxai/apijson/manager/wichat/events');
  const eventPromise = new Promise(resolve => eventSource.addEventListener('changed', event => {
    eventSource.close();
    resolve({data: event.data, lastEventId: event.lastEventId});
  }));
  assert.deepEqual(await eventPromise, {data: '{"revision":"42"}', lastEventId: '42'});

  let reconnectDelay;
  context.setTimeout = (_callback, delay) => { reconnectDelay = delay; return 0; };
  nativeResponse = new Response('retry: 2500\nid: cursor-only\n\n');
  const reconnectingSource = new context.EventSource('/jxai/apijson/manager/wichat/events');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reconnectDelay, 2500, 'SSE retry controls reconnect delay');
  assert.equal(reconnectingSource.lastEventId, 'cursor-only', 'an ID-only SSE event updates the reconnect cursor');
  reconnectingSource.close();
  reconnectDelay = undefined;
  nativeResponse = new Response(null, {status:204});
  const stoppedSource = new context.EventSource('/jxai/apijson/manager/wichat/events');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(stoppedSource.readyState, context.EventSource.CLOSED, 'HTTP 204 stops SSE reconnection');
  assert.equal(reconnectDelay, undefined);
  context.setTimeout = setTimeout;

  const broken = new Response('data: invalid\n\n');
  await assert.rejects(() => new Response(broken.body.pipeThrough(api.sseTransform())).text(), /Base64/);
  nativeResponse = new Response(JSON.stringify({success:true,code:0,message:'查询成功',data:encrypt('{"secret":true}',newKey)}), {headers: {'X-Data-Encrypted': 'AES'}});
  await assert.rejects(() => context.fetch('/jxai/apijson/example'), /解密失败|JSON/);
  let cancelled = false;
  const cancellable = new ReadableStream({cancel() { cancelled = true; }});
  nativeResponse = new Response(cancellable, {headers: {'X-Data-Encrypted': 'AES', 'Content-Type': 'text/event-stream'}});
  const cancelledResponse = await context.fetch('/jxai/apijson/manager/wichat/events');
  await cancelledResponse.body.cancel();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(cancelled, true);
  console.log('PASS response crypto: AES compatibility, strict validation, fetch, rotation and incremental SSE');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
