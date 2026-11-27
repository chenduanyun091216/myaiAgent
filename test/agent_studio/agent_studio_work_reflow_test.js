const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(script, /let pendingWorkConversationReflow=null;/, 'work history has a pending FLIP state');
assert.match(script, /async function loadWorkConversation\(conversationId, \{skipInitialRender=false\}=\{\}\)/, 'loading an active conversation can skip its intermediate render');
assert.match(script, /if\(!skipInitialRender\)renderWorkConversations\(\)/, 'the intermediate list render is suppressed during a delete reflow');
assert.match(script, /if\(conversationId&&workConversations\.some\(item=>String\(item\.id\)===String\(conversationId\)\)\)await loadWorkConversation\(conversationId,\{skipInitialRender\}\)/, 'the skip flag reaches loadWorkConversation');
assert.match(script, /const reflowTops=pendingWorkConversationReflow;pendingWorkConversationReflow=null;\s*if\(reflowTops\)animateWorkConversationReflow\(reflowTops\);/, 'the first final render applies the pending reflow before paint');
assert.match(script, /const reflowTops=succeeded\?previousTops:null;\s*if\(reflowTops\)pendingWorkConversationReflow=reflowTops;\s*await loadWorkConversations\('', \{skipInitialRender:Boolean\(reflowTops\)\}\)/, 'deleting work conversations starts the FLIP at the post-delete render');
assert.doesNotMatch(script, /if\(succeeded\)animateWorkConversationReflow\(previousTops\);/, 'the old post-load-only reflow is removed');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*work-reflow-apply-01/, 'the work history reflow cache key is fresh');
console.log('PASS work history reflow is applied on the first post-delete render');

const vm = require('node:vm');
const start = script.indexOf('  function animateWorkConversationReflow(previousTops) {');
const end = script.indexOf('\n  }', start) + 4;
assert(start >= 0 && end > start, 'work reflow helper is discoverable');
const animations = [];
const row = {animate: (frames, options) => { animations.push({frames, options}); return {finished: Promise.resolve()}; }, getBoundingClientRect: () => ({top: 160})};
const button = {dataset: {workConversation: 'a'}, parentElement: row};
const context = vm.createContext({
  window: {matchMedia: () => ({matches: false})},
  el: () => ({querySelectorAll: () => [button]}),
});
vm.runInContext(`${script.slice(start, end)}\nglobalThis.reflow=animateWorkConversationReflow;`, context);
context.reflow(new Map([['a', 100]]));
assert.equal(animations.length, 1);
assert.equal(animations[0].frames[0].transform, 'translateY(-60px)');
assert.equal(animations[0].options.duration, 280);
assert.equal(animations[0].options.easing, 'cubic-bezier(.22,1,.36,1)');
console.log('PASS work history reflow helper softly lifts remaining rows by their old offset');
