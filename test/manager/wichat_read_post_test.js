const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const start = source.indexOf('  const api = async (path, options={}) => {');
const end = source.indexOf('\n  const body = value =>', start);
assert.ok(start >= 0 && end > start, 'WiChat request helper is present');

const calls = [];
const context = { diagnoseWiChat() {},
  AbortController, AbortSignal, setTimeout, clearTimeout,
  URL,
  location: {origin: 'http://localhost'},
  fetch: async (url, options) => {
    calls.push({url: String(url), options});
    return {ok: true, status: 200, json: async () => ({success: true})};
  },
  window: {showManagerPermissionToast() {}},
};
vm.createContext(context);
vm.runInContext(`${source.slice(start, end)}\nglobalThis.testApi = api;`, context);

(async () => {
  await context.testApi('/search?q=%E4%BD%A0%E5%A5%BD&conversation_id=conversation-1');
  assert.equal(calls[0].url, '/jxai/apijson/manager/wichat/search');
  assert.equal(calls[0].options.method, 'POST');
  assert.equal(calls[0].options.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(calls[0].options.body), {q: '你好', conversation_id: 'conversation-1'});

  await context.testApi('/conversation-1/messages?before=8&limit=20&ids=12&ids=13&mark_read=false');
  assert.equal(calls[1].url, '/jxai/apijson/manager/wichat/conversation-1/messages/query');
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    before: '8', limit: '20', ids: ['12', '13'], mark_read: 'false',
  });

  await context.testApi('/conversation-1/members');
  assert.equal(calls[2].url, '/jxai/apijson/manager/wichat/conversation-1/members/query');
  assert.deepEqual(JSON.parse(calls[2].options.body), {});

  await context.testApi('/events');
  assert.equal(calls[3].url, '/jxai/apijson/manager/wichat/events');
  assert.equal(calls[3].options.method, undefined, 'SSE remains a GET');
  console.log('PASS WiChat reads use encrypted JSON POST routes while SSE stays GET');
})().catch(error => {console.error(error);process.exitCode = 1;});
