const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '../..', name), 'utf8');
const template = read('templates/manager/index.html');
const css = read('static/manager/shared/manager-focus.css');
// The shared policy must load after feature styles, or feature rings win again.
const styles = [...template.matchAll(/<link[^>]*href="([^"]+\.css[^\"]*)"/g)].map(match => match[1]);
const order = styles.map(style => style.split('?')[0].split('/').pop());
const focusIndex = order.indexOf('manager-focus.css');
const quickAccessIndex = order.indexOf('quick-access.css');
assert.ok(focusIndex !== -1, 'manager-focus.css must be loaded by the Manager shell');
assert.ok(quickAccessIndex !== -1, 'quick-access.css must be loaded by the Manager shell');
assert.ok(focusIndex > quickAccessIndex, 'shared focus policy must load after feature styles');

// Pointer focus stays quiet; keyboard focus must be visibly ringed (DESIGN.md §5).
assert.match(css, /:focus:not\(:focus-visible\)/, 'pointer focus suppression is scoped to :focus:not(:focus-visible)');
assert.match(css, /outline: none !important/);
assert.match(css, /box-shadow: none !important/);
assert.match(css, /:is\(input, select, textarea\)[^\n]*:focus-visible/);
assert.match(css, /:focus-within/);
assert.match(css, /:focus-visible\s*\{[^}]*outline: 1px solid/m, 'keyboard focus keeps a visible ring');
assert.match(css, /outline-offset: -1px !important/, 'the ring is offset from the control border');
assert.match(css, /\.agent-studio-work-composer:focus-within/, 'the Agent Studio work composer keeps its resting hairline on focus');
assert.match(css, /#agentStudioWorkInput:focus(?:,|\s)/, 'the Agent Studio work input opts out of the keyboard ring');
assert.match(css, /#agentStudioWorkInput:focus-visible/, 'the Agent Studio work input opts out of the keyboard focus-visible ring');
assert.match(template, /manager-focus\.css\?v=[^"]*agent-work-composer-no-ring-01/, 'the focus policy cache version tracks the work composer fix');
console.log('Shared focus policy: load order, pointer suppression, keyboard ring passed');
