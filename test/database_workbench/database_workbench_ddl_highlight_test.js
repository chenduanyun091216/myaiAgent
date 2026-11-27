const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const page = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
const appearance = fs.readFileSync('static/manager/database-workbench/workbench-appearance.css', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
assert.match(page, /<div id="dbwDdlEditorWrap"[\s\S]*?<pre[^>]*><code id="dbwDdlEditorHighlight"><\/code><\/pre>[\s\S]*?<textarea id="dbwDdlEditor"/);
assert.match(page, /id="dbwDdlGutter" class="dbw-ddl-gutter"/);
assert.match(page, /id="dbwDdlEditorGutter" class="dbw-ddl-gutter"/);
assert.match(styles, /\.dbw-ddl-editor-wrap/);
assert.match(styles, /\.dbw-ddl-editor-highlight/);
assert.match(styles, /\.dbw-ddl-editor-highlight \{ z-index: 1;/);
assert.match(styles, /#shell #view-database-workbench \.dbw-ddl-editor-highlight code \{[^}]*padding: 0;[^}]*background: transparent;[^}]*font-family: inherit !important;/);
assert.match(styles, /\.dbw-ddl-editor-highlight \[class\^="syntax-token-"\] \{[^}]*font-weight: inherit;[^}]*font-style: inherit;/);
assert.match(appearance, /\.dbw-ddl-viewer pre \{[^}]*min-width: 0;[^}]*width: max-content;[^}]*flex: 1 0 max-content;[^}]*background: var\(--dbw-ddl-code-bg, var\(--panel\)\);/);
assert.match(appearance, /#shell\[data-theme="midnight"\] #view-database-workbench \.dbw-ddl-viewer \{[^}]*color: var\(--dbw-dark-text\); background: var\(--dbw-dark-canvas\);/);
assert.match(appearance, /#shell\[data-theme="midnight"\] #view-database-workbench \.dbw-ddl-viewer \.syntax-token-keyword \{ color: #a9b6ff; \}/);
assert.match(appearance, /#shell #view-database-workbench \.dbw-ddl-content\[hidden\] \{ display: none !important; \}/);
assert.match(appearance, /#shell #view-database-workbench \.dbw-ddl-editor::selection \{ background: rgba\(250, 204, 21, \.42\); \}/);
assert.match(appearance, /#shell #view-database-workbench \.dbw-ddl-editor \{ color: transparent !important; background: transparent !important; -webkit-text-fill-color: transparent !important; \}/);
assert.match(appearance, /#shell\[data-theme="midnight"\] #view-database-workbench \.dbw-ddl-editor-highlight \.syntax-token-keyword \{ color: #a9b6ff; \}/);
assert.match(styles, /\.dbw-ddl-editor-highlight,#shell #view-database-workbench \.dbw-ddl-editor \{[^}]*font-variant-ligatures: none;[^}]*font-variant-numeric: tabular-nums;[^}]*font-feature-settings: "liga" 0;/);
assert.match(source, /\$\('#dbwDdlEditor'\)\.addEventListener\('input', paintDdlEditor\)/);
assert.match(source, /\$\('#dbwDdlEditor'\)\.addEventListener\('scroll', syncDdlEditorScroll\)/);
assert.match(manager, /database-workbench\.css\?v=\d{8}-[\w-]+/);
assert.match(manager, /workbench-appearance\.css\?v=[\w-]+/);
assert.match(manager, /database-workbench\.js\?v=[\w-]+/);

const start = source.indexOf('  function syncDdlEditorScroll()');
const end = source.indexOf('  function showObject(', start);
assert.ok(start >= 0 && end > start, 'DDL editor highlighting function must be defined before object rendering');
const nodes = new Map([
  ['#dbwDdlEditor', {value: 'CREATE VIEW v AS SELECT 1', scrollTop: 40, scrollLeft: 12}],
  ['#dbwDdlEditorGutter', {scrollTop: 0}],
  ['.dbw-ddl-editor-highlight', {scrollTop: 0, scrollLeft: 0}],
  ['#dbwDdlEditorHighlight', {innerHTML: '', scrollTop: 0, scrollLeft: 0}],
]);
const context = {
  $: selector => nodes.get(selector),
  window: {managerSyntaxHighlight: (value, language) => `<span data-language="${language}">${value}</span>`},
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
context.paintDdlEditor();
assert.equal(nodes.get('#dbwDdlEditorHighlight').innerHTML, '<span data-language="sql">CREATE VIEW v AS SELECT 1</span>\n');
context.syncDdlEditorScroll();
assert.equal(nodes.get('.dbw-ddl-editor-highlight').scrollTop, 40);
assert.equal(nodes.get('.dbw-ddl-editor-highlight').scrollLeft, 12);
assert.equal(nodes.get('#dbwDdlEditorGutter').scrollTop, 40);
assert.equal(nodes.get('#dbwDdlEditorHighlight').scrollTop, 0, 'the code child is not the scroll container');
console.log('PASS editable object DDL keeps SQL highlighting and synchronized scrolling');
