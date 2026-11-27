const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../static/manager/database-workbench/database-workbench.js'), 'utf8');
const dialogs = source.slice(source.indexOf('  let dialogQueue ='), source.indexOf('  function paintEditor()'));
const objectStatus = source.slice(source.indexOf('  function setObjectStatus('), source.indexOf('  function objectPayload()'));
const shown = [];
const pending = [];
const context = {
  document: {getElementById: () => null},
  modal(title, message, options) {
    shown.push({title, message, options});
    return new Promise((resolve, reject) => pending.push({resolve, reject}));
  },
  uiAlert() { throw new Error('Workbench messages must not use permission toasts'); },
};
vm.createContext(context);
vm.runInContext(dialogs + objectStatus, context);
vm.runInContext(source.slice(source.indexOf('  async function postApi('), source.indexOf('  let dialogQueue =')), context);
const flush = () => new Promise(setImmediate);

(async () => {
  const first = context.setStatus('SQL 已格式化');
  const failure = context.setObjectStatus('权限不足：POST /r/05 HTTP 403', true);
  await first;
  await flush();
  assert.equal(shown.length, 1);
  assert.equal(shown[0].title, '操作失败');
  assert.match(shown[0].message, /POST.*403/);
  pending.shift().resolve(true);
  await failure;

  const confirm = context.confirmAction('DROP TABLE example');
  const notice = context.setStatus('另一请求的错误', true);
  await flush();
  assert.equal(shown.length, 2);
  assert.equal(shown[1].title, '请确认');
  assert.equal(shown[1].options.confirm, true);
  pending.shift().resolve(false);
  assert.equal(await confirm, false);
  await flush();
  assert.equal(shown.length, 3);
  pending.shift().resolve(true);
  await notice;

  const broken = context.setStatus('dialog failure', true).catch(() => {});
  const recovered = context.setStatus('recovered', true);
  await flush();
  pending.shift().reject(new Error('dialog unavailable'));
  await broken;
  await flush();
  assert.equal(shown.at(-1).message, 'recovered');
  pending.shift().resolve(true);
  await recovered;
  context.fetch = async () => ({ok: true, status: 200, json: async () => { throw new SyntaxError('invalid response'); }});
  await assert.rejects(context.postApi('/test', {}), /服务器响应无效/);
  context.fetch = async () => ({ok: false, status: 403, json: async () => ({error: '权限不足'})});
  await assert.rejects(context.postApi('/test', {}), {message: /权限不足/, status: 403});
  context.fetch = async () => { throw new Error('Failed to fetch'); };
  await assert.rejects(context.postApi('/test', {}), /无法连接服务器/);
  vm.runInContext(source.slice(source.indexOf('  async function applySchema('), source.indexOf('  function visibleQueryIndexes(')), context);
  const fields = new Map();
  context.$ = selector => {
    if (!fields.has(selector)) fields.set(selector, {});
    return fields.get(selector);
  };
  const table = {name: 'staff', object_type: 'TABLE'};
  context.state = {database: 'mysql', object: {detail: table}};
  context.objectPayload = () => ({name: table.name});
  let objectsRefreshed = true;
  context.loadObjects = async (refresh, {showDialog}) => {
    assert.equal(refresh, false);
    assert.equal(showDialog, false);
    return objectsRefreshed;
  };
  context.showObject = detail => assert.equal(detail, table);
  const indexWarning = 'SQL AI 索引未就绪或正在刷新；请刷新 AI SQL 元数据';

  async function saveAndCheck(result, title, message, detailError) {
    const before = shown.length;
    context.postApi = async url => {
      if (url.endsWith('/r/02')) {
        if (detailError) throw detailError;
        return table;
      }
      assert.ok(url.endsWith('/r/05'));
      if (result instanceof Error) throw result;
      return result;
    };
    await context.applySchema();
    await flush();
    assert.equal(shown.length, before + 1);
    assert.equal(shown.at(-1).title, title);
    assert.equal(shown.at(-1).message, message);
    pending.shift().resolve(true);
    await flush();
  }
  await saveAndCheck({success: true, affected_statements: 1, message: '已应用 1 条结构修改', cache_warning: indexWarning},
    '保存成功', `已应用 1 条结构修改\n${indexWarning}`);
  await saveAndCheck({success: true, affected_statements: 1, message: '已应用 1 条结构修改'},
    '保存成功', '已应用 1 条结构修改');
  await saveAndCheck({success: true, affected_statements: 0, message: '表结构没有变化'},
    '提示', '表结构没有变化');
  objectsRefreshed = false;
  await saveAndCheck({success: true, affected_statements: 1, message: '已应用 1 条结构修改'},
    '保存成功', '已应用 1 条结构修改\n对象列表刷新失败，请手动刷新\n对象详情刷新失败，请手动刷新：连接异常',
    new Error('连接异常'));
  await saveAndCheck(new Error('表结构修改失败'), '操作失败', '表结构修改失败');
  console.log('PASS workbench dialogs and table schema save feedback');
})().catch(error => { console.error(error); process.exitCode = 1; });
