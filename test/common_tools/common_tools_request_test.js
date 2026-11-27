const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

let sentOptions;
const source = fs.readFileSync('static/manager/common-tools/common-tools.js', 'utf8')
  .replace('  const request = async (url, options = {}) => {', '  globalThis.request = async (url, options = {}) => {');
const sandbox = {
  FormData: class FormData {},
  document: {getElementById: () => null, querySelectorAll: () => []},
  window: {},
  fetch: async (_url, options) => {
    sentOptions = options;
    return {json: async () => ({}), ok: true};
  },
};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);

(async () => {
  await sandbox.request('/jxai/apijson/manager/common-tools/python/run', {
    method: 'POST',
    body: {code: 'print(1)', input: {}},
  });
  assert.equal(sentOptions.body, '{"code":"print(1)","input":{}}');
  assert.equal(sentOptions.headers['Content-Type'], 'application/json');
  console.log('PASS Common Tools JSON request serialization');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
