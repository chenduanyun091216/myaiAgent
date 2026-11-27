const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
const css = fs.readFileSync(path.join(root, 'static/manager/shared/manager-aurora-theme.css'), 'utf8');
const enterprise = fs.readFileSync(path.join(root, 'static/manager/shared/manager-enterprise.css'), 'utf8');
const databaseWorkbench = fs.readFileSync(path.join(root, 'static/manager/database-workbench/database-workbench.css'), 'utf8');
const apiDocs = fs.readFileSync(path.join(root, 'static/manager/api-docs/api-docs.css'), 'utf8');
const swagger = fs.readFileSync(path.join(root, 'static/manager/api-docs/swagger.css'), 'utf8');
const index = fs.readFileSync(path.join(root, 'templates/manager/index.html'), 'utf8');

assert.match(css, /--brand: #3b78c6;/, 'Aurora accent is a restrained medium blue');
assert.match(css, /--surface-control: #ffffff;/, 'Aurora controls use a neutral white surface');
assert.match(css, /:is\(\.field, \.app-config-card[\s\S]*?background-color: #ffffff;/, 'shared form controls stay white in Aurora');
assert.match(css, /--manager-dropdown-surface: #ffffff;/, 'custom dropdown surface stays white in Aurora');
assert.match(css, /--manager-dropdown-selected: #e6f2fc;/, 'custom dropdown selection uses a restrained blue tint');
assert.match(css, /\.nav button\.active \{ background: rgba\(189, 204, 255, \.11\); box-shadow: none; \}/, 'selected Aurora navigation item is flat');
assert.match(css, /:is\(\.small-btn:not\(\.danger\), \.chat-new, \.toolbar > button:not\(\.danger\), \.workflow-text-btn, \.workflow-inspector-apply\)[\s\S]*?background: linear-gradient\(135deg, #f7fbff, #edf5fd\);/, 'Aurora action buttons use a light blue surface');
assert.match(css, /\.workflow-text-btn, \.workflow-inspector-apply\)[\s\S]*?background: linear-gradient\(135deg, #f7fbff, #edf5fd\);/, 'workflow save and similar actions avoid dark fills');
assert.match(css, /#shell\[data-theme="aurora"\] :is\(\.chat-send, \.chat-send:hover\) \{ color: #fff; border-color: #3b78c6; background: #3b78c6; \}/, 'Aurora chat send icon contrasts with its blue button surface');
assert.match(css, /#shell\[data-theme="aurora"\] \.chat-message:not\(\.user\) \.chat-bubble \{ border-left-color: var\(--brand\) !important; \}/, 'assistant message accent border follows the Aurora theme color');
assert.match(css, /#shell\[data-theme="aurora"\] \.workflow-square-btn:hover \{ color: #fff; border-color: #3b78c6; background: #3b78c6; \}/, 'Aurora workflow square action keeps a contrasting icon on hover');
assert.match(css, /#view-dashboard-v2 \.dashboard-v2-chart \.usage-bubble > span \{\s*background: #3b78c6;/, 'Aurora Token peak bubbles use the theme accent');
assert.match(databaseWorkbench, /#shell\[data-theme="aurora"\] #view-database-workbench \{ --dbw-accent: #3b78c6; \}/, 'database workbench uses the Aurora blue accent');
assert.match(apiDocs, /#shell\[data-theme="aurora"\] \.api-custom-panel[^}]*--swagger-accent: #3b78c6;/, 'API docs use the Aurora blue accent');
assert.match(swagger, /html\[data-theme="aurora"\][^}]*--api-accent: #3b78c6;/, 'Swagger iframe uses the Aurora blue accent');
assert.doesNotMatch(enterprise, /#shell\[data-theme="aurora"\] \.nav button\.active \{ background: #5d70d9; \}/, 'Aurora navigation has no legacy purple override');
assert.match(index, /manager-aurora-theme\.css\?v=[\w-]+"/, 'Aurora theme stylesheet is cache-busted');

console.log('PASS Aurora theme colors, controls, selected navigation and cache version');
