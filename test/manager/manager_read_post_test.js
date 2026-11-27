const assert = require('node:assert/strict');
const fs = require('node:fs');
const managerCoreSource = require('./manager_core_source');
const vm = require('node:vm');

const source = managerCoreSource();
const start = source.indexOf('const managerReadPostPathMap');
const end = source.indexOf('\nconst escapeHtml', start);
assert.ok(start >= 0 && end > start, 'shared API request mapper is present');

const calls = [];
const context = {
  URL,
  FormData,
  Response,
  location: {href: 'http://localhost/jxai/manager', origin: 'http://localhost'},
  fetch: async (url, options) => {
    calls.push({url: String(url), options});
    return new Response(JSON.stringify({success: true}), {headers: {'Content-Type': 'application/json'}});
  },
  showManagerPermissionToast() {},
};
context.window = context;
vm.createContext(context);
vm.runInContext(`${source.slice(start, end)}\nglobalThis.managerApi = api;`, context);

(async () => {
  await context.managerApi('/jxai/apijson/manager/users?search=alice&status=approved', {
    headers: {'X-Manager-Activity': '1'},
  });
  assert.equal(calls[0].url, '/jxai/apijson/manager/users/query');
  assert.equal(calls[0].options.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].options.body), {search: 'alice', status: 'approved'});
  assert.equal(calls[0].options.headers['Content-Type'], 'application/json');
  assert.equal(calls[0].options.headers['X-Manager-Activity'], '1');

  await context.managerApi('/jxai/apijson/manager/workflows/published?limit=9');
  assert.equal(calls[1].url, '/jxai/apijson/manager/workflows/published');
  assert.equal(calls[1].options.method, 'POST');
  assert.deepEqual(JSON.parse(calls[1].options.body), {limit: '9'});

  await context.managerApi('/jxai/apijson/manager/readme?name=01-readme.md');
  assert.equal(calls[2].url, '/jxai/apijson/manager/readme?name=01-readme.md');
  assert.equal(calls[2].options.method, undefined);

  await context.managerApi('/jxai/apijson/check');
  assert.equal(calls[3].url, '/jxai/apijson/check');
  assert.equal(calls[3].options.method, undefined);
  console.log('PASS Manager GET-to-POST route mapping and JSON request headers');
})().catch(error => {console.error(error);process.exitCode = 1;});
