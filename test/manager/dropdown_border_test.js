const assert = require('node:assert/strict');
const fs = require('node:fs');
const read = p => fs.readFileSync(p, 'utf8');
const focus = read('static/manager/shared/manager-focus.css');
const dropdown = read('static/manager/shared/themed-select.css');
assert.ok(focus.includes('[data-manager-select-root]'), 'Swagger must share dropdown border policy');
for (const selector of ['select', '.manager-select-search', '.workflow-multi-search', '.dbw-structure-multi-search', '.workflow-multi-trigger', '.dbw-structure-multi-trigger', '.rag-collection-trigger', '.agent-studio-collection-picker']) {
    assert.ok(focus.includes(selector), `missing dropdown family: ${selector}`);
}
assert.match(focus, /border:\s*1px solid var\(--manager-dropdown-border/);
assert.match(focus, /border-color:\s*color-mix\(in srgb, var\(--manager-dropdown-accent[^;]*12%/);
assert.doesNotMatch(dropdown, /box-shadow:\s*0 0 0 [2-9]px/);
assert.match(read('templates/manager/swagger.html'), /manager-focus\.css\?v=[^"\']+/);
console.log('PASS shared dropdown thin pale border coverage and no halo');
