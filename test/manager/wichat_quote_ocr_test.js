const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(script, /const wichatQuote=replyId\?\{conversation_id:conversationId,message_id:replyId\}:undefined/);
assert.match(script, /wichat_quote:wichatQuote/);
assert.match(script, /reply_to_id:replyId/);
assert.match(index, /wichat\/wichat\.js\?v=[\w-]+/);

console.log('PASS WiChat model actions send quote identifiers for server-side attachment OCR');
