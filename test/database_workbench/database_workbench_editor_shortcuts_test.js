const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const page = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.match(source, /\$\('#dbwDdlEditor'\)\.addEventListener\('keydown'/);
assert.match(source, /if \(event\.key === '\/' && \(event\.metaKey \|\| event\.altKey\)\) \{\s*handleEditorKeydown\(event, textarea/);
assert.match(source, /if \(!event\.shiftKey && !\$\('#dbwSqlCompletions'\)\.hidden && acceptCompletion\(\)\)/);
assert.match(source, /\$\('#dbwSql'\)\.addEventListener\('keydown', event => \{\s*if \(event\.key === 'Enter' && \(event\.isComposing \|\| event\.keyCode === 229\)\) return;/);
assert.match(source, /handleEditorKeydown\(event, textarea, \(\) => \{ hideCompletions\(\); paintEditor\(\); \}\)/);
assert.match(source, /isAiSqlSlashTrigger\(event, textarea\)/);
assert.match(page, /id="dbwAiSqlInline"/);
assert.match(source, /event\.key === 'Enter' && !event\.shiftKey && !event\.isComposing/);
assert.match(source, /replaceAiSqlLine\(target\.sql, state\.aiSqlRange, sql\)/);
assert.match(source, /addEventListener\('click', refreshAiSqlIndex\)/);
assert.match(source, /handleAiSqlOutsideClick\(event\)/);
assert.match(source, /dbwOpenAiSql'\)\.addEventListener\('mousedown', \(\) => \{\s*state\.aiSqlButtonOffset = \$\('#dbwSql'\)\.selectionStart;/);
assert.doesNotMatch(source, /dbwAiSqlDialog/);
assert.match(manager, /database-workbench\.js\?v=[^"']+/);

const start = source.indexOf('  function toggleLineComments(');
const end = source.indexOf('  function paintEditor()', start);
assert.ok(start >= 0 && end > start, 'editor keyboard helpers must be defined before paintEditor');
const context = {
  window: {getComputedStyle: () => ({lineHeight: '20px', paddingTop: '10px', paddingBottom: '10px'})},
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
const slashStart = source.indexOf('  function isAiSqlSlashTrigger(');
const slashEnd = source.indexOf('  function setEditor(', slashStart);
assert.ok(slashStart >= 0 && slashEnd > slashStart, 'AI slash trigger must be isolated for key-event checks');
vm.runInContext(source.slice(slashStart, slashEnd), context);
assert.equal(context.replaceAiSqlLine('SELECT 1;\n\nFROM staff', {start: 10, end: 10, source: 'SELECT 1;\n\nFROM staff'}, 'SELECT COUNT(*) FROM staff;'), 'SELECT 1;\nSELECT COUNT(*) FROM staff;\nFROM staff');
assert.equal(context.replaceAiSqlLine('SELECT 1;\nchanged', {start: 10, end: 10, source: 'SELECT 1;\n'}, 'SELECT 2'), null, 'stale AI insertion range is rejected');
let outsideCloseCount = 0;
const inlinePanel = {hidden: false, contains: target => target === 'inside'};
context.$ = () => inlinePanel;
context.closeAiSqlInline = () => { outsideCloseCount += 1; };
const outsideStart = source.indexOf('  function handleAiSqlOutsideClick(');
const outsideEnd = source.indexOf('  async function loadAiSqlIndexStatus(', outsideStart);
vm.runInContext(source.slice(outsideStart, outsideEnd), context);
context.handleAiSqlOutsideClick({target: 'inside'});
assert.equal(outsideCloseCount, 0, 'click inside AI input keeps it open');
context.handleAiSqlOutsideClick({target: {closest: selector => selector === '#dbwOpenAiSql'}});
assert.equal(outsideCloseCount, 0, 'clicking the AI trigger button does not immediately close the input');
context.handleAiSqlOutsideClick({target: 'outside'});
assert.equal(outsideCloseCount, 1, 'click outside AI input closes it');
inlinePanel.hidden = true;
context.handleAiSqlOutsideClick({target: 'outside'});
assert.equal(outsideCloseCount, 1, 'click outside does nothing after AI input is already closed');

function textarea(value, selectionStart, selectionEnd = selectionStart) {
  const result = {
    value,
    selectionStart,
    selectionEnd,
    scrollTop: 0,
    clientHeight: 100,
    get scrollHeight() { return this.value.split('\n').length * 20 + 20; },
    setSelectionRange(start, end) {
      this.selectionStart = start;
      this.selectionEnd = end;
    },
    setRangeText(replacement, start, end, selectionMode) {
      this.value = `${this.value.slice(0, start)}${replacement}${this.value.slice(end)}`;
      if (selectionMode === 'end') this.selectionStart = this.selectionEnd = start + replacement.length;
    },
  };
  return result;
}

function keydown(key, modifiers = {}) {
  let prevented = false;
  return {
    event: {key, ...modifiers, preventDefault() { prevented = true; }},
    wasPrevented: () => prevented,
  };
}

function slashEvent(value, position, modifiers = {}) {
  const target = textarea(value, position);
  const event = {key: '/', ...modifiers};
  return {target, event, matches: context.isAiSqlSlashTrigger(event, target)};
}

assert.equal(slashEvent('', 0).matches, true, 'slash opens AI SQL on an empty first line');
assert.equal(slashEvent('', 0, {shiftKey: true}).matches, true, 'typed slash still opens AI SQL on layouts that require Shift');
assert.equal(slashEvent('SELECT 1;\n\nFROM orders', 10).matches, true, 'slash opens AI SQL at an empty line start');
assert.equal(slashEvent('SELECT amount / quantity FROM orders', 14).matches, false, 'division slash stays in SQL');
assert.equal(slashEvent('SELECT 1;', 0).matches, false, 'existing SQL line does not trigger');
assert.equal(slashEvent('', 0, {ctrlKey: true}).matches, false, 'modified slash does not trigger');
assert.equal(slashEvent('', 0, {isComposing: true}).matches, false, 'IME composition does not trigger');
assert.equal(context.isAiSqlSlashTrigger({inputType: 'insertFromPaste'}, textarea('', 0)), false, 'paste is not a key trigger');

let changes = 0;
const indented = textarea('  SELECT 1;', 11);
let key = keydown('Enter');
assert.equal(context.handleEditorKeydown(key.event, indented, () => changes++), true);
assert.equal(key.wasPrevented(), true);
assert.equal(indented.value, '  SELECT 1;\n  ');
assert.equal(indented.selectionStart, indented.value.length);
assert.equal(changes, 1);

const longSql = textarea(Array.from({length: 20}, (_, index) => `SELECT ${index}`).join('\n'), 0);
longSql.selectionStart = longSql.selectionEnd = longSql.value.length;
context.handleEditorKeydown(keydown('Enter').event, longSql, () => {});
assert.ok(longSql.scrollTop > 0, 'Enter at the bottom scrolls the caret into view');
const caretLine = longSql.value.slice(0, longSql.selectionStart).split('\n').length - 1;
assert.ok(10 + caretLine * 20 + 20 <= longSql.scrollTop + longSql.clientHeight - 10, 'caret line remains visible');

const continuedLine = textarea('SELECT 1;\n\t  FROM t', 19);
context.handleEditorKeydown(keydown('Enter').event, continuedLine, () => {});
assert.equal(continuedLine.value, 'SELECT 1;\n\t  FROM t\n\t  ');

const tabAtCursor = textarea('SELECT', 3);
key = keydown('Tab');
assert.equal(context.handleEditorKeydown(key.event, tabAtCursor, () => changes++), true);
assert.equal(key.wasPrevented(), true);
assert.equal(tabAtCursor.value, 'SEL    ECT');
assert.equal(tabAtCursor.selectionStart, 7);

const shiftTabAtCursor = textarea('    SELECT', 6);
context.handleEditorKeydown(keydown('Tab', {shiftKey: true}).event, shiftTabAtCursor, () => {});
assert.equal(shiftTabAtCursor.value, 'SELECT');
assert.equal(shiftTabAtCursor.selectionStart, 2);

const shiftTabWithTabIndent = textarea('\t  SELECT', 6);
context.handleEditorKeydown(keydown('Tab', {shiftKey: true}).event, shiftTabWithTabIndent, () => {});
assert.equal(shiftTabWithTabIndent.value, '  SELECT');
assert.equal(shiftTabWithTabIndent.selectionStart, 5);

const selectedLinesSql = 'SELECT 1;\n  FROM staff;\nWHERE id = 1;';
const selectedLines = textarea(selectedLinesSql, 0, selectedLinesSql.length);
context.handleEditorKeydown(keydown('Tab').event, selectedLines, () => {});
assert.equal(selectedLines.value, '    SELECT 1;\n      FROM staff;\n    WHERE id = 1;');
context.handleEditorKeydown(keydown('Tab', {shiftKey: true}).event, selectedLines, () => {});
assert.equal(selectedLines.value, selectedLinesSql);
assert.equal(selectedLines.selectionStart, 0);
assert.equal(selectedLines.selectionEnd, selectedLinesSql.length);

const selectionEndingAtNextLine = textarea('SELECT\nFROM\nWHERE', 0, 7);
context.handleEditorKeydown(keydown('Tab').event, selectionEndingAtNextLine, () => {});
assert.equal(selectionEndingAtNextLine.value, '    SELECT\nFROM\nWHERE');

const singleLine = textarea('  SELECT 1;', 11);
key = keydown('/', {metaKey: true});
assert.equal(context.handleEditorKeydown(key.event, singleLine, () => changes++), true);
assert.equal(key.wasPrevented(), true);
assert.equal(singleLine.value, '  -- SELECT 1;');
assert.equal(singleLine.selectionStart, 14);
context.handleEditorKeydown(keydown('/', {altKey: true}).event, singleLine, () => changes++);
assert.equal(singleLine.value, '  SELECT 1;');
assert.equal(singleLine.selectionStart, 11);

const multiLineSql = '  SELECT 1;\n    FROM staff;\n    WHERE id = 1;';
const multiLine = textarea(multiLineSql, 0, multiLineSql.length);
context.handleEditorKeydown(keydown('/', {metaKey: true}).event, multiLine, () => {});
assert.equal(multiLine.value, '  -- SELECT 1;\n    -- FROM staff;\n    -- WHERE id = 1;');
context.handleEditorKeydown(keydown('/', {metaKey: true}).event, multiLine, () => {});
assert.equal(multiLine.value, multiLineSql);
assert.equal(multiLine.selectionStart, 0);
assert.equal(multiLine.selectionEnd, multiLineSql.length);

const composing = textarea('SELECT 1;', 9);
key = keydown('Enter', {isComposing: true});
assert.equal(context.handleEditorKeydown(key.event, composing, () => {}), false);
assert.equal(key.wasPrevented(), false);
assert.equal(composing.value, 'SELECT 1;');
key = keydown('Enter', {keyCode: 229});
assert.equal(context.handleEditorKeydown(key.event, composing, () => {}), false);

console.log('PASS database workbench editor indentation and line-comment shortcuts');
