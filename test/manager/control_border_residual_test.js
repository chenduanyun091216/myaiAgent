const assert = require('node:assert/strict');
const fs = require('node:fs');
const css = fs.readFileSync('static/manager/shared/manager-focus.css', 'utf8');
for (const selector of ['.theme-card.active', '.layout-card.active', '.user-activity-range > summary', '.data-time-toggle', '.template-more > summary', '.agent-studio-agent-menu > summary', 'textarea', ':not([aria-invalid="true"])']) {
    assert.ok(css.includes(selector), `missing residual control coverage: ${selector}`);
}
assert.match(css, /--manager-control-border:\s*#405579/);
assert.match(css, /\.theme-card\.active[^}]*border: 1px solid[^}]*box-shadow: none !important/s);
console.log('PASS residual selected cards, picker menus, form focus and validation exclusions');
