const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/sql2api/completions.js', 'utf8');
const styles = fs.readFileSync('static/manager/sql2api/sql2api.css', 'utf8');
assert.match(source, /type\.textContent = item\.description \|\| item\.type/);
assert.match(source, /if \(item\.description\) option\.title = `\$\{item\.name\} · \$\{item\.description\}`/);
assert.match(styles, /#s2a-completions small\{max-width:56%;font-size:10px;color:var\(--muted\)\}/);
console.log('PASS SQL2API autocomplete displays object descriptions');
