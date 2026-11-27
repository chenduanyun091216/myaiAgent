const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');

const hoverRule = css.match(/#wichat-window \.wichat-message:not\(\.mine\):is\(:hover, \.is-context-menu-open\) \.wichat-bubble \{[^}]*\}/);
assert.ok(hoverRule, 'received messages keep a dedicated hover rule');
assert.match(hoverRule[0], /background: var\(--wichat-light-active, #eef6f3\)/, 'hover paints a pale surface from the WiChat light palette');
assert.doesNotMatch(hoverRule[0], /border-color/, 'hover does not swap the quiet border for a hard outline');

const midnightRule = css.match(/body:has\(#shell\[data-theme="midnight"\]\) #wichat-window \.wichat-message:not\(\.mine\):is\(:hover, \.is-context-menu-open\) \.wichat-bubble \{[^}]*\}/);
assert.ok(midnightRule, 'midnight themes override the hover surface');
assert.match(midnightRule[0], /background: var\(--wichat-surface-2\)/, 'the midnight hover surface stays dark');

assert.match(css, /#wichat-window \.wichat-bubble \{\s*transition: background-color \.16s ease;/, 'hover fades instead of snapping');
assert.match(indexHtml, /wichat\/wichat\.css\?v=[^"]+/, 'the stylesheet cache key tracks the hover change');

console.log('wichat_bubble_hover_test passed');
