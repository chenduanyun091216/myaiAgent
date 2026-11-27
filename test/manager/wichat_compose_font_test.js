const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');
const managerStyles = fs.readFileSync('templates/manager/styles.html', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');
const composerRules = css.match(/\.wichat-compose textarea\s*\{[^}]*\}/g) || [];

assert.match(managerStyles, /:is\(#shell, \.wichat-window\) \.chat-bubble, :is\(#shell, \.wichat-window\) \.chat-markdown \{ font-size:13px; \}/);
assert.match(composerRules.at(-1) || '', /font-size:13px/, 'typed WiChat message text matches the 13px chat bubble');
assert.match(css, /\.wichat-compose textarea::placeholder\s*\{font-size:12px;/, 'the prompt hint remains visually secondary');
assert.match(indexHtml, /wichat\/wichat\.css\?v=[^"]*20261106-wichat-input-font-01/, 'the updated WiChat styles use a fresh cache key');
console.log('PASS WiChat input text matches chat bubble size');
