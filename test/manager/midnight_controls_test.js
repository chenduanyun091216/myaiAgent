const assert = require('node:assert/strict');
const fs = require('node:fs');
const css = fs.readFileSync('static/manager/shared/manager-midnight-controls.css', 'utf8');
const page = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.ok(page.indexOf('manager-midnight-controls.css') > page.indexOf('manager-enterprise.css'));
for (const selector of ['.small-btn', '.small-btn.danger', '.nav-collapse-btn', 'select', '.modal-card', ':disabled', ':hover:not(:disabled)']) {
    assert.ok(css.includes(selector), `missing dark control coverage: ${selector}`);
}
assert.ok(css.includes('color-scheme: dark'));
assert.ok(css.includes('body:has(#shell[data-theme="midnight"])'));
assert.ok(!/#[fF]{3,6}\b/.test(css), 'no white control surfaces');
console.log('PASS midnight control scope, states and final stylesheet loading');
