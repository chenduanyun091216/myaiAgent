const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const template = fs.readFileSync('templates/manager/wichat.html', 'utf8');

assert.match(script, /if\(submit\)\{submit\.disabled=false;submit\.textContent='';/, 'every newly opened WiChat dialog clears a previous disabled submit state');
assert.match(script, /submit\.disabled=!canSend\|\|!selected\.length/, 'the favorites dialog still owns its own disabled state');
assert.match(script, /const updateSelection=\(\)=>\{if\(!dialog\.classList\.contains\('wichat-favorites-dialog'\)\)return;/, 'a late favorites update cannot disable a newer dialog submit');
assert.match(template, /<form id="wichat-dialog"/, 'the shared WiChat dialog form exists');
console.log('PASS WiChat dialog submit is re-enabled when a new dialog opens');

const vm = require('node:vm');
const input = new EventTarget();
const rows = [
  { dataset: { contactLabel: '佳丽 jiali' }, hidden: false, checked: true },
  { dataset: { contactLabel: '叶鑫 yx' }, hidden: false, checked: false },
];
const empty = { hidden: true };
const form = {
  querySelector: selector => ({
    '[data-contact-search]': input,
    '[data-contact-no-results]': empty,
  })[selector],
  querySelectorAll: () => rows,
};
vm.runInNewContext(
  script.slice(script.indexOf('  function wireContactSearch('), script.indexOf('  function wireTargetSearch('))
    + 'wireContactSearch(form);',
  { form },
);
for (const [query, visibility] of [
  ['佳丽', [true, false]], [' YX ', [false, true]], ['无匹配', [false, false]], ['', [true, true]],
]) {
  input.value = query;
  input.dispatchEvent(new Event('input'));
  assert.deepEqual(rows.map(row => !row.hidden), visibility);
  assert.equal(empty.hidden, visibility.some(Boolean));
  assert.equal(rows[0].checked, true, 'filtering keeps the selected member');
}
console.log('PASS WiChat contact search filters by name and username, preserves selections and handles empty results');
