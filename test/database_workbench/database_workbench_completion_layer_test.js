const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
const styles = fs.readFileSync(path.join(root, 'static/manager/database-workbench/database-workbench.css'), 'utf8');
const page = fs.readFileSync(path.join(root, 'templates/manager/index.html'), 'utf8');

assert.match(styles, /\.dbw-query-workspace:has\(\.dbw-sql-completions:not\(\[hidden\]\)\) \.dbw-editor-panel \{ position: relative; z-index: 3; overflow: visible; \}/);
assert.match(styles, /\.dbw-query-workspace:has\(\.dbw-sql-completions:not\(\[hidden\]\)\) \.dbw-editor-body \{ overflow: visible; \}/);
assert.match(page, /database-workbench\.css\?v=[^"\']+/);
