const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const managerScripts = fs.readFileSync('static/manager/navigation-controller.js', 'utf8');
const fileManager = fs.readFileSync('static/manager/files/file-manager.js', 'utf8');
const vectorImportScripts = fs.readFileSync('static/manager/vector/import.js', 'utf8');
const scriptTags = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const chatFiles = fs.readFileSync('static/manager/chat/attachments.js', 'utf8');
const wichat = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');

const start = managerScripts.indexOf('function switchView(');
const end = managerScripts.length;
assert.ok(start >= 0 && end > start, 'the Manager view switch function is present');

const reloads = [];
const context = {
  URL, managerViewFromUrl: () => "dashboard", managerDatabaseWorkbenchOpen: false,
  managerResolveRoleView: view => ({view}),
  selectManagerNavItem() {},
  managerCurrentUser: { is_admin: false },
  managerViewNames: new Set(['files']),
  managerVisitedViews: new Set(),
  window: { location: {href:"https://example.test/jxai/manager"},
    managerFilesDirty: true,
    managerFilesLoadedAt: 0,
    addEventListener() {},
  },
  document: {
    addEventListener() {},
    querySelectorAll: () => [{ dataset: { view: 'files' }, classList: { toggle() {} } }],
    querySelector: () => null,
  },
  $: () => ({ textContent: '' }),
  loadFileManager: () => { reloads.push('loaded'); context.window.managerFilesDirty = false; context.window.managerFilesLoadedAt = Date.now(); },
};
vm.runInNewContext(
  `${managerScripts.slice(start, end)}\nswitchView('files', false);\nswitchView('files', false);window.managerFilesDirty=true;switchView('files', false);window.managerFilesDirty=false;window.managerFilesLoadedAt=Date.now()-16000;switchView('files', false);`,
  context,
);
assert.equal(reloads.length, 3, 'Files loads on first visit, skips a fresh revisit, and refreshes after file changes or stale data');

assert.match(fileManager, /notifyManagerFilesChanged\s*=\s*source\s*=>/);
assert.match(fileManager, /window\.addEventListener\('jxai:files-changed', \(\) => \{\s*state\.page = 1;\s*state\.request \+= 1;\s*state\.loading = false;\s*window\.managerFilesDirty = true;\s*if \(\$\('view-files'\)\?\.classList\.contains\('active'\)\) loadFileManager\(\);\s*\}\);/);
assert.match(fileManager, /window\.managerFilesDirty = true;/);
assert.match(fileManager, /window\.managerFilesLoadedAt = Date\.now\(\);/);
assert.match(vectorImportScripts, /notifyManagerFilesChanged\?\.\('vector_import'\)/);
assert.ok(scriptTags.indexOf('manager-core.js') < scriptTags.indexOf('vector/import.js'), 'vector import wiring loads after shared Manager globals');
assert.match(chatFiles, /notifyManagerFilesChanged\?\.\('chat_upload'\)/);
assert.match(wichat, /notifyManagerFilesChanged\?\.\('microchat'\)/);

console.log('PASS file manager auto-refresh wiring');
