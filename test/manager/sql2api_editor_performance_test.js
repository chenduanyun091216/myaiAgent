const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/sql2api/sql2api.js', 'utf8');
const completionSource = fs.readFileSync('static/manager/sql2api/completions.js', 'utf8');
const styles = fs.readFileSync('static/manager/sql2api/sql2api.css', 'utf8');
assert.match(source, /if \(key === 'sql'\) scheduleSqlRender\(\);/);
assert.match(completionSource, /editor\.addEventListener\('input', scheduleUpdate\)/);
assert.match(styles, /\.s2a-code\.is-live-editing #s2a-highlight\{visibility:hidden\}/);
assert.match(styles, /\.s2a-code\.is-live-editing #s2a-sql\{[^}]*-webkit-text-fill-color:var\(--text\)/);
assert.doesNotMatch(source + styles, /is-focused/);
assert.match(styles, /#s2a-highlight \[class\^="syntax-token-"\]\{font-weight:inherit;font-style:inherit\}/);
assert.match(styles, /\.s2a-code #s2a-highlight,#shell \.s2a-code #s2a-sql\{[^}]*font:12px\/24px "Consolas", "Cascadia Mono", "SFMono-Regular", Menlo, ui-monospace, monospace;/);

const start = source.indexOf('  let sqlRenderTimer = null;');
const end = source.indexOf('  const folderOf', start);
assert.ok(start >= 0 && end > start, 'SQL2API SQL repaint scheduler must stay independently testable');
let timerId = 0;
const timers = new Map();
const classes = new Set();
const counts = {lines: 0, parameters: 0, outputs: 0};
const code = {classList: {add: name => classes.add(name), remove: name => classes.delete(name)}};
const context = {
  current: {sql: 'SELECT 1'},
  el: id => id === 'sql' ? {parentElement: code} : {},
  lines() { counts.lines++; },
  parameters() { counts.parameters++; },
  outputs() { counts.outputs++; },
  setTimeout(callback, delay) { const id = ++timerId; timers.set(id, {callback, delay}); return id; },
  clearTimeout(id) { timers.delete(id); },
  window: {
    managerSyntaxHighlight: () => { counts.lines++; return '<span>SQL</span>'; },
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
context.current.sql += ' SELECT 2';
context.scheduleSqlRender();
context.scheduleSqlRender();
assert.deepEqual(counts, {lines: 0, parameters: 0, outputs: 0}, 'typing must not rescan SQL or rebuild parameter controls synchronously');
assert.ok(classes.has('is-live-editing'), 'native SQL text must be visible during the deferred render');
assert.equal(timers.size, 1, 'repeated input should coalesce into one SQL repaint');
const scheduled = [...timers.values()][0];
assert.ok(scheduled.delay >= 200);
scheduled.callback();
assert.deepEqual(counts, {lines: 1, parameters: 1, outputs: 1});
assert.ok(!classes.has('is-live-editing'));

const completionStart = completionSource.indexOf('  function scheduleUpdate() {');
const completionEnd = completionSource.indexOf("  editor.addEventListener('input'", completionStart);
assert.ok(completionStart >= 0 && completionEnd > completionStart, 'SQL2API completion scan must stay independently debounced');
let completionTimerId = 0;
const completionTimers = new Map();
let completionUpdates = 0;
const completionContext = {
  updateTimer: null,
  update() { completionUpdates++; },
  setTimeout(callback, delay) { const id = ++completionTimerId; completionTimers.set(id, {callback, delay}); return id; },
  clearTimeout(id) { completionTimers.delete(id); },
};
vm.createContext(completionContext);
vm.runInContext(completionSource.slice(completionStart, completionEnd), completionContext);
completionContext.scheduleUpdate();
assert.equal(completionUpdates, 0, 'completion parsing must not run synchronously in the input event');
assert.equal(completionTimers.size, 1);
completionTimers.values().next().value.callback();
assert.equal(completionUpdates, 1);
console.log('PASS SQL2API defers full-SQL repaint and parameter extraction');
