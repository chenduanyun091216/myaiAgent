const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/sql2api/sql2api.js', 'utf8');
const start = source.indexOf('  function parameterNames(');
const end = source.indexOf('  function lines()', start);
const scan = vm.runInNewContext('(' + source.slice(start, end).trim() + ')');
const names = sql => Array.from(scan(sql));
assert.deepEqual(names('SELECT * FROM t WHERE id=${id} OR parent_id=${id} AND status=${status}'), ['id', 'status']);
assert.deepEqual(names("SELECT '${literal}', 'it''s ${quoted}', `${id}entifier`, \"${column}\" FROM t -- ${comment}\n WHERE id=${id} /* ${skip} */"), ['literal', 'quoted', 'id']);
assert.deepEqual(names("SELECT '${id}' AS id, 'prefix ${joined}' AS label -- ${comment}"), ['id', 'joined']);
assert.deepEqual(names('SELECT 1 # ${comment}\n WHERE x=${x}'), ['x']);
assert.deepEqual(names('SELECT value::text FROM t WHERE value=${value}'), ['value']);
assert.deepEqual(names(''), []);
assert.deepEqual(names('SELECT * FROM t WHERE id=:old AND x=${x}'), ['x']);
assert.deepEqual(names('SELECT ${__proto__}, ${constructor}, ${id-with-dash}'), ['__proto__', 'constructor']);
assert.doesNotMatch(source, /<p>\$\{result\.row_count\} 行/);
assert.match(source, /result\.rows\.slice\(0, 50\)/);
assert.match(source, /默认展示前\s*50\s*行/);
const renderStart = source.indexOf('  function renderResult(result) {');
const renderEnd = source.indexOf('\n  el(\'run\')', renderStart);
const resultNode = {innerHTML: ''};
const renderResult = vm.runInNewContext(`(function(){${source.slice(renderStart, renderEnd)};return renderResult;})()`, {
  el: () => resultNode,
  escape: value => String(value)
});
renderResult({columns: [{name: 'id'}], rows: Array.from({length: 60}, (_, id) => ({id})), has_more: false});
assert.equal((resultNode.innerHTML.match(/<tr>/g) || []).length, 51, 'preview should show the header and first 50 result rows');
assert.match(resultNode.innerHTML, /默认展示前\s*50\s*行/);
const css = fs.readFileSync('static/manager/sql2api/sql2api.css', 'utf8');
assert.match(css, /\.s2a-results>header \.small-btn\{min-height:25px;padding:3px 7px\}/);
assert.match(css, /\.s2a-editor-heading\{padding-block:4px\}/);
console.log('PASS sql2api preview parameter extraction and 50-row display');
