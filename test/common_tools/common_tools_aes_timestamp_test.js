const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/common-tools/common-tools.js', 'utf8');
const template = fs.readFileSync('templates/manager/common-tools.html', 'utf8');
assert.match(template, /id="commonToolsAesTimestamp"[^>]*>[\s\S]*?<span>复制临时密钥<\/span><\/button>/);

async function scenario({requestFails = false, copyFails = false} = {}) {
  const listeners = {}, timers = [], copied = [], requests = [];
  const copyIcon = {style: {display: ''}}, copiedIcon = {style: {display: 'none'}};
  const button = {
    textContent: '复制临时密钥', disabled: false,
    addEventListener(type, handler) { listeners[type] = handler; },
    getAttribute() { return null; },
    querySelector(selector) { return selector === '[data-copy-icon]' ? copyIcon : copiedIcon; },
  };
  const nodes = {commonToolsAesTimestamp: button};
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const sandbox = {
    window: {clearTimeout() {}}, FormData: class {}, Event: class {}, Date: {now: () => 1795412345678},
    document: {getElementById: id => nodes[id] || null, querySelectorAll: () => []},
    setTimeout: handler => timers.push(handler),
    uiAlert: async message => assert.match(message, /复制失败/),
    copyManagerText: async value => {
      if (copyFails) throw new Error('clipboard denied');
      copied.push(value);
    },
    fetch: async (url, options) => {
      requests.push({url, body: JSON.parse(options.body)});
      await pending;
      return {ok: !requestFails, json: async () => requestFails ? {error: '密钥长度无效'} : {output: 'encrypted-timestamp==', timestamp: '1795412345678'}};
    },
  };
  vm.runInNewContext(source, sandbox);
  for (const [id, value] of Object.entries({
    commonToolsAesOperation: 'decrypt', commonToolsAesMode: 'cbc',
    commonToolsAesKeyEncoding: 'hex', commonToolsAesKey: '00'.repeat(16),
    commonToolsAesInput: 'old input', commonToolsAesOutput: 'old output',
  })) nodes[id] = {value, dispatchEvent() {}};
  const running = listeners.click();
  assert.equal(button.disabled, true);
  await listeners.click();
  assert.equal(requests.length, 1, '重复点击不能生成并发请求');
  assert.equal(requests[0].url, '/jxai/apijson/manager/common-tools/crypto/aes');
  assert.deepEqual(requests[0].body, {purpose: 'bda_timestamp'});
  assert.equal(nodes.commonToolsAesOperation.value, 'decrypt');
  release();
  await running;
  assert.equal(button.disabled, false);
  if (requestFails) {
    assert.deepEqual(copied, [], '加密失败不能复制旧密文或错误信息');
    assert.equal(nodes.commonToolsAesOutput.value, '密钥长度无效');
  } else {
    assert.equal(nodes.commonToolsAesInput.value, '1795412345678');
    assert.equal(nodes.commonToolsAesOutput.value, 'encrypted-timestamp==');
    assert.deepEqual(copied, copyFails ? [] : ['encrypted-timestamp==']);
    assert.equal(button.textContent, '复制临时密钥');
    assert.equal(copiedIcon.style.display, copyFails ? 'none' : '');
    assert.equal(copyIcon.style.display, copyFails ? '' : 'none');
    timers.forEach(handler => handler());
    assert.equal(button.textContent, '复制临时密钥');
    assert.equal(copiedIcon.style.display, 'none');
    assert.equal(copyIcon.style.display, '');
  }
}

(async () => {
  await scenario();
  await scenario({requestFails: true});
  await scenario({copyFails: true});
  console.log('PASS BDA timestamp request, server timestamp, copying and failure handling');
})().catch(error => { console.error(error); process.exitCode = 1; });
