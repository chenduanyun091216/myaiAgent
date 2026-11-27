const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  async function runQuery(');
const end = source.indexOf('  async function formatSql(', start);
assert.ok(start >= 0 && end > start, 'runQuery must exist');

const sql = 'SELECT id FROM users WHERE active = 1;';
const query = {id: 1, sql};
const editor = {
  value: sql,
  selectionStart: 7,
  selectionEnd: 25,
  scrollTop: 32,
  focused: true,
  focus() { this.focused = true; },
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
};
const runButton = {disabled: false};
let requestCount = 0;
const context = {
  QUERY_PAGE_SIZE: 20,
  state: {running: false, activeId: 1, database: 'mysql'},
  activeQuery: () => query,
  selectSql: () => sql,
  isReadOnlySql: () => true,
  createQueryId: () => 'a'.repeat(32),
  setRunButton() {},
  $: selector => selector === '#dbwSql' ? editor : selector === '#dbwRunSql' ? runButton : {textContent: ''},
  postApi: async () => {
    requestCount++;
    if (requestCount === 1) {
      const error = new Error('confirmation required');
      error.status = 409;
      error.data = {requires_confirmation: true, statement_type: 'update', sql};
      throw error;
    }
    return {rows: [], columns: [], statement_type: 'update', affected_rows: 1, duration_ms: 5};
  },
  async confirmAction() {
    editor.focused = false;
    editor.selectionStart = editor.selectionEnd = 7;
    return true;
  },
  async setStatus() {},
  updateResultActions() {},
  updateResultPagination() {},
  tableActions: {syncExportButtons() {}},
  renderResult() {},
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

(async () => {
  await context.runQuery();
  assert.equal(requestCount, 2, 'confirmed SQL is submitted again');
  assert.equal(editor.focused, true, 'the SQL editor regains focus after confirmation');
  assert.equal(editor.selectionStart, 7);
  assert.equal(editor.selectionEnd, 25, 'the original SQL selection remains selected');
  assert.equal(editor.scrollTop, 32, 'the SQL editor scroll position is preserved');
  console.log('PASS SQL selection and scroll position survive write confirmation');
})().catch(error => { console.error(error); process.exitCode = 1; });
