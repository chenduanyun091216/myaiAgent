const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.match(manager, /database-workbench\.js\?v=[^"\']+/);
const start = source.indexOf('  function openAiSqlInline(');
const end = source.indexOf('  async function generateAiSql(', start);
assert.ok(start >= 0 && end > start, 'AI SQL panel positioning stays independently testable');

const value = Array.from({length: 12}, (_, index) => `SELECT ${index}`).join('\n');
const panel = {hidden: true, style: {}, offsetHeight: 96};
const question = {value: '', focus() {}};
const refresh = {hidden: false};
const editorBody = {clientHeight: 250};
const textarea = {
  value, selectionStart: value.length, scrollTop: 0,
  closest(selector) { assert.equal(selector, '.dbw-editor-body'); return editorBody; },
};
const context = {
  state: {activeId: 1, aiSqlStatusRequestId: 0},
  $: selector => ({
    '#dbwSql': textarea,
    '#dbwAiSqlInline': panel,
    '#dbwAiSqlRefresh': refresh,
    '#dbwAiSqlQuestion': question,
  })[selector],
  activeQuery: () => ({sql: ''}),
  getComputedStyle: () => ({lineHeight: '20px', paddingTop: '11px'}),
  resizeAiSqlQuestion() {},
  setAiSqlIndexStatus() {},
  loadAiSqlIndexStatus() {},
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
context.openAiSqlInline();

const top = Number.parseFloat(panel.style.top);
assert.ok(top < 231, 'a low editor line moves the panel above its trigger line');
assert.ok(top + panel.offsetHeight <= editorBody.clientHeight - 8, 'the panel remains fully inside the editor body');
assert.equal(panel.hidden, false);
assert.equal(refresh.hidden, true);
assert.equal(question.value, '');
console.log('PASS sqlAI panel moves above lower editor lines to avoid clipping');
