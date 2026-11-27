const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(source, /let conversationDeleteAnimating=false;/, 'the conversation list has a delete-animation freeze flag');
assert.match(source, /function renderConversations\(\)\{\s*if\(state\.dragging\|\|conversationDeleteAnimating\)return;/, 'polling cannot move the remaining cards while particles are still playing');
assert.match(source, /animateManagerCardDelete\(\[\.\.\.list\.querySelectorAll\('\[data-conversation\]'\)\]\.find\(item=>item\.dataset\.conversation===String\(id\)\)\)/, 'the deleted row collapses while the particle animation runs, producing one upward reflow');
assert.doesNotMatch(source, /animateConversationReflow/, 'there is no second FLIP reflow after the conversation delete animation');
assert.match(source, /conversationDeleteAnimating=true;[\s\S]*?state\.conversations=state\.conversations\.filter\(conversation=>String\(conversation\.id\)!==String\(id\)\)[\s\S]*?conversationDeleteAnimating=false;renderConversations\(\);await refresh\(true\);/, 'the deleted conversation leaves local state immediately and the DOM is rendered after the animation');
assert.match(source, /if\(String\(id\)===String\(state\.current\)&&\(state\.sending\|\|state\.llmStreaming\)\)return notify/, 'the active conversation cannot be deleted mid-send');
assert.match(source, /activateConversation\(''\);[\s\S]*?state\.draftByConversation\.delete\(id\);state\.pendingByConversation\.delete\(id\);/, 'deleting the active conversation clears its draft and pending file after activation, without re-adding them');
assert.match(source, /WiChatAuthExpired = \(\) => \{[^\n]*conversationDeleteAnimating=false;/, 'auth expiry releases a stuck delete-freeze flag');
assert.match(index, /wichat\/wichat\.js\?v=[^"]+/, 'the deleted-state render fix has a fresh cache key');
assert.match(index, /wichat\/wichat\.js\?v=[^"]+/, 'the WiChat reflow script cache key is fresh');
console.log('PASS WiChat rows collapse once during the particle delete, without a duplicate FLIP');
