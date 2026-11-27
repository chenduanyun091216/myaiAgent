const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const page = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
const appearance = fs.readFileSync('static/manager/database-workbench/workbench-appearance.css', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.doesNotMatch(page, /id="dbwCopyResultHeaders"/, 'copy headers button is removed from the toolbar');
assert.match(script, /th\.addEventListener\('contextmenu'/, 'result headers open a custom context menu');
for (const action of ['复制当前表头', '复制表头', '正序排列', '倒序排列']) {
  assert.ok(script.includes(`addAction('${action}'`), `${action} is available in the header menu`);
}
assert.match(script, /addAction\('复制当前表头', \(\) => copyResultHeaders\(result, column\)\)/, 'current-header action copies the column whose header was right-clicked');
assert.match(script, /addAction\('复制表头', \(\) => copyResultHeaders\(result\)\)/, 'copy headers action retains all result headers');
assert.match(script, /copyManagerText\(headers\.join\('\\t'\)\)/, 'copy serializes current or all headers as tab-separated text');
assert.match(script, /function sortResultBy\(result, column, direction\)/, 'menu sorting uses the result sort state');
assert.match(script, /function sortResultBy\(result, column, direction\)[\s\S]*lockResultColumnWidths\(resultGrid\)/, 'sorting freezes the mounted table widths');
assert.match(script, /function lockResultColumnWidths\(grid\)[\s\S]*if \(grid\.result\.columnWidths\) return;[\s\S]*querySelectorAll\('thead th'\)[\s\S]*cell\.offsetWidth/, 'column widths are measured once per result');
assert.match(script, /function applyResultColumnWidths\(table, widths\)[\s\S]*col\.style\.width = `\$\{width\}px`[\s\S]*table\.style\.tableLayout = 'fixed'/, 'virtual rows reuse fixed column widths');
assert.match(styles, /\.dbw-result-header-menu button \{ justify-content: flex-start;/, 'menu labels align to the left');
assert.match(appearance, /--dbw-glass-surface: color-mix\(in srgb, var\(--panel\) 85%, transparent\)/, 'workbench surfaces use the manager standard panel opacity');
assert.match(appearance, /\.dbw-editor-body.*\.dbw-result-content.*background: var\(--dbw-glass-surface\)/s, 'editor and result areas reveal the manager background');
assert.match(manager, /database-workbench\.css\?v=[^"\']+/);
assert.match(manager, /database-workbench\.js\?v=[^"\']+/);
assert.match(manager, /workbench-appearance\.css\?v=[^"\']+/);
const columnHelpers = script.slice(script.indexOf('  function applyResultColumnWidths('), script.indexOf('  function handleResultCell('));
const {applyResultColumnWidths, addResultColumnResize} = vm.runInNewContext(
  columnHelpers + '\n({applyResultColumnWidths, addResultColumnResize})',
  {document: {createElement: () => {
    const listeners = {};
    return {
      listeners, style: {}, children: [],
      append(child) { this.children.push(child); },
      addEventListener(type, callback) { listeners[type] = callback; },
      setAttribute() {},
      setPointerCapture(pointerId) { this.pointerId = pointerId; },
      hasPointerCapture(pointerId) { return this.pointerId === pointerId; },
    };
  }}},
);
const makeTable = () => ({
  style: {},
  prepend(group) { this.firstElementChild = group; },
  querySelectorAll() { return [44, 100, 150].map(offsetWidth => ({offsetWidth})); },
});
const table = makeTable();
const result = {};
const header = {append(handle) { this.handle = handle; }};
addResultColumnResize(header, table, result, 1);
const handle = header.handle;
handle.listeners.pointerdown({button: 0, isPrimary: true, pointerId: 1, clientX: 144, preventDefault() {}});
handle.listeners.pointermove({pointerId: 1, clientX: 224});
assert.deepEqual(Array.from(result.columnWidths), [44, 180, 150], 'only the dragged data column widens');
assert.equal(table.firstElementChild.children[1].style.width, '180px');
assert.equal(table.style.width, '374px');
handle.listeners.pointermove({pointerId: 1, clientX: 0});
assert.equal(result.columnWidths[1], 64, 'the header remains usable when dragged left');
const remounted = makeTable();
applyResultColumnWidths(remounted, result.columnWidths);
assert.equal(remounted.firstElementChild.children[1].style.width, '64px');
assert.equal(remounted.style.width, '258px');
assert.match(styles, /\.dbw-result-column-resize\s*\{[^}]*cursor:\s*col-resize/);
console.log('PASS database workbench result headers support copy, sort, and column resizing');
