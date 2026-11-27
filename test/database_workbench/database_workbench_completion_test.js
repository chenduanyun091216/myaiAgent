const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  function hideCompletions()');
const end = source.indexOf('  function acceptCompletion(', start);
const nodes = new Map();
const element = () => ({
  hidden: false,
  textContent: '',
  style: {},
  children: [],
  replaceChildren() { this.children = []; },
  append(...children) { this.children.push(...children); },
  addEventListener() {},
});
const node = selector => {
  if (!nodes.has(selector)) nodes.set(selector, element());
  return nodes.get(selector);
};
const textarea = Object.assign(element(), {
  value: 'SELECT * FROM sta',
  selectionStart: 17,
  selectionEnd: 17,
  scrollLeft: 0,
  scrollTop: 0,
  clientWidth: 800,
});
const requests = [];
const context = {
  state: {
    database: 'mysql', completionItems: [], completionSuppressedWord: '',
    completionRequestId: 0, completionTimer: null,
  },
  $: selector => selector === '#dbwSql' ? textarea : node(selector),
  window: {setTimeout, clearTimeout},
  postApi: async (url, payload) => {
    requests.push({url, payload});
    if (payload.table) return {tables: [], columns: [{name: 'staff_id', type: '字段', description: '员工编号'}]};
    if (payload.tables_only) return {tables: [{name: 'staff', type: '表', description: '员工信息'}], columns: []};
    return {tables: [{name: 'staff', type: '表', description: '员工信息'}], columns: [{name: 'staff_id', type: '字段', description: '员工编号'}]};
  },
  getComputedStyle: () => ({font: '12px monospace', paddingLeft: '14px', lineHeight: '20px'}),
  document: {
    createElement(tag) {
      if (tag === 'canvas') return {getContext: () => ({measureText: text => ({width: text.length * 7})})};
      return element();
    },
  },
  acceptCompletion() {},
  editorLineAt: position => textarea.value.slice(0, position).split('\n').length,
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

const wait = delay => new Promise(resolve => setTimeout(resolve, delay));

(async () => {
  context.updateCompletions();
  await wait(180);
  assert.equal(requests[0].url, '/jxai/apijson/manager/r/09');
  assert.equal(requests[0].payload.database, 'mysql');
  assert.equal(requests[0].payload.prefix, 'sta');
  assert.equal(requests[0].payload.table, '');
  assert.equal(requests[0].payload.tables_only, true);
  assert.equal(context.state.completionItems[0].label, 'staff');
  assert.equal(context.state.completionItems[0].type, '表');
  assert.equal(context.state.completionItems[0].description, '员工信息');
  assert.equal(node('#dbwSqlCompletions').children[0].children[1].textContent, '员工信息');
  assert.equal(node('#dbwSqlCompletions').children[0].title, 'staff · 员工信息');

  textarea.value = 'SELECT staff.sta';
  textarea.selectionStart = textarea.value.length;
  textarea.selectionEnd = textarea.selectionStart;
  context.updateCompletions();
  await wait(180);
  assert.equal(requests[1].payload.table, 'staff');
  assert.equal(requests[1].payload.tables_only, false);
  assert.equal(context.state.completionItems[0].label, 'staff_id');
  assert.equal(context.state.completionItems[0].type, '字段');
  assert.equal(context.state.completionItems[0].description, '员工编号');
  assert.equal(node('#dbwSqlCompletions').children[0].children[1].textContent, '员工编号');
  assert.equal(node('#dbwSqlCompletions').hidden, false);

  textarea.value = 'SELECT * FROM `import_test` t where t.';
  textarea.selectionStart = textarea.value.length;
  textarea.selectionEnd = textarea.selectionStart;
  context.updateCompletions();
  await wait(180);
  assert.equal(requests[2].payload.prefix, '');
  assert.equal(requests[2].payload.table, 'import_test');
  assert.equal(context.state.completionItems[0].label, 'staff_id');
  context.postApi = async () => ({tables: [], columns: [{name: 'status', type: '字段'}]});
  textarea.value = 'SELECT status';
  textarea.selectionStart = textarea.value.length;
  textarea.selectionEnd = textarea.selectionStart;
  context.updateCompletions();
  await wait(180);
  assert.equal(node('#dbwSqlCompletions').children[0].children[1].textContent, '字段', 'objects without comments retain their kind label');
  console.log('PASS prefix-based table and qualified-column suggestions');
})().catch(error => { console.error(error); process.exitCode = 1; });
