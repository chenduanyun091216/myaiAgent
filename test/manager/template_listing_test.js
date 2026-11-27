const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const modulePath = 'static/manager/templates/listing.js';
const moduleExists = fs.existsSync(modulePath);
const moduleSource = moduleExists ? fs.readFileSync(modulePath, 'utf8') : core;
const start = moduleSource.indexOf('function templateCard(item,index)');
const end = moduleExists ? moduleSource.length : moduleSource.indexOf('function showTemplatePermissionToast', start);
assert.ok(start >= 0 && end > start, 'template-card rendering remains a page-owned module');
const markupSource = moduleSource.slice(start, end);

const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[char]));
const rows = {innerHTML: ''};
const templates = [
  {
    identifier: 'safe <img src=x>',
    prompt: '<script>alert(1)</script>',
    model: 'model & one',
    expected_response_format: 'json',
    temperature: 0.2,
    top_p: 0.8,
    created_by: 'alice',
    updated_by: 'bob',
  },
  {__new: true, identifier: '', prompt: '', model: '', expected_response_format: 'text'},
];
const context = {
  templates,
  managerCurrentUser: {username: 'viewer', is_admin: false},
  managerCanManageResource: () => false,
  managerUserDisplayName: value => `user:${value}`,
  escapeHtml,
  $: id => id === 'templateRows' ? rows : undefined,
};
vm.createContext(context);
vm.runInContext(markupSource, context);
vm.runInContext('renderTemplates();', context);

assert.match(rows.innerHTML, /safe &lt;img src=x&gt;/);
assert.match(rows.innerHTML, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
assert.match(rows.innerHTML, /model &amp; one/);
assert.match(rows.innerHTML, /user:alice/);
assert.match(rows.innerHTML, /user:bob/);
assert.match(rows.innerHTML, /option value="json" selected/);
assert.match(rows.innerHTML, /aria-disabled="true" title="仅创建者或管理员可删除"/);
assert.match(rows.innerHTML, /template-cancel.*>取消</);
assert.match(rows.innerHTML, /id="addTemplate"/);
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.ok(scripts.indexOf('templates/listing.js') < scripts.indexOf('manager-core.js'));
assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('templates/editor.js'));
console.log('PASS template card escaping, ownership, permission and list rendering');

(async () => {
const loadTemplatesStart = moduleSource.indexOf('async function loadTemplates()');
const loadTemplatesSource = moduleSource.slice(loadTemplatesStart);
assert.ok(loadTemplatesStart >= 0, 'template loading belongs to the template listing module');
assert.doesNotMatch(core, /async function loadTemplates\(\)/, 'the core controller no longer owns template loading');

async function runLoadTemplates(source, api) {
  const syncButton = {hidden: true};
  const calls = [];
  const context = {
    templates: [],
    api,
    setManagerPermission: (...args) => calls.push(['permission', ...args]),
    renderTemplates: () => calls.push(['render', context.templates]),
    uiAlert: message => calls.push(['alert', message]),
    $: id => id === 'syncTemplates' ? syncButton : undefined,
  };
  vm.createContext(context);
  await vm.runInContext(`${source}\nloadTemplates()`, context);
  return {context, calls, syncButton};
}

const successfulLoad = await runLoadTemplates(loadTemplatesSource, async (...args) => {
  assert.equal(args[0], '/jxai/apijson/manager/templates');
  assert.equal(args.length, 1);
  return {templates: [{identifier: 'first'}, {identifier: 'second'}]};
});
assert.deepEqual(successfulLoad.context.templates.map(item => item.__order), [0, 1]);
assert.equal(successfulLoad.syncButton.hidden, false);
assert.deepEqual(successfulLoad.calls[0], ['permission', successfulLoad.syncButton, true, '']);
assert.equal(successfulLoad.calls[1][0], 'render');

const failedLoad = await runLoadTemplates(loadTemplatesSource, async () => { throw new Error('offline'); });
assert.deepEqual(failedLoad.calls.at(-1), ['alert', 'offline']);
console.log('PASS template loading API, order, permission and error contracts');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
