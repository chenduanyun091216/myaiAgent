const assert = require('node:assert/strict');
const fs = require('node:fs');

const closeIconsCss = fs.readFileSync('static/manager/shared/manager-x-icons.css', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');

for (const selector of [
  '.chat-session-delete',
  '.settings-close',
  '.favorites-icon-button',
  '.vector-search-clear',
  '.vector-imported-file-delete',
  '#workflowInspectorClose',
  '#wichat-user-card [data-user-card-close]',
]) {
  assert.ok(closeIconsCss.includes(selector), `${selector} uses the shared 12px × style`);
}
assert.match(closeIconsCss, /font-size:\s*12px/);
assert.match(closeIconsCss, /#closeSettings\s*\{[^}]*width:\s*24px;[^}]*height:\s*24px;[^}]*border-radius:\s*7px/s);
assert.match(indexHtml, /manager-x-icons\.css\?v=20261002-03/);

console.log('PASS manager close and × icon sizes');
