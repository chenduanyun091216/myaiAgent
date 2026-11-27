const assert = require('node:assert/strict');
const fs = require('node:fs');

const styles = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(styles, /#shell \.chat-session-select \{ width:16px; height:16px; font-size:12px; \}/);
assert.match(index, /manager-enterprise\.css\?v=[\w-]+/);

console.log('PASS manager chat batch selection checkbox sizing');
