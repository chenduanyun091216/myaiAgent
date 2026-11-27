const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/app-config.js', 'utf8');
const baseLoader = source.match(/async function loadAppConfig\(\)\{[^\n]+\}/)?.[0];
const wrapperStart = source.indexOf('const loadManagerAppConfigBase=loadAppConfig;');
const wrapperEnd = source.indexOf(";document.querySelector('#saveAppConfig')?.addEventListener('click',async event=>", wrapperStart);
const syncStart = source.indexOf('const syncManagerChatRewriteConfig=async()=>');
const syncEnd = source.indexOf(';const managerChatRewriteObserver', syncStart);
assert.ok(baseLoader, 'the base configuration loader exists');
assert.ok(wrapperStart >= 0 && wrapperEnd > wrapperStart, 'the shared configuration loader wrapper exists');
assert.doesNotMatch(source, /\bappView\.innerHTML\s*=/, 'rendering config cards preserves the prepared view-scroll container');
assert.match(source, /appConfigGridContainer\?\.querySelector\('\.import-batch-card'\)/, 'the document import card is retained when the grid is rebuilt');
assert.match(source, /manager_chat_answer_validation_enabled:\$\('appManagerChatAnswerValidation'\)\.checked/, 'the validation switch is included in the saved application config');

function harness(fail = false) {
  const elements = new Map();
  const notices = [];
  let requests = 0;
  const scopeRows = [];
  const corsOrigins = { value: "" };
  const corsEditor = {
    querySelector: selector => selector === "textarea" ? corsOrigins : { replaceChildren: () => { scopeRows.length = 0; } },
    _addScope: (value, focus = true) => scopeRows.push({ value, focus }),
  };
  elements.set("appCorsAllowedOrigins", corsOrigins);
  const context = {
    api: async path => {
      assert.equal(path, '/jxai/apijson/manager/app-config');
      requests += 1;
      if (fail) throw new Error('配置接口不可用');
      return { config: {
        cors_allowed_origins: ['https://example.test'],
        sql_table_scope: ['allowed_table'],
        import_batch_size: 1,
        import_max_file_bytes: 73400320,
        import_task_timeout: 420,
        manager_chat_rewrite_enabled: false,
        manager_chat_answer_validation_enabled: false,
        manager_chat_stream_enabled: false,
        manager_chat_sql_mode: 'agent',
        manager_chat_tokens_per_second: 80,
      } };
    },
    $: id => {
      if (!elements.has(id)) elements.set(id, { value: '', checked: false, dataset: {} });
      return elements.get(id);
    },
    appView: { querySelectorAll: selector => selector === ".scope-editor" ? [corsEditor] : [] },
    // The embedded collection editor has no editable table rows.
    document: { querySelectorAll: selector => selector === ".scope-editor"
      ? [corsEditor, { querySelector: () => null }] : [] },
    setProxyRoutes() {},
    ensureManagerChatOutputConfig() {},
    managerChatRewriteEnabled: true,
    managerChatStreamEnabled: true,
    managerChatSqlMode: 'toolkit',
    managerChatTokensPerSecond: 100,
    managerChat: { sqlMode: 'toolkit' },
    uiAlert: message => notices.push(message),
  };
  vm.createContext(context);
  const wrapper = source.slice(wrapperStart, wrapperEnd);
  const sync = syncStart >= 0 && syncEnd > syncStart ? source.slice(syncStart, syncEnd) : '';
  vm.runInContext(`${baseLoader}\n${wrapper}\n${sync}\nglobalThis.loadConfigForTest=loadAppConfig;`, context);
  return { context, elements, notices, scopeRows, get requests() { return requests; } };
}

async function main() {
  const success = harness();
  await success.context.loadConfigForTest();
  assert.deepEqual(success.notices, [], 'loading global settings must skip the embedded application editors');
  if (typeof success.context.syncManagerChatRewriteConfig === 'function') {
    await success.context.syncManagerChatRewriteConfig();
  }
  assert.deepEqual(success.scopeRows, [{ value: 'https://example.test', focus: false }], 'loading saved origins must not focus their inputs or scroll the page');
  assert.equal(success.requests, 1, 'one page load reads application configuration once');
  assert.equal(success.elements.get('appSqlTables').value, 'allowed_table');
  assert.equal(success.elements.get('appImportBatchSize')?.value, 1, 'refresh restores the saved import batch instead of the markup default of 4');
  assert.equal(success.elements.get('appImportMaxFileMb')?.value, 70);
  assert.equal(success.elements.get('appImportTimeoutMinutes')?.value, 7);
  assert.equal(success.elements.get('appManagerChatRewrite').checked, false);
  assert.equal(success.elements.get('appManagerChatAnswerValidation').checked, false);
  assert.equal(success.context.managerChatStreamEnabled, false);
  assert.equal(success.context.managerChat.sqlMode, 'agent');
  assert.equal(success.context.managerChatTokensPerSecond, 80);
  assert.deepEqual(success.notices, []);

  const failure = harness(true);
  let loadError = null;
  try {
    await failure.context.loadConfigForTest();
  } catch (error) {
    loadError = error;
  }
  assert.equal(loadError, null, 'a failed config read is handled by the existing alert path');
  assert.equal(failure.requests, 1, 'failure does not trigger a second config read');
  assert.deepEqual(failure.notices, ['配置接口不可用']);
  console.log('PASS application configuration loads once and handles read failures');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
