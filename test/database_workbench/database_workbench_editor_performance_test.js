const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/workbench-appearance.css', 'utf8');
assert.match(styles, /\.dbw-editor-body\.dbw-editor-live-text \.dbw-editor-highlight \{ visibility: hidden; \}/);
assert.match(styles, /\.dbw-editor-body\.dbw-editor-live-text textarea \{ color: var\(--text\) !important; background: var\(--panel\) !important;/);
const start = source.indexOf('  let editorPaintTimer = null;');
const end = source.indexOf('  function hideCompletions()', start);
assert.ok(start >= 0 && end > start, 'SQL editor paint scheduling must stay independently testable');

let timerId = 0;
const timers = new Map();
const classes = new Set();
const nodes = new Map();
const element = () => ({
  value: '',
  textContent: '',
  innerHTML: '',
  clientHeight: 280,
  scrollTop: 0,
  scrollLeft: 0,
  classList: {
    add(name) { classes.add(name); },
    remove(name) { classes.delete(name); },
  },
});
const node = selector => {
  if (!nodes.has(selector)) nodes.set(selector, element());
  return nodes.get(selector);
};
const textarea = node('#dbwSql');
textarea.value = 'SELECT 1;';
textarea.selectionStart = textarea.value.length;
const counts = {highlight: 0, changed: 0, completions: 0};
const query = {sql: 'SELECT 1;'};
const context = {
  $: node,
  activeQuery: () => query,
  state: {editorFontSize: 12},
  query,
  workspace: {changed() { counts.changed++; }},
  updateCompletions() { counts.completions++; },
  window: {
    managerSyntaxHighlight() { counts.highlight++; return '<span>SQL</span>'; },
    setTimeout(callback, delay) { const id = ++timerId; timers.set(id, {callback, delay}); return id; },
    clearTimeout(id) { timers.delete(id); },
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

textarea.value += ' SELECT 2;';
textarea.selectionStart = textarea.value.length;
context.paintEditor();
assert.equal(query.sql, textarea.value, 'query state must reflect the edit immediately');
assert.ok(classes.has('dbw-editor-live-text'), 'native text must remain visible while the SQL repaint is deferred');
assert.deepEqual(counts, {highlight: 0, changed: 0, completions: 0}, 'input must not highlight, serialize or request completions synchronously');
assert.equal(timers.size, 1, 'repeated input should coalesce into one repaint');
const scheduled = [...timers.values()][0];
assert.ok(scheduled.delay >= 200, 'full-document work should wait for a brief typing pause');
function paintAfterPause() {
  const [id, timer] = [...timers.entries()].at(-1);
  timers.delete(id);
  timer.callback();
}
paintAfterPause();
assert.deepEqual(counts, {highlight: 1, changed: 1, completions: 1});
assert.ok(!classes.has('dbw-editor-live-text'), 'syntax highlighting must return after the repaint, even while focused');

textarea.selectionStart = 1;
context.paintEditor();
paintAfterPause();
assert.equal(counts.highlight, 1, 'moving the caret on an unchanged draft must reuse the highlighted text');

textarea.value = 'SELECT field FROM sample\n'.repeat(1800);
textarea.selectionStart = textarea.value.length;
textarea.scrollTop = 19000;
context.paintEditor();
paintAfterPause();
assert.equal(counts.highlight, 1, 'a long draft must stay responsive without a full-document highlight');
assert.ok(classes.has('dbw-editor-live-text'));
assert.equal(node('#dbwEditorPosition').textContent, '第1801行');
assert.ok((node('#dbwGutter').innerHTML.match(/<span>/g) || []).length < 80, 'line numbers are bounded by the viewport');
assert.equal(query.sql, textarea.value, 'the native input preserves the full draft');

textarea.value = 'SELECT 3;';
textarea.selectionStart = textarea.value.length;
textarea.scrollTop = 0;
context.paintEditor();
paintAfterPause();
assert.equal(counts.highlight, 2);
assert.ok(!classes.has('dbw-editor-live-text'), 'normal-sized statements restore highlighting');
console.log('PASS SQL editor reuses highlighting and limits rendering for long SQL');
