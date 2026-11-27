const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.match(source, /grid\.mappings = result\.columns\.map\(column => columnEditInfo\(editability, column\)\);[\s\S]*const title = grid\.mappings\[index\]\?\.description[\s\S]*if \(sort\.title !== title\) sort\.title = title;/);
assert.match(manager, /database-workbench\.js\?v=[^"\']+/);
console.log('PASS query result headers expose field descriptions as hover tooltips');
