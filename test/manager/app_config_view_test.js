const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const migrated = fs.existsSync('static/manager/app-config/view.js');
const appConfig = fs.readFileSync('static/manager/app-config.js', 'utf8');
const appConfigCategories = fs.readFileSync('static/manager/app-config/categories.js', 'utf8');
const workspaceStyles = fs.readFileSync('static/manager/shared/manager-workspace-heading.css', 'utf8');
assert.match(workspaceStyles, /#shell #view-app-config > \.view-scroll > \.app-config-grid \{\s*padding-top:\s*0;\s*\}/, 'app config cards should not have an extra top offset from the runtime logs panel');
const source = core.includes('const appNav=')
  ? core.split('\n').filter(line => line.startsWith('const appNav=')
    || line.startsWith('const appView=')
    || line.startsWith("document.querySelector('#shell .content')")
    || line.startsWith('prepareViewScroll()')
    || line.startsWith('const importBatchCard=')
    || line.startsWith("appView.querySelector('.app-config-grid')")
    || line.startsWith('const loadImportBatchSize=')
    || line.startsWith('if(managerCurrentUser?.is_admin)')).join('\n')
  : fs.readFileSync('static/manager/app-config/view.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const configMarkupSource = core.match(/function ensureManagerChatOutputConfig\(\)\{[^\n]+\}/)?.[0]
  || appConfig.match(/function ensureManagerChatOutputConfig\(\)\{[^\n]+\}/)?.[0];
if (fs.existsSync('static/manager/app-config/view.js')) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('app-config/view.js'), 'the app configuration view loads after shared navigation helpers');
  assert.ok(scripts.indexOf('app-config/view.js') < scripts.indexOf('manager/app-config.js'), 'the app configuration view exists before its behavior module initializes');
  assert.match(scripts, /navigation-controller\.js\?v=[^"]*-app-config-category-tabs-01/, 'navigation permissions are refreshed with the category tabs');
  assert.match(scripts, /app-config\/view\.js\?v=[^"]*-app-config-category-tabs-01/, 'the updated tab controller bypasses stale cached markup');
  assert.match(scripts, /manager\/app-config\.js\?v=[^"]*-app-config-category-tabs-01/, 'the active-tab guard is refreshed with the category tabs');
}

async function main() {
  const ids = new Map();
  const added = [];
  const configInsertions = [];
  const managementItems = { append: item => added.push(['append', item]), insertBefore: (item, before) => added.push(['insertBefore', item, before]) };
  const managementGroup = { querySelector: selector => selector === '.nav-label' ? { textContent: '管理' } : managementItems };
  const content = { append: item => added.push(['content', item]) };
  const grid = { append: item => added.push(['grid', item]), toggleAttribute() {} };
  const lastConfigCard = { before: item => configInsertions.push(item) };
  const header = { after() {} };
  const document = {
    createElement: tag => ({ tagName: tag, dataset: {}, className: '', innerHTML: '', classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, append() {}, querySelector: selector => selector === '.app-config-grid' ? grid : selector === '.view-title' ? header : selector.startsWith('#') ? { setAttribute() {} } : null }),
    querySelector: selector => selector === '#shell .content' ? content : selector === '[data-view="users"]' ? { id: 'users' }
      : selector === '#view-app-config .app-config-card:last-child' ? lastConfigCard : null,
    querySelectorAll: selector => selector === '.nav-group' ? [managementGroup] : [],
  };
  const context = {
    document,
    window: { addEventListener() {} },
    managerCurrentUser: { is_admin: false },
    switchView: (...args) => { context.switchCalls.push(args); },
    switchCalls: [],
    prepareViewScroll() { context.scrollPreparations += 1; },
    scrollPreparations: 0,
    $: id => {
      if (id === 'appManagerChatRewrite') return null;
      if (!ids.has(id)) ids.set(id, { value: '' });
      return ids.get(id);
    },
    api: async (path, options) => {
      assert.equal(path, '/jxai/apijson/manager/app-config');
      assert.equal(options, undefined);
      return { config: { import_batch_size: 6, import_max_file_bytes: 73400320, import_task_timeout: 420 } };
    },
    uiAlert: message => { throw new Error(message); },
  };
  vm.runInNewContext(source, context);

  assert.equal(added.filter(entry => entry[0] === 'content').length, 1, 'the generated application config view is attached once');
  assert.equal(added.filter(entry => entry[0] === 'grid').length, 1, 'the import settings card joins the app config grid');
  assert.equal(context.scrollPreparations, migrated ? 2 : 3, 'all original scroll-layout passes are retained');
  const nav = added.find(entry => entry[0] === 'insertBefore');
  assert.equal(nav[2].id, 'users', 'the application config entry remains before the users entry');
  assert.match(nav[1].innerHTML, /系统管理/, 'the merged system management page has one sidebar entry');
  const navClickEvent = {clientX: 321, clientY: 654};
  nav[1].onclick(navClickEvent);
  assert.deepEqual(context.switchCalls.at(-1), ['app-config', true, navClickEvent], 'system management passes the click event to the permission bubble');
  assert.match(source, /page-workspace-eyebrow">SYSTEM MANAGEMENT/);
  assert.match(source, /<h2>系统管理<\/h2>/);
  assert.match(source, /管理应用配置，查看系统运行日志/);
  assert.doesNotMatch(source, /page-workspace-titleline h2'\)\.textContent=logs/);
  assert.match(source, /systemManagementHeader\?\.after\(systemManagementTabBar\)/);
  assert.match(source, /saveAppConfigButton\.id='saveAppConfig'/);
  assert.match(source, /systemManagementActions\.append\(saveAppConfigButton\)/);
  assert.match(source, /systemManagementActions\.append\(runtimeLogsActions\)/);
  assert.match(source, /id="runtimeLogsTab" aria-controls="view-runtime-logs" aria-selected="false"><svg aria-hidden="true"/);
  assert.doesNotMatch(source, /system-management-logs-tab/, 'runtime logs shares the normal category-tab markup');
  assert.match(appConfigCategories, /tab\.id = 'appConfigTab'/);
  assert.match(appConfigCategories, /tab\.dataset\.managerAppConfigTab = 'true'/);
  assert.match(appConfigCategories, /tab\.onclick = event =>/);
  assert.match(source, /data-manager-app-config-tab/);
  assert.match(source, /system-management-tab-indicator/);
  await vm.runInNewContext('loadImportBatchSize()', context);
  assert.equal(ids.get('appImportBatchSize').value, 6);
  assert.equal(ids.get('appImportMaxFileMb').value, 70);
  assert.equal(ids.get('appImportTimeoutMinutes').value, 7);
  vm.runInNewContext(configMarkupSource, context);
  await vm.runInNewContext('ensureManagerChatOutputConfig()', context);
  assert.equal(configInsertions.length, 1);
  assert.match(configInsertions[0].innerHTML, /id="appManagerChatRewrite"/);
  assert.match(configInsertions[0].innerHTML, /id="appManagerChatAnswerValidation"/);
  console.log('PASS application configuration view, navigation placement, and import settings load');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
