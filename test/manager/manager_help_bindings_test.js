const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const moved = core.includes("$('helpDocSelect')?.addEventListener('change'")
  ? core : fs.readFileSync('static/manager/help/documents.js', 'utf8');
const source = moved.split('\n').filter(line => line.startsWith("$('helpDocSelect')?.addEventListener('change'")
  || line.startsWith("$('readmeDoc')?.addEventListener('click'")
  || line.startsWith("document.addEventListener('click',async event=>{if(event.defaultPrevented")).join('\n');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
if (fs.existsSync('static/manager/help/documents.js')) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('help/documents.js'), 'help bindings load after shared copy and navigation helpers');
}

const calls = [];
const listeners = {};
const select = {value: '01-readme.md', addEventListener(type, listener) { listeners[`select:${type}`] = listener; }};
const readme = {addEventListener(type, listener) { listeners[`readme:${type}`] = listener; }};
const location = {href: 'http://localhost/jxai/manager?view=help#old'};
const context = {
  document: {
    addEventListener(type, listener) { listeners[`document:${type}`] = listener; },
  },
  location,
  URL,
  history: {replaceState(_state, _title, url) { calls.push(['replace', String(url)]); location.href = new URL(url, location.href).href; }},
  $: id => id === 'helpDocSelect' ? select : id === 'readmeDoc' ? readme : null,
  loadManagerReadme: async name => calls.push(['load', name]),
  extractManagerCodeText: () => 'code body',
  copyManagerText: async text => calls.push(['copy', text]),
  scrollManagerHelpHash: hash => calls.push(['scroll', hash]),
  uiAlert: async message => calls.push(['alert', message]),
  setTimeout: callback => { callback(); return 1; },
};
vm.runInNewContext(source, context);

async function main() {
  select.value = '02-guide.md';
  await listeners['select:change']({target: select});
  const selectedUrl = new URL(calls.find(call => call[0] === 'replace')[1]);
  assert.equal(selectedUrl.searchParams.get('helpDoc'), '02-guide.md');
  assert.equal(selectedUrl.hash, '');
  assert.deepEqual(calls.find(call => call[0] === 'load'), ['load', '02-guide.md']);

  let copied = false;
  const codeNode = {};
  const block = {querySelector: selector => selector === 'code' ? codeNode : null};
  const copyButton = {textContent: '复制', closest: selector => selector === '.chat-code-block' ? block : null};
  await listeners['readme:click']({target: {closest: selector => selector === '.chat-code-copy' ? copyButton : null}});
  assert.ok(calls.some(call => call[0] === 'copy' && call[1] === 'code body'));
  assert.equal(copyButton.textContent, '复制');

  const helpLink = {dataset: {helpDocument: '03-api.md'}, href: '/jxai/manager?view=help&helpDoc=03-api.md'};
  let prevented = 0;
  await listeners['document:click']({defaultPrevented: false, button: 0, target: {closest: selector => selector.startsWith('#readmeDoc') ? helpLink : null}, preventDefault() {prevented++;}});
  assert.equal(prevented, 1);
  assert.equal(select.value, '03-api.md');
  assert.ok(calls.some(call => call[0] === 'load' && call[1] === '03-api.md'));

  const anchor = {dataset: {}, getAttribute: () => '#chapter', href: '#chapter'};
  await listeners['document:click']({defaultPrevented: false, button: 0, target: {closest: selector => selector.startsWith('#readmeDoc') ? anchor : null}, preventDefault() {prevented++;}});
  assert.ok(calls.some(call => call[0] === 'scroll' && call[1] === '#chapter'));
  assert.equal(prevented, 2);
  assert.equal(copied, false);
  console.log('PASS help document selector, code copy, internal links, and heading navigation bindings');
}

main().catch(error => {console.error(error); process.exitCode = 1;});
