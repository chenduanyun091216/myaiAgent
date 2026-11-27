const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/sql2api/completions.js', 'utf8');
const start = source.indexOf('  const isImeEnter =');
const end = source.indexOf('\n', start);
const isImeEnter = vm.runInNewContext(`(${source.slice(start, end).trim().replace(/^const isImeEnter = /, '').replace(/;$/, '')})`);
assert.equal(isImeEnter({key: 'Enter', isComposing: true}), true);
assert.equal(isImeEnter({key: 'Enter', keyCode: 229}), true);
assert.equal(isImeEnter({key: 'Enter', isComposing: false, keyCode: 13}), false);
assert.match(source, /keydown', event => \{\s*if \(isImeEnter\(event\)\) return;\s*if \(menu\.hidden\) return;/);

console.log('PASS SQL2API autocomplete does not intercept IME confirmation');
