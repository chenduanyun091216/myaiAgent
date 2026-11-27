const assert = require('node:assert/strict');
const fs = require('node:fs');

const appearance = fs.readFileSync('static/manager/database-workbench/workbench-appearance.css', 'utf8');
const manager = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(appearance, /#shell #view-database-workbench \.dbw-object-tree \{ overflow-x: hidden; overflow-y: auto;[^}]*scrollbar-width: thin;/);
assert.match(manager, /workbench-appearance\.css\?v=[^"\']+/);
console.log('PASS object tree keeps vertical scrolling without a horizontal scrollbar');
