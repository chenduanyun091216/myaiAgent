const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const page = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
function helper(name, next) {
  const start = source.indexOf(`  function ${name}(`);
  assert.ok(start >= 0, `${name} is implemented`);
  return source.slice(start, source.indexOf(`  function ${next}(`, start));
}
const ctx = {};
vm.createContext(ctx);
vm.runInContext(helper('trimSqlWordSelection', 'findSqlIdentifierAt'), ctx);
const input = {value: 'SELECT staff_id  FROM staff', selectionStart: 7, selectionEnd: 17,
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }};
ctx.trimSqlWordSelection(input);
assert.equal(input.value.slice(input.selectionStart, input.selectionEnd), 'staff_id');

const copyStart = source.indexOf('  async function copyResultHeaders(');
assert.ok(copyStart >= 0);
let copied;
Object.assign(ctx, {activeQuery: () => ({result: {columns: ['id', 'name']}}), copyManagerText: async text => { copied = text; }, setStatus() {}, $: () => ({textContent: ''})});
vm.runInContext(source.slice(copyStart, source.indexOf('  async function loadAllRows(', copyStart)), ctx);
(async () => {
  await ctx.copyResultHeaders({columns: ['id', 'name']});
  assert.equal(copied, 'id\tname');
  await ctx.copyResultHeaders({columns: ['id', 'name']}, 'name');
  assert.equal(copied, 'name', 'copying the current header copies only the clicked column');
  const start = source.indexOf('  async function loadAllRows(');
  assert.ok(start >= 0);
  const begin = () => ({page: 1, pageSize: 20, hasMore: true, sql: 'SELECT id FROM example'});
  let result;
  let requests;
  let prompts;
  const reset = () => {
    result = begin();
    requests = [];
    prompts = [];
    ctx.activeQuery = () => ({result});
  };
  const simulate = total => async (_, page, pageCount) => {
    requests.push([page, pageCount]);
    const loaded = Math.min(total, (page + pageCount - 1) * result.pageSize);
    result.page = Math.ceil(loaded / result.pageSize);
    result.hasMore = loaded < total;
  };
  Object.assign(ctx, {state: {running: false}, updateResultPagination() {}});
  vm.runInContext(source.slice(start, source.indexOf('  async function runQuery(', start)), ctx);
  const pagination = vm.runInContext(`(${helper('updateResultPagination', 'applyResultColumnWidths').trim()})`, ctx);
  const buttons = new Map();
  ctx.$ = selector => {
    if (!buttons.has(selector)) buttons.set(selector, {});
    return buttons.get(selector);
  };
  pagination(begin());
  assert.equal(buttons.get('#dbwLoadMoreRows').textContent, '继续加载20行');
  assert.match(page, /id="dbwLoadMoreRows"[^>]*>继续加载20行<\/button>/);

  for (const total of [143, 2000]) {
    reset();
    ctx.runQuery = simulate(total);
    ctx.confirmAction = async () => assert.fail('the complete result needs no prompt');
    await ctx.loadAllRows(result);
    assert.deepEqual(requests, [[2, 99]], 'load all remaining rows in one bounded request');
    assert.equal(result.hasMore, false);
  }

  reset();
  ctx.runQuery = simulate(100000);
  ctx.confirmAction = async message => {
    prompts.push(result.page * result.pageSize);
    assert.match(message, /2,000|2000/);
    return prompts.length === 1;
  };
  await ctx.loadAllRows(result);
  assert.deepEqual(requests, [[2, 99], [101, 100]]);
  assert.deepEqual(prompts, [2000, 4000]);
  assert.equal(result.loadingAll, false);

  reset();
  ctx.runQuery = simulate(2001);
  ctx.confirmAction = async () => true;
  await ctx.loadAllRows(result);
  assert.deepEqual(requests, [[2, 99], [101, 100]]);
  assert.equal(result.hasMore, false);

  reset();
  ctx.runQuery = async () => { requests.push('failed'); };
  await ctx.loadAllRows(result);
  assert.deepEqual(requests, ['failed']);
  assert.equal(result.loadingAll, false);

  reset();
  ctx.runQuery = async () => { requests.push('stopped'); result.page++; result.loadingAll = false; };
  await ctx.loadAllRows(result);
  assert.deepEqual(requests, ['stopped']);

  reset();
  ctx.runQuery = simulate(4001);
  ctx.confirmAction = async () => { ctx.activeQuery = () => ({result: {}}); return true; };
  await ctx.loadAllRows(result);
  assert.deepEqual(requests, [[2, 99]], 'switching tabs during confirmation stops further requests');
  console.log('PASS header copying and confirmed load-all boundaries');
})().catch(error => { console.error(error); process.exitCode = 1; });
