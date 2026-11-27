const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const credential = 'fixture+stamp=';
const location = new URL('https://chat.example/jxai/chat-embed/110017?namecode=001023&theam=white');
location.searchParams.set('bda-req-spell', credential);
let changedUrl;
let startedFor;
let active = false;
let requests = 0;
const databaseSearch = {checked: false};
const sandbox = {
  URL, Request, Response, Headers, TextEncoder, TextDecoder, TransformStream, location,
  managerChat: {embedded: true, mode: 'llm', sessions: []},
  managerChatSqlMode: 'toolkit',
  $(id) {
    if (id === 'managerChatDatabaseSearch') return databaseSearch;
    if (id === 'managerChatInput') return {focus() {}};
    assert.equal(id, 'managerChatSessions');
    return {querySelectorAll: () => []};
  },
  renderManagerChat() {},
  history: {replaceState(_state, _title, url) { changedUrl = new URL(url); }},
  document: {
    body: {dataset: {chatAppId: '110017', namecode: '001023', bdaHeader: 'bda-req-spell',
                     defaultChatMode: 'search_sql'}},
    getElementById(id) {
      assert.equal(id, 'view-chat');
      return {classList: {add(value) { active = value === 'active'; }}};
    },
  },
  uiAlert(message) { throw new Error(message); },
  async fetch(request) {
    requests++;
    assert.equal(new URL(request.url).pathname, '/jxai/apijson/sessions/user/list');
    assert.equal(request.method, 'POST');
    assert.equal(request.credentials, 'omit');
    assert.equal(request.headers.get('bda-req-spell'), credential);
    assert.equal(request.headers.get('X-JXAI-Chat-App'), '110017');
    assert.equal(request.headers.get('X-JXAI-Chat-Namecode'), '001023');
    assert.equal(request.headers.get('Authorization'), null);
    assert.equal(request.headers.get('X-Request-Encrypted'), 'AES');
    const crypto = sandbox.JxaiResponseCrypto;
    assert.deepEqual(JSON.parse(crypto.decryptJson(await request.text())), {name_code: '001023'});
    return new Response(JSON.stringify({
      success: true, code: 0, message: '成功',
      data: crypto.encryptRequestBody(JSON.stringify({sessions: [{session_id: 'fixture-chat'}]})),
    }), {headers: {'Content-Type': 'application/json', 'X-Data-Encrypted': 'AES'}});
  },
};
sandbox.window = sandbox;
const context = vm.createContext(sandbox);
for (const path of [
  ...['core', 'enc-base64', 'hmac', 'sha256', 'cipher-core', 'aes']
    .map(name => `static/manager/vendor/crypto-js-4.2.0/${name}.js`),
  'static/manager/shared/response-crypto.js',
  'static/manager/chat/sessions.js',
  'static/chat_embed/bootstrap.js',
]) {
  if (path === 'static/chat_embed/bootstrap.js') sandbox.initManagerChat = async code => { startedFor = code; };
  vm.runInContext(fs.readFileSync(path, 'utf8'), context, {filename: path});
}

(async () => {
  assert.equal(startedFor, '001023');
  assert.equal(active, true);
  assert.equal(sandbox.managerChat.mode, 'search');
  assert.equal(databaseSearch.checked, true);
  sandbox.applyManagerChatMode({mode: 'llm'});
  assert.equal(sandbox.managerChat.mode, 'llm');
  for (const [configured, expected, checked] of [
    ['llm', 'llm', false], ['search', 'search', false], ['search_sql', 'search', true],
  ]) {
    sandbox.document.body.dataset.defaultChatMode = configured;
    databaseSearch.checked = !checked;
    sandbox.newManagerChat();
    assert.equal(sandbox.managerChat.mode, expected);
    assert.equal(sandbox.managerChat.sessions[0].mode, expected);
    assert.equal(databaseSearch.checked, checked);
  }
  assert.equal(changedUrl.searchParams.get('bda-req-spell'), null);
  assert.equal(changedUrl.searchParams.get('namecode'), null);
  assert.equal(changedUrl.searchParams.get('theam'), 'white');
  const result = await sandbox.fetch('/jxai/apijson/sessions/user/list', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name_code: '001023'}),
  });
  assert.deepEqual((await result.json()).sessions, [{session_id: 'fixture-chat'}]);
  await assert.rejects(() => sandbox.fetch('/jxai/apijson/manager/me'), /仅能调用智能对话接口/);
  await assert.rejects(() => sandbox.fetch('https://other.example/jxai/apijson/sessions/get'), /仅能调用智能对话接口/);
  assert.equal(requests, 1);
  console.log('PASS embedded bootstrap reuses the encrypted chat transport and sends BDA only to the shared API');
})().catch(error => { console.error(error); process.exitCode = 1; });
