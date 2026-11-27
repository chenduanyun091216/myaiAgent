const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const template = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const stopIcon = template.match(/<svg id="dbwRunSqlStop"[^>]*>([\s\S]*?)<\/svg>/);
assert.ok(stopIcon, 'the stop button must have an icon');
assert.match(stopIcon[1], /<circle\b/, 'the stop icon should use a circular outline');
assert.match(stopIcon[1], /<rect\b/, 'the stop icon should retain a centered stop square');
const start = source.indexOf('  function isReadOnlySql(');
const end = source.indexOf('  async function formatSql(', start);
assert.ok(start >= 0 && end > start, 'query stop helpers and runQuery must exist');

function createContext(sql, deferred) {
  const query = {id: 1, sql};
  const editor = {value: sql, selectionStart: 0, selectionEnd: 0, scrollTop: 0, focus() {}, setSelectionRange() {}};
  const label = {textContent: '运行SQL'};
  const icon = hidden => ({hidden, toggleAttribute(name, value) { assert.equal(name, 'hidden'); this.hidden = value; }});
  const play = icon(false);
  const stop = icon(true);
  const loading = icon(true);
  const button = {disabled: false, setAttribute(name, value) { this[name] = value; }};
  const elements = {
    '#dbwSql': editor,
    '#dbwRunSql': button,
    '#dbwRunSqlLabel': label,
    '#dbwRunSqlPlay': play,
    '#dbwRunSqlStop': stop,
    '#dbwRunSqlLoading': loading,
    '#dbwExportStatus': {textContent: ''},
  };
  const requests = [];
  const statuses = [];
  const context = {
    QUERY_PAGE_SIZE: 20,
    window: {crypto: {randomUUID: () => '12345678-1234-1234-1234-123456789abc'}},
    state: {running: false, activeId: 1, database: 'mysql'},
    activeQuery: () => query,
    selectSql: () => sql,
    $: selector => elements[selector] || {textContent: ''},
    postApi: (path, payload) => {
      requests.push({path, payload});
      if (payload?.cancel_query_id) return Promise.resolve({success: true});
      return new Promise((resolve, reject) => { deferred.resolve = resolve; deferred.reject = reject; });
    },
    confirmAction: async () => true,
    setStatus(message, error = false) { statuses.push({message, error}); },
    updateResultActions() {},
    updateResultPagination() {},
    tableActions: {syncExportButtons() {}},
    renderResult() {},
    loadObjects: async () => {},
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end), context);
  return {context, query, requests, button, label, play, stop, loading, deferred, statuses};
}

