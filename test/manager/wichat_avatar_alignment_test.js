const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(css, /\.wichat-main>header>div\{margin-right:2px\}/,
  'the header avatar column shares the sent-message right edge');
assert.match(indexHtml, /wichat\/wichat\.css\?v=[^"\n]+/,
  'the alignment correction uses a fresh stylesheet cache key');

console.log('PASS WiChat header avatar aligns with sent-message avatars');
