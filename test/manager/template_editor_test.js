const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const listingSource = fs.readFileSync('static/manager/templates/listing.js', 'utf8');
const editorSource = fs.readFileSync('static/manager/templates/editor.js', 'utf8');
const actionSource = fs.readFileSync('static/manager/templates/actions.js', 'utf8');
const templateCardCode = listingSource;
const editorCode = editorSource.split('\n').filter(line => line.startsWith('function openTemplateEditor(')
  || line.startsWith('function enhanceTemplateCards(')
  || line.startsWith('function closeTemplateConfigs(')).join('\n');
let backdrop, events = 0;
const prompt = {value: 'original', dispatchEvent(event) { assert.equal(event.type, 'input'); assert.equal(event.bubbles, true); events++; }, focus() {}};
const card = {dataset: {index: '0'}, querySelector(selector) { return selector === '.template-prompt' ? prompt : {focus() {}}; }};
const shell = {appendChild(node) { backdrop = node; }};
const document = {
  createElement() {
    const editor = {value: '', focus() { document.activeElement = editor; }};
    const cancel = {focus() { document.activeElement = cancel; }};
    const save = {focus() { document.activeElement = save; }};
    return {
      editor, cancel, save, listeners: {},
      querySelector(selector) { return selector === 'textarea' ? editor : selector === '[data-editor-cancel]' ? cancel : save; },
      querySelectorAll() { return [cancel, save]; },
      addEventListener(name, handler) { this.listeners[name] = handler; },
      remove() { this.removed = true; },
    };
  },
  querySelectorAll() { return []; },
};
const sandbox = {managerUserDisplayName: value => typeof value==='object'?value.username:String(value||''), document, templates: [{created_by: 'owner'}], managerCanManageResource: item => item.created_by === 'owner', escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'), $: () => shell, Event: class { constructor(type, options) { this.type = type; Object.assign(this, options); } }};
vm.createContext(sandbox);
vm.runInContext(templateCardCode + '\n' + editorCode, sandbox);

assert.ok(fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('manager-core.js') < fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('templates/editor.js'), 'template editor extension loads after the manager controller');
assert.ok(fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('templates/editor.js') < fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('templates/actions.js'), 'template actions load after the editor and manager controller');

const readOnlyTemplate = sandbox.templateCard({created_by: '<other>', identifier: 'shared', prompt: 'prompt'}, 0);
assert.ok(readOnlyTemplate.indexOf('class="template-identity-heading"') < readOnlyTemplate.indexOf('class="template-owner-badge"') && readOnlyTemplate.indexOf('class="template-owner-badge"') < readOnlyTemplate.indexOf('class="template-identifier"'), 'creator badge shares the identifier heading and remains separate from the input');
assert.match(readOnlyTemplate, /<span class="template-owner-badge" title="创建用户：&lt;other&gt;">/);
assert.doesNotMatch(readOnlyTemplate, /标识符 · 创建用户：/);
assert.match(readOnlyTemplate, /最后修改用户：<strong>暂无记录<\/strong>/);
assert.match(sandbox.templateCard({identifier: 'shared', prompt: 'prompt', updated_by: '<editor>'}, 0), /最后修改用户：<strong>&lt;editor&gt;<\/strong>/);
assert.doesNotMatch(source, /className='template-owner'/, 'legacy duplicate creator label is not injected into template cards');
assert.doesNotMatch(readOnlyTemplate, /readonly|view-actions hidden|没有编辑权限/);
assert.match(readOnlyTemplate, /class="small-btn danger template-cancel is-disabled" aria-disabled="true" title="仅创建者或管理员可删除"/);
assert.doesNotMatch(sandbox.templateCard({created_by: 'owner', identifier: 'owned', prompt: 'prompt'}, 0), /disabled/);
assert.doesNotMatch(sandbox.templateCard({__new: true, identifier: 'new', prompt: 'prompt'}, 0), /disabled/);
assert.doesNotMatch(sandbox.templateCard({identifier: 'new', prompt: 'prompt'}, 0), /template-owner-badge/);

sandbox.openTemplateEditor(card);
assert.equal(backdrop.editor.value, 'original');
backdrop.editor.value = 'discard';
backdrop.cancel.onclick();
assert.equal(prompt.value, 'original');
assert.equal(events, 0);
assert.equal(backdrop.removed, true);

sandbox.openTemplateEditor(card);
backdrop.editor.value = 'accepted';
backdrop.save.onclick();
assert.equal(prompt.value, 'accepted');
assert.equal(events, 1);
assert.equal(backdrop.removed, true);
assert.match(backdrop.innerHTML, />确认<\/button>/);
assert.match(backdrop.innerHTML, /data-editor-cancel><svg/);

sandbox.openTemplateEditor(card);
backdrop.editor.value = 'escape discard';
backdrop.listeners.keydown({key: 'Escape', preventDefault() {}});
assert.equal(prompt.value, 'accepted');
assert.equal(backdrop.removed, true);

sandbox.openTemplateEditor(card);
const currentBackdrop = backdrop;
sandbox.templates[0].created_by = 'someone-else';
sandbox.openTemplateEditor(card);
assert.notEqual(backdrop, currentBackdrop, 'non-owner can edit the shared prompt');
backdrop.editor.value = 'shared edit';
backdrop.save.onclick();
assert.equal(prompt.value, 'shared edit');

const first = {open: true}, second = {open: true};
document.querySelectorAll = () => [first, second];
sandbox.closeTemplateConfigs(second);
assert.equal(first.open, false);
assert.equal(second.open, true);
sandbox.closeTemplateConfigs();
assert.equal(second.open, false);
console.log('PASS template editor confirm/cancel/Escape, ownership and exclusive settings popovers');

(async () => {
  const toast = {hidden: true, textContent: ''};
  let clickHandler;
  const permissionSandbox = {
    templates: [{identifier: 'shared', created_by: 'other'}],
    managerCanManageResource: () => false,
    $: id => id === 'templatePermissionToast' ? toast : {addEventListener(type, handler) {clickHandler = handler;}},
    setManagerPermission() {},
    showManagerPermissionToast(message) {toast.hidden = false; toast.textContent = message;},
    api() {throw new Error('forbidden delete must not send a request');},
    uiConfirm() {throw new Error('permission feedback must not open a dialog');},
    uiAlert() {throw new Error('permission feedback must not open an alert');},
  };
  vm.createContext(permissionSandbox);
  vm.runInContext(actionSource, permissionSandbox);
  const foreignCard = {dataset: {index: '0'}};
  const event = {target: {closest(selector) {return selector === '.template-card[data-index]' ? foreignCard : selector === '.template-cancel' ? {} : null;}}};
  await clickHandler(event);
  assert.equal(toast.hidden, false);
  assert.equal(toast.textContent, '无权删除该模板，仅创建者或管理员可删除');
  await clickHandler(event);
  assert.equal(toast.hidden, false);
  console.log('PASS foreign template deletion shows an auto-hiding toast without dialog or request');
})().catch(error => {console.error(error); process.exitCode = 1;});

assert.doesNotMatch(source, /无权同步全部模板，仅管理员可操作/);
assert.match(actionSource, /item.updated_by=result.updated_by/);
assert.match(actionSource, /editor.textContent='最后修改用户：'/);

(async () => {
  let handler, finishReload;
  const editor = {textContent: '', appendChild(node) {this.name = node.textContent;}};
  const item = {identifier: 'shared', updated_by: 'old'};
  const savedCard = {dataset: {index: '0'}, querySelector: () => editor};
  const sync = {};
  const apiCalls = [];
  const ctx = {
    managerUserDisplayName: value => value,
    templates: [item], managerCurrentUser: {username: '<draft-owner>', is_admin: false},
    renderTemplates() {},
    $: id => id === 'syncTemplates' ? sync : {addEventListener(_type, fn) {handler = fn;}},
    setManagerPermission(_button, allowed) {assert.equal(allowed, true);},
    document: {querySelectorAll: () => [savedCard], createElement: () => ({})},
    uiConfirm: async () => true,
    uiAlert: () => {},
    api: async (url, options) => {apiCalls.push({url, options});return url.includes('/sync') ? {message: 'done'} : {updated_by: '<current-user>'};},
    loadTemplates: () => new Promise(resolve => {finishReload = resolve;}),
  };
  vm.createContext(ctx);
  vm.runInContext(actionSource, ctx);
  ctx.readTemplateCard = () => ({identifier: 'shared', prompt: 'changed'});
  await handler({target: {closest: selector => selector === '#addTemplate' ? {} : null}});
  assert.equal(ctx.templates[1].created_by, '<draft-owner>');
  assert.match(sandbox.templateCard(ctx.templates[1], 1), /创建用户：&lt;draft-owner&gt;/);
  await handler({target: {closest: selector => selector === '.template-card[data-index]' ? {dataset: {index: '1'}} : selector === '.template-cancel' ? {} : null}});
  assert.equal(ctx.templates.length, 1, 'cancel removes the unsaved draft');
  const pending = handler({target: {closest: selector => selector === '.template-card[data-index]' ? savedCard : selector === '.template-save' ? {} : null}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(item.updated_by, '<current-user>');
  assert.equal(editor.name, '<current-user>', 'editor updates before the list reload completes using textContent');
  assert.equal(editor.title, '最后修改用户：<current-user>');
  finishReload();
  await pending;
  assert.deepEqual(apiCalls.map(call => call.url), ['/jxai/apijson/manager/templates/shared', '/jxai/apijson/template/sync-one'], 'save completes before single-template Redis sync');
  assert.deepEqual(JSON.parse(apiCalls[1].options.body), {identifier: 'shared'});
  await sync.onclick();
  assert.equal(apiCalls[2].url, '/jxai/apijson/template/sync', 'manual Redis sync remains full sync');
  console.log('PASS immediate latest-editor update, automatic single-template sync and manual full sync');
})().catch(error => {console.error(error); process.exitCode = 1;});

(async () => {
  let handler;
  const apiCalls = [], alerts = [];
  const editor = {textContent: '', appendChild(node) {this.name = node.textContent;}};
  const item = {identifier: 'shared'};
  const savedCard = {dataset: {index: '0'}, querySelector: () => editor};
  const ctx = {
    templates: [item], managerUserDisplayName: value => value,
    $: id => id === 'syncTemplates' ? {} : {addEventListener(_type, fn) {handler = fn;}},
    setManagerPermission() {}, document: {querySelectorAll: () => [savedCard], createElement: () => ({})},
    uiConfirm: async () => true,
    uiAlert: message => alerts.push(message), readTemplateCard: () => ({identifier: 'shared', prompt: 'changed'}),
    api: async url => {apiCalls.push(url);if(url.includes('/sync-one'))throw new Error('Redis unavailable');return {updated_by: 'editor'};},
    loadTemplates: async () => {},
  };
  vm.createContext(ctx);
  vm.runInContext(actionSource, ctx);
  ctx.readTemplateCard = () => ({identifier: 'shared', prompt: 'changed'});
  await handler({target: {closest(selector) {return selector === '.template-card[data-index]' ? savedCard : selector === '.template-save' ? {} : null;}}});
  assert.deepEqual(apiCalls, ['/jxai/apijson/manager/templates/shared', '/jxai/apijson/template/sync-one']);
  assert.deepEqual(alerts, ['模板已保存，但同步Redis失败：Redis unavailable']);
  console.log('PASS saved template is reported separately when Redis sync fails');
})().catch(error => {console.error(error); process.exitCode = 1;});
