const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const original = 'SELECT 1;\n\nSELECT 2;';
const start = original.indexOf('\n') + 1;
const sql = '-- 查一下员工人数\n-- 注意：性别取值尚未确认，请运行前确认\nSELECT\n  COUNT(*)\nFROM staff;';
const editor = {
  value: original, clientHeight: 100, scrollTop: 500,
  focus() {},
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
};
const question = {value: '查一下员工人数', disabled: false};
const panel = {hidden: false};
const query = {id: 4, sql: original};
const context = {
  state: {
    aiSqlIndexReady: true, aiSqlStatusRequestId: 7, database: 'mysql',
    aiSqlTargetQueryId: 4, activeId: 4, queries: [query],
    aiSqlRange: {start, end: start, source: original},
    selectedObject: 'tables:staff',
  },
  $: selector => ({'#dbwSql': editor, '#dbwAiSqlQuestion': question, '#dbwAiSqlInline': panel})[selector],
  getComputedStyle: () => ({lineHeight: '20px'}),
  postApi: async (_url, body) => {
    assert.equal(body.context_table, 'staff');
    return {can_insert: true, sql, clarification: null, warnings: ['性别取值尚未确认，请运行前确认'], validation: {valid: false, read_only: true}};
  },
  closeAiSqlInline() { panel.hidden = true; },
  paintEditor() {},
  setStatus() {},
  setAiSqlIndexStatus() {},
};
vm.createContext(context);
const helperStart = source.indexOf('  function replaceAiSqlLine(');
vm.runInContext(source.slice(helperStart, source.indexOf('  function setEditor(', helperStart)), context);
const generateStart = source.indexOf('  async function generateAiSql(');
vm.runInContext(source.slice(generateStart, source.indexOf('  async function refreshAiSqlIndex(', generateStart)), context);
(async () => {
  await context.generateAiSql();
  assert.equal(query.sql, `SELECT 1;\n${sql}\nSELECT 2;`);
  assert.equal(editor.value, query.sql);
  assert.equal(editor.selectionStart, start, 'caret belongs at the question comment, not at the end of generated SQL');
  assert.equal(editor.selectionEnd, start);
  assert.equal(editor.scrollTop, 0, 'the question comment is made visible');
  assert.equal(panel.hidden, true);
  assert.equal(question.disabled, false);
  console.log('PASS formatted SQL insertion preserves surrounding SQL and focuses the question comment');
})().catch(error => { console.error(error); process.exitCode = 1; });
