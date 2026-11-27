const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const styles = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
assert.match(source, /tr\.insertCell\(\)\.className = 'dbw-row-number';/);
assert.match(source, /rowNumber\.textContent = String\(displayIndex \+ 1\);/);
assert.match(source, /paintResultRow\(grid, tr, item, start \+ i\)/, 'row numbers include the virtual window offset');
assert.match(source, /row\?\.cells\[result\.columns\.indexOf\(firstEditable\) \+ 1\]/);
assert.match(styles, /\.dbw-result-table :is\(th, td\)\.dbw-row-number \{ box-sizing: border-box; width: 44px; min-width: 44px; max-width: 44px; color: var\(--muted\); text-align: center;/);
console.log('PASS database workbench query results show visible row numbers without shifting edit targets');
