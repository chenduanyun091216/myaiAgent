const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
assert.match(source, /button\.addEventListener\('dblclick', \(\) => openObject\(item\)\)/, 'double click in the object list must keep opening properties');
assert.match(source, /#dbwSql'\)\.addEventListener\('click', event => \{\s*if \(handleSqlEditorClick\(event\)\) return;/, 'modifier click in the SQL editor must inspect the clicked SQL identifier');

const objectStart = source.indexOf('  function sqlIdentifier(');
const start = source.indexOf('  function findSqlIdentifierAt(');
const end = source.indexOf('  function setEditor(', start);
assert.notEqual(objectStart, -1, 'object list click handler must exist');
assert.notEqual(start, -1, 'SQL identifier click resolver must exist');
const sql = 'SELECT * FROM `import_test_test_002`;';
const initialSql = 'SELECT 1;\n\nSELECT 2;';
const editor = {
  value: initialSql,
  selectionStart: initialSql.indexOf('\n') + 1,
  selectionEnd: initialSql.indexOf('\n') + 1,
  setRangeText(value, start, end, selectionMode) {
    this.value = `${this.value.slice(0, start)}${value}${this.value.slice(end)}`;
    this.selectionStart = this.selectionEnd = start + value.length;
  },
  focus() {},
};
const objectEditor = {hidden: true};
const table = {name: 'import_test_test_002', type: 'BASE TABLE'};
const view = {name: 'sample_view', type: 'VIEW'};
const procedure = {name: 'sample_proc', type: 'PROCEDURE'};
const opened = [];
const context = {
  state: {database: 'mysql', selectedObject: '', objects: {tables: [table], views: [view], routines: [procedure]}},
  $: selector => selector === '#dbwSql' ? editor : selector === '#dbwObjectEditor' ? objectEditor : null,
  root: {querySelectorAll: () => []},
  openObject: item => opened.push(item),
  paintEditor() {},
};
vm.createContext(context);
vm.runInContext(source.slice(objectStart, start), context);
vm.runInContext(source.slice(start, end), context);

for (const item of [table, view, procedure]) {
  const group = item === table ? 'tables' : item === view ? 'views' : 'routines';
  context.handleObjectClick(item, group, {classList: {add() {}}});
}
assert.equal(editor.value, 'SELECT 1;\nSELECT * FROM `import_test_test_002`;\nSELECT * FROM `sample_view`;\nCALL `sample_proc`();\nSELECT 2;', 'object SQL must be inserted at the cursor without deleting existing SQL');
context.state.database = 'oracle';
context.handleObjectClick(table, 'tables', {classList: {add() {}}});
assert.match(editor.value, /SELECT \* FROM "import_test_test_002";/, 'Oracle table browsing delegates 50-row pagination to the server');
assert.equal(opened.length, 0, 'ordinary object-list clicks must not open object properties in query mode');

editor.value = sql;
editor.selectionStart = sql.indexOf('import_test_test_002') + 8;
editor.selectionEnd = editor.selectionStart;
assert.equal(context.findSqlIdentifierAt(sql, editor.selectionStart), 'import_test_test_002');
assert.equal(context.handleSqlEditorClick({metaKey: true, preventDefault() {}}), true, 'Command-click on a table identifier must open it');
assert.deepEqual(opened, [table]);

editor.selectionStart = 5;
assert.equal(context.handleSqlEditorClick({metaKey: true}), false, 'Command-click on a keyword must not open an object');
assert.deepEqual(opened, [table]);

editor.value = 'SELECT * FROM "sample_view"';
editor.selectionStart = editor.value.indexOf('sample_view') + 5;
assert.equal(context.handleSqlEditorClick({altKey: true, preventDefault() {}}), true, 'Alt-click on a view identifier must open it');
assert.deepEqual(opened, [table, view]);

editor.value = 'CALL `sample_proc`();';
editor.selectionStart = editor.value.indexOf('sample_proc') + 4;
assert.equal(context.handleSqlEditorClick({altKey: true, preventDefault() {}}), true, 'Alt-click on a procedure identifier must open it');
assert.deepEqual(opened, [table, view, procedure]);

editor.selectionStart = 1;
assert.equal(context.handleSqlEditorClick({}), false, 'ordinary click must keep the SQL editor behavior');
assert.equal(context.handleSqlEditorClick({metaKey: true}), false, 'modifier click outside an object name must not open an object');
objectEditor.hidden = false;
context.handleObjectClick(view, 'views', {classList: {add() {}}});
assert.deepEqual(opened, [table, view, procedure, view], 'single click in property mode must keep switching object properties');
console.log('PASS object clicks insert SQL at the editor cursor; Command/Alt-click opens object properties or DDL');
