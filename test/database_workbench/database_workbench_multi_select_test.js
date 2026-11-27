const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
const start = source.indexOf('  function selectResultRows(');
const end = source.indexOf('  function renderResult(', start);
assert.ok(start >= 0 && end > start, 'selection helper remains available for focused regression coverage');
assert.ok(styles.includes('.dbw-result-table th { position: sticky; z-index: 2; top: 0;'), 'result headers stay frozen above scrolling rows');
assert.ok(styles.includes('#shell #view-database-workbench .dbw-result-table { overflow: visible; }'), 'global table clipping does not disable sticky headers');
assert.ok(source.includes("$('#dbwRunSql').addEventListener('mousedown', event => event.preventDefault())"), 'running SQL keeps focus and selection in the editor');
assert.ok(source.includes('[...new Set([...result.pendingDeletes, ...deletableIndexes])]'), 'delete stages every selected safe row without duplicates');
assert.match(manager, /database-workbench\.css\?v=[^"\']+/);
assert.match(manager, /database-workbench\.js\?v=[^"\']+/);

const context = {};
vm.createContext(context);
vm.runInContext(`${source.slice(start, end)}; this.selectResultRows = selectResultRows;`, context);

const result = {rows: [{}, {}, {}, {}, {}], selectedRowIndex: 3, selectedRowIndexes: [3]};
context.selectResultRows(result, 0, {shiftKey: true}, [3, 1, 0, 4]);
assert.deepEqual(Array.from(result.selectedRowIndexes), [0, 1, 3], 'Shift selects the visible range, even when rows are sorted');

context.selectResultRows(result, 4, {ctrlKey: true}, [3, 1, 0, 4]);
assert.deepEqual(Array.from(result.selectedRowIndexes), [0, 1, 3, 4], 'Ctrl adds an individual row');

context.selectResultRows(result, 1, {metaKey: true}, [3, 1, 0, 4]);
assert.deepEqual(Array.from(result.selectedRowIndexes), [0, 3, 4], 'Cmd toggles an individual row on macOS');

context.selectResultRows(result, 2, {}, [3, 1, 0, 4, 2]);
assert.deepEqual(Array.from(result.selectedRowIndexes), [2], 'a plain click retains single-row selection');
console.log('PASS database workbench supports sorted-range, Ctrl/Cmd toggle, and single-row selection');
