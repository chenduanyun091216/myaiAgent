const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const upload = source.slice(source.indexOf('  async function openUpload()'), source.indexOf('  async function search()'));
assert.match(source, /id="knowledgeEditContent" maxlength="50000"/);

async function submit(sizes, filename = 'a.txt') {
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) elements.set(id, {value:'', textContent:'', hidden:true,
      addEventListener() {}, setAttribute() {}, removeAttribute() {}});
    return elements.get(id);
  };
  const button = {disabled:false};
  Object.assign(element('knowledgeUploadForm'), {
    querySelector: selector => selector.includes(':checked') ? {value:'other'} : button,
    querySelectorAll: () => [], reset() {},
  });
  element('knowledgeUploadTitle').value = '知识';
  element('knowledgeUploadFile').files = sizes.map(size => ({name:filename, size}));
  let requests = 0;
  let html;
  const context = {
    $:element, categories:[{key:'other', label:'其他'}], esc:value => value,
    showDialog: (title, content) => { html = content; },
    FormData: class { append() {} }, path:'/knowledge',
    api: async () => { requests++; return {success:true}; }, loadHome:async () => {},
  };
  vm.runInNewContext(upload, context);
  await context.openUpload();
  await element('knowledgeUploadForm').onsubmit({preventDefault() {}});
  assert.equal(button.disabled, false);
  assert.match(html, /id="knowledgeUploadContent"[^>]*maxlength="50000"/);
  assert.ok(html.includes('上传文档、图片或压缩包（最多10个，单文件不超过50 MiB，总计不超过100 MiB；压缩包内文件不会进入向量库），请不要上传真实的excel业务数据、需保密的私密数据、敏感数据等！'));
  return {requests, status:element('knowledgeUploadStatus').textContent};
}

(async () => {
  const mib = 1024 * 1024;
  assert.equal((await submit([50 * mib, 50 * mib])).requests, 1);
  assert.equal((await submit([mib], 'data.zip')).requests, 1);
  const single = await submit([50 * mib + 1]);
  assert.equal(single.requests, 0);
  assert.match(single.status, /单文件大小不能超过50 MiB/);
  const total = await submit([40 * mib, 40 * mib, 20 * mib + 1]);
  assert.equal(total.requests, 0);
  assert.match(total.status, /总大小不能超过100 MiB/);
  console.log('knowledge upload limit interaction regression: passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
