const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/app-config.js', 'utf8');
const dirtyStateSetup = source.slice(0, source.indexOf('const validateRagConfigOnSave'));
const switchStart = source.indexOf('const managerSwitchView=switchView;');
const switchEnd = source.indexOf('\nwindow.addEventListener', switchStart);
const switchWrapper = source.slice(switchStart, switchEnd);
const loadWrapperStart = source.indexOf('const loadManagerAppConfigBase=loadAppConfig;');
const loadWrapperEnd = source.indexOf(';document.querySelector', loadWrapperStart);
const loadWrapper = source.slice(loadWrapperStart, loadWrapperEnd);
const promptSource = fs.readFileSync('static/manager/app-config/query-prompts.js', 'utf8');

function harness() {
  const handlers = {};
  const context = {
    appView: { addEventListener: (type, handler) => { handlers[type] = handler; } },
  };
  vm.createContext(context);
  vm.runInContext(`${dirtyStateSetup}\nglobalThis.isDirty=()=>managerAppConfigDirty;`, context);
  return { context, handlers };
}

for (const type of ['input', 'change']) {
  const config = harness();
  config.handlers[type]({ target: { closest: selector => selector === '[data-app-config-autosave="true"]' ? {} : null } });
  assert.equal(config.context.isDirty(), false, `${type} from an auto-saved control is not marked dirty`);
  config.handlers[type]({ target: { closest: () => null } });
  assert.equal(config.context.isDirty(), true, `${type} from ordinary application config still marks the page dirty`);
}

const connection = harness();
const form = {dataset: {}};
const target = {form, name: 'model', closest: selector => selector === '.manager-connection-card'};
connection.handlers.input({target});
assert.equal(form.dataset.connectionDirty, 'true');
assert.equal(connection.context.isDirty(), false, 'editing a connection leaves general settings clean');
delete form.dataset.connectionDirty;
connection.handlers.change({target: {...target, name: ''}});
assert.equal(form.dataset.connectionDirty, undefined, 'selecting a test capability or default role is not a draft edit');

const manual = harness();
vm.runInContext('markManagerAppConfigDirty()', manual.context);
assert.equal(manual.context.isDirty(), true, 'programmatic collection changes mark config dirty');
assert.match(source, /overlayRoot=document\.getElementById\("shell"\)[\s\S]*?overlayRoot\.append\(menu\)/, 'collection menu escapes transformed scroll containers');

assert.match(promptSource, /query-prompts-log-toggle[^']*data-app-config-autosave="true"/, 'auto-saved controls declare their behavior in markup');

async function verifyConfigLoaderReturnsSavedValues() {
  const savedConfig = { llm_top_p: 1 };
  const context = {
    loadAppConfig: async () => savedConfig,
    ensureManagerChatOutputConfig() {},
    $: () => null,
  };
  vm.createContext(context);
  vm.runInContext(loadWrapper, context);
  assert.equal(await context.loadAppConfig(), savedConfig, 'the wrapped loader returns persisted values so discard can verify its reload');
}

async function verifyDiscardReloadsSavedConfig() {
  const calls = [];
  const context = {
    switchView: name => calls.push(`switch:${name}`),
    document: { querySelector: () => null },
    uiConfirm: async () => false,
    saveManagerAppConfig: async () => calls.push('save'),
    loadAppConfig: async () => { calls.push('reload-config'); return {}; },
    uiAlert() {},
    window: { addEventListener() {} },
  };
  vm.createContext(context);
  vm.runInContext(`let managerAppConfigDirty=true;let managerAppConfigResetCookieKey=true;let managerAppConfigResetBdaReqSpellKey=true;${switchWrapper}\nglobalThis.switchForTest=switchView;globalThis.isDirty=()=>managerAppConfigDirty;`, context);
  await context.switchForTest('chat');
  assert.deepEqual(calls, ['reload-config', 'switch:chat'], 'discard reloads persisted values before leaving and does not save');
  assert.equal(context.isDirty(), false);
}

Promise.all([verifyConfigLoaderReturnsSavedValues(), verifyDiscardReloadsSavedConfig()])
  .then(() => console.log('PASS auto-saved controls are excluded and discard reloads persisted config'))
  .catch(error => { console.error(error); process.exitCode = 1; });
