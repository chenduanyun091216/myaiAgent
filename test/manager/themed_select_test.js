const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/shared/themed-select.js', 'utf8');
const styles = fs.readFileSync('static/manager/shared/themed-select.css', 'utf8');
const scrollbars = fs.readFileSync('static/manager/shared/manager-scrollbars.css', 'utf8');
const page = fs.readFileSync('templates/manager/index.html', 'utf8');
const distribution = fs.readFileSync('templates/manager/data-distribution.html', 'utf8');

assert.match(page, /shared\/themed-select\.css\?v=20261105-06-option-badge-colors-02/);
assert.match(page, /wichat\/wichat\.css\?v=[\w-]+/);
assert.match(page, /shared\/themed-select\.js\?v=[\w-]+/);
assert.match(script, /option\.dataset\.managerOptionBadge/);
assert.match(script, /option\.dataset\.managerOptionBadgeKey/);
assert.match(script, /badgeHue\(badgeKey\)/);
assert.match(script, /is-user-badge/);
assert.match(script, /option\.dataset\.managerOptionLabel/);
assert.match(script, /manager-select-option-badge/);
assert.match(styles, /\.manager-select-option\.has-badge\s*\{[^}]*display:\s*flex/s);
assert.match(styles, /\.manager-select-option\.has-badge\s*\{[^}]*padding-top:\s*4px;[^}]*padding-bottom:\s*4px;/s, 'badge rows keep a 4px vertical inset');
assert.match(styles, /\.manager-select-option-badge\s*\{[^}]*border:\s*0;[^}]*line-height:\s*22px;/s, 'badge is a borderless 22px pill');
assert.match(styles, /\.manager-select-option-badge\.is-user-badge\s*\{[^}]*hsl\(var\(--manager-select-badge-hue/s, 'other owners get a per-user hue');
assert.match(styles, /\.manager-select-option\.has-badge\.is-selected\s*\{\s*color:\s*var\(--manager-dropdown-danger/s, 'selected badge rows use the red token');
assert.match(styles, /--manager-dropdown-danger:\s*#c92f3f;/, 'default dropdown theme exposes a red token');
assert.match(styles, /\.manager-select-option-badge\.is-default-badge\s*\{[^}]*background:\s*var\(--manager-dropdown-selected/s, 'bdaadm keeps the theme tinted pill');
assert.match(styles, /\.manager-select-option\.has-badge\.is-selected::after\s*\{\s*content:\s*none;/, 'collection dropdown rows show no checkmark');
assert.match(script, /search\.type = 'search'/);
assert.match(script, /select\.options\.length >= 8/);
assert.match(script, /optionLabel\(option\)\.toLocaleLowerCase\(\)\.indexOf\(active\.query\.toLocaleLowerCase\(\)\)/);
assert.match(script, /event\.pointerType !== 'touch' && !search\.contains\(event\.target\)/);
assert.match(script, /没有匹配项/);
assert.match(script, /document\.addEventListener\('pointerdown', onPointerDown, true\)/);
assert.match(script, /document\.addEventListener\('keydown', onKeyDown, true\)/);
assert.match(script, /new MutationObserver\(renderOptions\)/);
assert.match(script, /select\.dispatchEvent\(new Event\('input', \{ bubbles: true \}\)\)/);
assert.match(script, /select\.dispatchEvent\(new Event\('change', \{ bubbles: true \}\)\)/);
assert.match(script, /select\.closest\('\.data-time-picker, \.data-time-menu, \[data-preserve-native-picker\]'\)/);
assert.match(script, /target\.id !== 'dataDistributionTbName'/);
assert.match(script, /function themeNativeTitle\(element\)/);
assert.match(script, /titleObserver\.observe\(shell, \{ childList: true, subtree: true, attributes: true, attributeFilter: \['title'\] \}\)/);
assert.match(script, /element\.dataset\.managerTooltipText = text/);
assert.match(script, /element\.setAttribute\('aria-description', text\)/);
assert.match(script, /document\.addEventListener\('pointerover', function \(event\)/);
assert.doesNotMatch(script, /setAttribute\('title'/);
assert.doesNotMatch(script, /row\.title\s*=/);
assert.match(styles, /\.manager-select-popover\s*\{[^}]*position:\s*fixed/s);
assert.match(styles, /\.manager-select-popover\)\[data-theme="aurora"\][\s\S]*?--manager-dropdown-accent:\s*#3b78c6;/, 'body-mounted dropdowns receive Aurora theme tokens');
for (const [theme, accent] of [['ocean', '#0b7273'], ['white', '#0b7273'], ['aurora', '#3b78c6'], ['midnight', '#8fb1ff']]) {
  assert.match(styles, new RegExp(`data-theme="${theme}"[\\s\\S]*?--manager-dropdown-accent:\\s*${accent.replace('#', '\\#')}`), `${theme} dropdown accent follows its theme`);
  assert.match(styles, new RegExp(`:is\\(html, body\\):has\\(#shell\\[data-theme="${theme}"\\]\\) \\{ --manager-dropdown-accent:\\s*${accent.replace('#', '\\#')}`), `${theme} page and body scrollbars follow their theme`);
}
assert.match(script, /optionList\.className = 'manager-select-options manager-scrollbars'/, 'dropdown option list uses the shared theme-aware scrollbar');
assert.match(styles, /\.manager-select-options\s*\{[^}]*overflow-x:\s*hidden;[^}]*overflow-y:\s*auto;/,
  'dropdown lists scroll only vertically');
assert.match(scrollbars, /var\(--manager-dropdown-accent, var\(--brand, #0b7273\)\)/, 'shared scrollbars draw from the active theme accent');
assert.match(styles, /\.manager-select-search\s*\{/);
assert.match(styles, /\.manager-select-tooltip\s*\{[^}]*position:\s*fixed/s);
assert.match(styles, /z-index:\s*2147483647/);
assert.match(styles, /\.manager-select-option\s*\{[^}]*font-size:\s*12px;[^}]*white-space:\s*nowrap;[^}]*text-overflow:\s*ellipsis/s);
assert.match(styles, /\.workflow-multi-option\s*\{\s*min-height:\s*26px;\s*margin:\s*0;\s*padding:\s*3px 7px;/, 'workflow multi options stay compact: margin 0 beats the base label margin-bottom');
assert.match(script, /Math\.min\(520, longest \+ 58\)/, 'long option lists may widen moderately before truncating');
assert.match(distribution, /id="dataDistributionTbName"/);

console.log('PASS themed select integration, native event, accessibility, dynamic option, tooltip, picker-exclusion, and shared style contracts');

assert.match(script, /getComputedStyle\(tooltip\)/, "tooltip width uses the rendered tooltip font");

const userModal = fs.readFileSync('templates/manager/modal.html', 'utf8');
assert.match(userModal, /<div id="modal"[^>]*data-manager-select-dialog/);
assert.match(script, /closest\(selectSelector\)/);
assert.match(script, /\[data-manager-select-dialog\]:is\(dialog\[open\], :popover-open\)/);
