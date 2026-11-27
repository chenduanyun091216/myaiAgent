const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/common-tools/common-tools.js', 'utf8');
const styles = fs.readFileSync('static/manager/common-tools/common-tools.css', 'utf8');
assert.match(source, /if \(editor\.language === 'sql' && !immediate\)/);
assert.match(styles, /\.common-tools-editor-body\.is-live-editing \.common-tools-editor-highlight \{ visibility: hidden; \}/);
assert.match(styles, /\.common-tools-editor-body\.is-live-editing textarea \{ color: var\(--text\) !important; background: transparent !important;/);

const start = source.indexOf('  function renderEditor(editor, immediate = false) {');
const end = source.indexOf('  function replaceSelection', start);
assert.ok(start >= 0 && end > start, 'Common Tools editor repaint must stay independently testable');
let timerId = 0;
const timers = new Map();
const classes = new Set();
let highlights = 0;
const context = {
  highlightCode() { highlights++; return '<span>SQL</span>'; },
  window: {
    setTimeout(callback, delay) { const id = ++timerId; timers.set(id, {callback, delay}); return id; },
    clearTimeout(id) { timers.delete(id); },
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
const editor = {
  language: 'sql',
  textarea: {value: 'SELECT 1', scrollTop: 0, scrollLeft: 0},
  code: {innerHTML: '', parentElement: {scrollTop: 0, scrollLeft: 0}},
  gutter: {innerHTML: '', scrollTop: 0},
  body: {classList: {add: name => classes.add(name), remove: name => classes.delete(name)}},
};
context.renderEditor(editor);
assert.equal(highlights, 0, 'SQL highlighter must not run inside the input event');
assert.ok(classes.has('is-live-editing'));
assert.equal(timers.size, 1);
const scheduled = [...timers.values()][0];
assert.ok(scheduled.delay >= 200);
scheduled.callback();
assert.equal(highlights, 1);
assert.ok(!classes.has('is-live-editing'), 'syntax highlighting must return after the repaint, even while focused');
console.log('PASS Common Tools database SQL editor defers highlighting briefly and restores it after typing');