async function main() {
  const read = createContext('/* report */\nWITH c AS (SELECT 1) SELECT * FROM c', {});
  assert.equal(read.context.isReadOnlySql('-- note\nSELECT 1'), true);
  assert.equal(read.context.isReadOnlySql('/* note */ WITH c AS (SELECT 1) SELECT * FROM c'), true);
  assert.equal(read.context.isReadOnlySql('UPDATE t SET a=1'), false);
  assert.equal(read.context.isReadOnlySql('/* unfinished SELECT 1'), false);

  const runningRead = createContext('SELECT 1', {});
  const readPromise = runningRead.context.runQuery();
  assert.equal(runningRead.requests[0].payload.query_id, '12345678123412341234123456789abc');
  assert.notEqual(runningRead.requests[0].payload.include_total, true, 'the first page must not wait for COUNT');
  assert.equal(runningRead.requests[0].payload.page_size, 20);
  assert.equal(runningRead.label.textContent, '停止执行');
  assert.equal(runningRead.button.disabled, false);
  assert.equal(runningRead.play.hidden, true);
  assert.equal(runningRead.stop.hidden, false);
  await runningRead.context.stopRunningQuery();
  assert.equal(JSON.stringify(runningRead.requests[1].payload), JSON.stringify({cancel_query_id: '12345678123412341234123456789abc'}));
  assert.equal(runningRead.label.textContent, '正在停止…');
  runningRead.deferred.resolve({rows: [], columns: [], statement_type: 'select', duration_ms: 1});
  await readPromise;
  assert.equal(runningRead.label.textContent, '运行SQL');
  assert.equal(runningRead.stop.hidden, true);

  const stopped = createContext('SELECT 1', {});
  const existingResult = {rows: [{id: 1}], loading: false, error: ''};
  stopped.query.result = existingResult;
  const stoppedPromise = stopped.context.runQuery();
  stopped.deferred.reject(Object.assign(new Error('SQL 已停止'), {status: 409, data: {cancelled: true}}));
  await stoppedPromise;
  assert.equal(stopped.query.result, existingResult, 'cancellation keeps the previously displayed result');
  assert.deepEqual(stopped.statuses.at(-1), {message: 'SQL已停止', error: false});

  const runningWrite = createContext('UPDATE t SET a=1', {});
  const writePromise = runningWrite.context.runQuery();
  assert.equal('query_id' in runningWrite.requests[0].payload, false);
  assert.equal(runningWrite.context.state.activeQueryCanStop, false);
  assert.equal(runningWrite.label.textContent, '执行中…');
  assert.equal(runningWrite.button.disabled, true);
  assert.equal(runningWrite.stop.hidden, true);
  assert.equal(runningWrite.play.hidden, true);
  assert.equal(runningWrite.loading.hidden, false);
  runningWrite.deferred.resolve({rows: [], columns: [], statement_type: 'update'});
  await writePromise;
  assert.equal(runningWrite.play.hidden, false);
  assert.equal(runningWrite.loading.hidden, true);
  assert.match(source, /if \(state\.activeQueryCanStop\) stopRunningQuery\(\);/);

  const createSql = 'CREATE TABLE example (id INT)';
  const indexWarning = 'SQL AI 索引未就绪或正在刷新；请刷新 AI SQL 元数据';
  const created = createContext(createSql, {});
  const createdPromise = created.context.runQuery(true);
  created.deferred.resolve({success: true, rows: [], columns: [], statement_type: 'create table', cache_warning: indexWarning});
  await createdPromise;
  assert.ok(!created.statuses.some(status => status.error), 'a successful CREATE with a cache warning must not show an error dialog');
  assert.equal(created.query.result.ddl?.message, '建表成功');
  assert.equal(created.query.result.ddl?.warning, indexWarning);
  assert.equal(created.label.textContent, '运行SQL');

  const staleList = createContext(createSql, {});
  staleList.context.loadObjects = async () => false;
  const staleListPromise = staleList.context.runQuery(true);
  staleList.deferred.resolve({success: true, rows: [], columns: [], statement_type: 'create table'});
  await staleListPromise;
  assert.equal(staleList.query.result.ddl?.message, '建表成功');
  assert.match(staleList.query.result.ddl?.warning || '', /对象列表刷新失败/);
  assert.ok(!staleList.statuses.some(status => status.error));

  const failedPromise = created.context.runQuery(true);
  created.deferred.reject(new Error('表已存在'));
  await failedPromise;
  assert.ok(!created.query.result?.ddl, 'a failed attempt must clear the previous DDL success message');
  assert.deepEqual(created.statuses.at(-1), {message: '表已存在', error: true});

  const paged = createContext('SELECT id FROM example', {});
  paged.query.result = {sql: paged.query.sql, database: 'mysql', rows: Array.from({length: 20}), columns: ['id'], page: 1, pageSize: 20, hasMore: true};
  const nextPage = paged.context.runQuery(false, 2);
  assert.equal(paged.requests[0].payload.page_size, 20);
  assert.equal(paged.requests[0].payload.page, 2);
  assert.equal(paged.requests[0].payload.page_count, undefined);
  paged.deferred.resolve({rows: Array.from({length: 20}), columns: ['id'], page_size: 20, has_more: true, statement_type: 'select'});
  await nextPage;
  assert.equal(paged.query.result.page, 2);
  assert.equal(paged.query.result.rows.length, 40);
  let renders = 0;
  paged.context.renderResult = () => { renders++; };
  const batchPromise = paged.context.runQuery(false, 3, 5);
  assert.equal(paged.requests[1].payload.page_count, 5);
  assert.equal(paged.requests[1].payload.page_size, 20);
  assert.equal(renders, 0, 'starting a page request must leave the rendered rows in place');
  paged.deferred.resolve({rows: Array.from({length: 100}), columns: ['id'], page_size: 20, has_more: true, statement_type: 'select'});
  await batchPromise;
  assert.equal(paged.query.result.page, 7);
  assert.equal(paged.query.result.rows.length, 140);
  assert.equal(renders, 1);
  console.log('PASS SQL cancellation, write-operation lock and DDL outcome feedback');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
