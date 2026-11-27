const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
assert.match(source, /dbwFormatSql'\)\.addEventListener\('mousedown', event => event.preventDefault\(\)\)/);
const begin = source.indexOf('  async function formatSql(');
const finish = source.indexOf('  function newQuery(', begin);

async function check(value, start, end, formatted, mutate) {
  const query = {id: 4, sql: value};
  const editor = {
    value, selectionStart: start, selectionEnd: end,
    focus() {},
    setRangeText(text, start, end) { this.value = this.value.slice(0, start) + text + this.value.slice(end); },
    setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
  };
  const requests = [], statuses = [];
  const context = {
    state: {activeId: 4, database: 'mysql'}, activeQuery: () => query,
    $: () => editor, paintEditor() {},
    setEditor(value) { editor.value = value; },
    setStatus: (...args) => statuses.push(args),
    postApi: async (url, body) => { requests.push(body); if (mutate) mutate(editor, context.state); return {sql: formatted}; },
  };
  vm.createContext(context);
  vm.runInContext(source.slice(begin, finish), context);
  await context.formatSql();
  return {query, editor, requests, statuses};
}
(async () => {
  const value = 'SELECT 1;\nselect a,b from staff;\nSELECT 2;';
  const start = value.indexOf('select'), end = value.indexOf('\nSELECT 2;');
  let result = await check(value, start, end, 'SELECT\n  a,\n  b\nFROM staff;');
  assert.equal(result.requests[0].sql, 'select a,b from staff;');
  assert.equal(result.editor.value, 'SELECT 1;\nSELECT\n  a,\n  b\nFROM staff;\nSELECT 2;');
  assert.equal(result.query.sql, result.editor.value);
  assert.equal(result.editor.selectionStart, start);
  assert.equal(result.editor.value.slice(result.editor.selectionStart, result.editor.selectionEnd), 'SELECT\n  a,\n  b\nFROM staff;');
  result = await check(value, start, end + 1, 'SELECT a, b FROM staff;');
  assert.equal(result.editor.value, 'SELECT 1;\nSELECT a, b FROM staff;\nSELECT 2;', 'selected trailing newline is preserved');
  result = await check(value, 5, 5, 'whole script');
  assert.equal(result.requests[0].sql, value);
  assert.equal(result.editor.value, 'whole script');
  result = await check(value, start - 1, start, 'whole script');
  assert.equal(result.requests[0].sql, value, 'a whitespace-only selection is not SQL');
  result = await check(value, start, end, 'late result', editor => { editor.value = 'new edit'; });
  assert.equal(result.editor.value, 'new edit');
  assert.equal(result.statuses.at(-1)[1], true);
  result = await check(value, start, end, 'late result', (editor, state) => { state.activeId = 5; });
  assert.equal(result.editor.value, value, 'switching query tabs prevents overwriting another draft');
  console.log('PASS selected-only formatting, selection retention, whole-script fallback and stale-result protection');
})().catch(error => { console.error(error); process.exitCode = 1; });
