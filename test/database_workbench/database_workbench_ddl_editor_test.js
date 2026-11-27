const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const page = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const script = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(page, /<div id="dbwDdlEditorWrap"[^>]*hidden[\s\S]*?<textarea id="dbwDdlEditor"/);
assert.match(page, /<button[^>]*id="dbwSaveDdl"[^>]*>保存<\/button>/);
const actions = page.match(/<div id="dbwDdlActions"[\s\S]*?<\/div>/)?.[0] || '';
for (const id of ['dbwSaveDdl', 'dbwEditDdl', 'dbwCopyDdl']) assert.ok(actions.includes(`id="${id}"`));
assert.ok(/\$\('#dbwSaveDdl'\)\.addEventListener\('click', \(\) => saveObjectDdl\(\)\)/.test(script));
assert.ok(/postApi\('\/jxai\/apijson\/manager\/r\/10', \{database, name, sql, confirm_write: confirmed\}/.test(script));
assert.ok(/\.dbw-ddl-editor\s*\{/.test(styles));
assert.ok(/database-workbench\.js\?v=\d{8}-[\w-]+/.test(manager));

const start = script.indexOf('  function makeReplaceableDdl(');
const end = script.indexOf('  async function formatViewDdl(', start);
assert.ok(start >= 0 && end > start, 'DDL replacement helper must be defined before view formatting');
const context = {};
vm.createContext(context);
vm.runInContext(script.slice(start, end), context);

assert.equal(
  context.makeReplaceableDdl('mysql', 'VIEW', 'CREATE ALGORITHM=UNDEFINED VIEW v AS SELECT 1'),
  'CREATE OR REPLACE ALGORITHM=UNDEFINED VIEW v AS SELECT 1',
);
assert.equal(
  context.makeReplaceableDdl('oracle', 'PROCEDURE', 'CREATE PROCEDURE p AS BEGIN NULL; END;'),
  'CREATE OR REPLACE PROCEDURE p AS BEGIN NULL; END;',
);
assert.equal(
  context.makeReplaceableDdl('mysql', 'PROCEDURE', 'CREATE DEFINER=`user`@`host` PROCEDURE p() SELECT 1'),
  'CREATE DEFINER=`user`@`host` PROCEDURE p() SELECT 1',
  'MySQL procedure DDL must remain unchanged for the explicit drop-and-create flow',
);

const saveStart = script.indexOf('  async function executeDdlWithConfirmation(');
const saveEnd = script.indexOf('  async function confirmMetadataRefresh(', saveStart);
assert.ok(saveStart >= 0 && saveEnd > saveStart, 'DDL save flow must remain independently testable');

function createSaveContext({database, objectType, sql, postApi, confirm = true}) {
  const nodes = new Map();
  const node = selector => {
    if (!nodes.has(selector)) nodes.set(selector, {value: '', textContent: '', disabled: false, hidden: false});
    return nodes.get(selector);
  };
  node('#dbwDdlEditor').value = sql;
  const detail = {database, name: 'refresh_staff', object_type: objectType, ddl: sql};
  const state = {database, object: {detail}, objectBusy: false, loadingObjects: false, running: false, objects: {routines: []}};
  const confirmations = [], notices = [];
  const sandbox = {
    state,
    $: node,
    postApi,
    confirmAction: async message => { confirmations.push(message); return confirm; },
    setObjectStatus: async (...args) => notices.push(args),
    loadObjects: async () => true,
    formatViewDdl: async value => value,
    makeReplaceableDdl: context.makeReplaceableDdl,
    isMysqlProcedureDdl: context.isMysqlProcedureDdl,
    showObject: updated => { state.object = {detail: updated, procedureDropped: false}; },
    renderObjects() {},
  };
  vm.createContext(sandbox);
  vm.runInContext(script.slice(saveStart, saveEnd), sandbox);
  return {sandbox, state, node, confirmations, notices};
}

(async () => {
  const viewCalls = [];
  const viewSql = 'CREATE OR REPLACE VIEW staff_summary AS SELECT 1 AS id';
  const view = createSaveContext({
    database: 'mysql', objectType: 'VIEW', sql: viewSql,
    async postApi(url, payload) {
      viewCalls.push({url, payload});
      if (url.endsWith('/r/02')) return {database: 'mysql', name: 'refresh_staff', object_type: 'VIEW', ddl: viewSql};
      if (!payload.confirm_write) {
        const error = new Error('confirm');
        error.status = 409;
        error.data = {requires_confirmation: true, statement_type: 'create view', sql: viewSql};
        throw error;
      }
      return {statement_type: 'create view', duration_ms: 4};
    },
  });
  await view.sandbox.saveObjectDdl();
  assert.equal(viewCalls[0].url, '/jxai/apijson/manager/common-tools/r/01');
  assert.equal(viewCalls[0].payload.sql, viewSql, 'save must submit the edited script text');
  assert.equal(viewCalls[1].payload.confirm_write, true);
  assert.equal(viewCalls[2].url, '/jxai/apijson/manager/r/02');
  assert.match(view.node('#dbwDdlStatus').textContent, /保存成功/);
  assert.equal(view.confirmations.length, 1, 'writes must keep the existing confirmation flow');

  const procedureCalls = [];
  const procedureSql = 'CREATE DEFINER=`user`@`host` PROCEDURE refresh_staff() SELECT 1';
  const procedure = createSaveContext({
    database: 'mysql', objectType: 'PROCEDURE', sql: procedureSql,
    async postApi(url, payload) {
      procedureCalls.push({url, payload});
      if (url.endsWith('/r/02')) return {database: 'mysql', name: 'refresh_staff', object_type: 'PROCEDURE', ddl: procedureSql};
      if (!payload.confirm_write) {
        const error = new Error('confirm');
        error.status = 409;
        error.data = {requires_confirmation: true, statement_type: 'drop procedure', sql: 'DROP PROCEDURE `refresh_staff`'};
        throw error;
      }
      return {statement_type: 'create procedure', duration_ms: 8};
    },
  });
  await procedure.sandbox.saveObjectDdl();
  assert.equal(procedure.confirmations.length, 1);
  assert.match(procedure.confirmations[0], /自动尝试恢复旧定义/);
  assert.equal(procedureCalls[0].url, '/jxai/apijson/manager/r/10');
  assert.equal(procedureCalls[0].payload.confirm_write, false);
  assert.equal(procedureCalls[1].url, '/jxai/apijson/manager/r/10');
  assert.equal(procedureCalls[1].payload.sql, procedureSql);
  assert.equal(procedureCalls[1].payload.confirm_write, true);
  assert.match(procedure.node('#dbwDdlStatus').textContent, /保存成功/);

  let cancelledCalls = 0;
  const cancelled = createSaveContext({
    database: 'mysql', objectType: 'PROCEDURE', sql: procedureSql, confirm: false,
    async postApi(url, payload) {
      cancelledCalls++;
      assert.equal(url, '/jxai/apijson/manager/r/10');
      assert.equal(payload.confirm_write, false);
      const error = new Error('confirm');
      error.status = 409;
      error.data = {requires_confirmation: true, statement_type: 'drop procedure', sql: 'DROP PROCEDURE `refresh_staff`'};
      throw error;
    },
  });
  await cancelled.sandbox.saveObjectDdl();
  assert.equal(cancelledCalls, 1, 'cancelling after the server confirmation challenge must not submit the confirmed replacement');
  assert.equal(cancelled.node('#dbwDdlStatus').textContent, '已取消保存');

  const recoverCalls = [];
  let failCreate = true;
  const originalSql = 'CREATE DEFINER=`user`@`host` PROCEDURE refresh_staff() SELECT 2';
  const recover = createSaveContext({
    database: 'mysql', objectType: 'PROCEDURE', sql: procedureSql,
    async postApi(url, payload) {
      recoverCalls.push({url, payload});
      if (url.endsWith('/r/10')) {
        if (!payload.confirm_write) {
          const error = new Error('confirm');
          error.status = 409;
          error.data = {requires_confirmation: true, statement_type: 'drop procedure', sql: 'DROP PROCEDURE `refresh_staff`'};
          throw error;
        }
        if (failCreate) {
          failCreate = false;
          const error = new Error('compile failed');
          error.status = 400;
          error.data = {restored: true, recovery_ddl: originalSql};
          throw error;
        }
        return {statement_type: 'create procedure', duration_ms: 2};
      }
      return {database: 'mysql', name: 'refresh_staff', object_type: 'PROCEDURE', ddl: procedureSql};
    },
  });
  await recover.sandbox.saveObjectDdl();
  assert.equal(recover.state.object.detail.ddl, originalSql);
  assert.match(recover.node('#dbwDdlStatus').textContent, /旧过程已恢复/);
  assert.equal(recoverCalls.filter(call => call.url.endsWith('/r/10')).length, 2);

  const partialOriginal = 'CREATE PROCEDURE refresh_staff() SELECT 3';
  const partial = createSaveContext({
    database: 'mysql', objectType: 'PROCEDURE', sql: procedureSql,
    async postApi(url, payload) {
      if (!payload.confirm_write) {
        const error = new Error('confirm');
        error.status = 409;
        error.data = {requires_confirmation: true, sql: 'DROP PROCEDURE `refresh_staff`'};
        throw error;
      }
      const error = new Error('new and restore failed');
      error.status = 500;
      error.data = {partial: true, recovery_ddl: partialOriginal};
      throw error;
    },
  });
  await partial.sandbox.saveObjectDdl();
  assert.match(partial.node('#dbwDdlStatus').textContent, /自动恢复失败/);
  assert.match(partial.notices[0][0], new RegExp(partialOriginal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));

  console.log('PASS editable object DDL toolbar, replaceable DDL, confirmations and automatic MySQL procedure recovery');
})().catch(error => { console.error(error); process.exitCode = 1; });
