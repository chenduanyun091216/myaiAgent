const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const managerCoreSource = require('./manager_core_source');

const source = fs.readFileSync('static/manager/vector/permissions.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('vector/permissions.js'), 'permissions load after shared collection and user globals');
const start = source.indexOf('let managerCollectionOwners={};');
assert.ok(start >= 0, 'collection permission block exists in the vector module');

const calls = [];
const button = {hidden: true};
const documentField = {disabled: true, readOnly: false, closest() {return this.wrapper;}};
documentField.wrapper = {id: 'docTextField'};
const metadataField = {disabled: true, readOnly: false, closest() {return this.wrapper;}};
metadataField.wrapper = {id: 'docMetadataField'};
const importCard = {inert: true};
let badge = null;
const currentCollection = {
  querySelector(selector) {return selector === '.current-collection-owner' ? badge : null;},
  append(...items) {this.appended = items; badge = items[1];},
};
const collectionSelect = {addEventListener(type, callback) {this[type] = callback;}};
const targets = [];
const document = {
  querySelector(selector) {
    return ({
      '#documentRows': {},
      '#vectorImportedFiles': {},
      '#templateRows': {},
      '#collectionSelect': collectionSelect,
      '.current-collection': currentCollection,
      '#docText': documentField,
      '#docMetadata': metadataField,
      '#view-vector .import-card': importCard,
    })[selector] || null;
  },
  querySelectorAll(selector) {
    if (selector === '#clearDocuments,#syncVectorDocuments,#deleteCollection,#saveDocument,#documentRows button,#vectorImportedFiles [data-vector-file-delete]') return [button];
    if (selector === '#docText,#docMetadata') return [documentField, metadataField];
    return [];
  },
  createElement(tag) {return {tagName: tag, textContent: ''};},
};
const sandbox = {
  document,
  window: null,
  managerCurrentUser: {username: 'reader', is_admin: false},
  collection() {return 'alpha';},
  managerUserDisplayName(username) {return `label:${username}`;},
  setManagerPermission(control, allowed, hint) {calls.push({control, allowed, hint});},
  MutationObserver: class {constructor(callback) {this.callback = callback;} observe(target, options) {targets.push({target, options, callback: this.callback});}},
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(`function updateCurrentCollection(){calls.push({baseUpdate:true});}\n${source.slice(start)}\nthis.testCollectionPermissions={manage:managerCanManageCollection, apply:applyVectorCollectionPermissions, badge:syncCurrentCollectionOwnerBadge, owners(value){managerCollectionOwners=value;}};`, sandbox);

const permissions = sandbox.testCollectionPermissions;
permissions.owners({alpha: 'owner'});
assert.equal(permissions.manage('alpha'), false, 'another user cannot manage an owned collection');
assert.equal(permissions.manage('missing'), false, 'collection without owner stays restricted to the default owner');
sandbox.managerCurrentUser = {username: 'owner', is_admin: false};
assert.equal(permissions.manage('alpha'), true, 'collection owner can manage');
sandbox.managerCurrentUser = {username: 'admin', is_admin: true};
assert.equal(permissions.manage('alpha'), true, 'administrator can manage');
sandbox.managerCurrentUser = {username: 'reader', is_admin: false};
permissions.apply();
assert.equal(button.hidden, false, 'restricted action remains visible for permission feedback');
assert.equal(documentField.disabled, false);
assert.equal(documentField.readOnly, true);
assert.equal(metadataField.disabled, false);
assert.equal(metadataField.readOnly, true);
assert.equal(importCard.inert, false);
assert.ok(calls.filter(call => call.control && call.control !== undefined).every(call => call.allowed === false));
assert.ok(calls.some(call => call.control === button && call.hint === '无权修改该collection，仅创建者或管理员可操作'));
assert.ok(calls.some(call => call.control === documentField.wrapper));
assert.ok(calls.some(call => call.control === importCard));

permissions.badge();
assert.equal(currentCollection.appended[0], ' · ');
assert.equal(currentCollection.appended[1], badge);
assert.equal(badge.textContent, 'label:owner · 只读');
sandbox.managerCurrentUser = {username: 'owner', is_admin: false};
permissions.badge();
assert.equal(badge.textContent, 'label:owner');
permissions.owners({alpha: ''});
permissions.badge();
assert.equal(badge.textContent, '');

assert.equal(targets.length, 4, 'mutation observers watch vector content and owner labels');
assert.equal(typeof collectionSelect.change, 'function', 'collection changes reapply permissions');
assert.equal(sandbox.managerCanManageCollection, permissions.manage, 'legacy window export remains available');
console.log('PASS vector collection owner checks, permission feedback, badge and observers');

async function testAdministratorCollectionCatalog() {
  const source = fs.readFileSync('static/manager/vector/documents-ui.js', 'utf8');
  const load = source.slice(source.indexOf('async function loadCollections('), source.indexOf('function updateCurrentCollection('));
  const select = {value: 'abao_admin', innerHTML: ''};
  const requests = [];
  const context = {
    $: id => id === 'collectionSelect' ? select : {},
    collection: () => select.value,
    api: async (path, options) => {
      requests.push([path, JSON.parse(options.body)]);
      return {default_collection: 'abao_admin', collections: [
        {name: 'abao_admin', document_count: 2, owner_username: 'admin'},
        {name: 'jxai-internal-nl2sql-fields', document_count: 17, internal: true},
        {name: 'other_private', document_count: 1},
      ]};
    },
    escapeHtml: String,
    managerUserDisplayName: String,
    resetDocumentForm() {},
    updateCurrentCollection() {},
    loadDocuments() {assert.equal(select.value, 'abao_admin');},
    uiAlert(message) {assert.fail(message);},
  };
  vm.createContext(context);
  vm.runInContext(load, context);
  await context.loadCollections(true);
  await context.loadCollections();
  assert.deepEqual(requests, [
    ['/jxai/apijson/chromadb/collections/personal', {include_all: true}],
    ['/jxai/apijson/chromadb/collections', {include_all: true}],
  ]);
  assert.match(select.innerHTML, /value="jxai-internal-nl2sql-fields"[^>]+系统索引/);
  assert.match(select.innerHTML, /value="other_private"/);
  assert.doesNotMatch(select.innerHTML, / disabled/);
  console.log('PASS administrator collection catalog and enabled inventory options');
}

testAdministratorCollectionCatalog().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
