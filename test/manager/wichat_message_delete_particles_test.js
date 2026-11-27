const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(source, /async function hideMessages\(messageIds,\{exitSelection=false\}=\{\}\)/, 'single and multi message delete share one helper');
assert.match(source, /const particleTarget=row\.querySelector\?\.\('\.wichat-bubble,\.chat-bubble,\.wichat-file-card,\.wichat-message-image'\)\|\|row;return animateManagerCardDelete\(row,\{collapse:false,particleTarget\}\)/, 'deleted message rows emit particles from the bubble, not the full row');
assert.match(source, /if\(messageDeleteAnimating\)return;/, 'message polling cannot rebuild the history while particles are playing');
assert.match(source, /else if\(action==='hide'\)\{if\(!await confirmMessageDeletion\(1\)\)return;await hideMessages\(\[Number\(message.id\)\]\);\}/, 'the message context menu uses the particle delete flow');
assert.match(source, /else if\(action==='hide'\)\{if\(!await confirmMessageDeletion\(1\)\)return;await hideMessages\(\[Number\(messageId\)\]\);\}/, 'the attachment menu uses the particle delete flow');
assert.match(source, /else if\(kind==="hide"\)\{[^}]*await hideMessages\(ids,\{exitSelection:true\}\)/, 'multi-select delete uses the particle delete flow');
assert.match(source, /animateMessageReflow\(previousTops\)/, 'remaining messages reflow after the particle animation');

const start = source.indexOf('  async function hideMessages(messageIds,{exitSelection=false}={}){');
const end = source.indexOf('\n  }', start) + 4;
assert(start >= 0 && end > start);
const animations = [], renders = [], loads = [];
const rows = [
  {dataset: {messageId: '7'}, querySelector: () => ({kind: 'bubble-7'}), getBoundingClientRect: () => ({top: 100})},
  {dataset: {messageId: '8'}, querySelector: () => ({kind: 'bubble-8'}), getBoundingClientRect: () => ({top: 220})},
];
const context = vm.createContext({
  state: {
    user: {username: 'alice'}, messages: [{id: 7}, {id: 8}, {id: 9}], selected: new Set([7, 8]), reply: {id: 7},
  },
  syncGeneration: 1,
  $: id => id === 'wichat-messages' ? {querySelectorAll: () => rows} : {hidden: false},
  pendingMessageReflowTops: null,
  body: value => value,
  api: async () => ({}),
  notify: () => {},
  animateManagerCardDelete: async (row, options) => { animations.push([row.dataset.messageId, options]); },
  renderMessages: messages => renders.push(messages.map(message => message.id)),
  loadMessagesForCurrent: async () => { loads.push(true); },
});
vm.runInContext(`let messageDeleteAnimating=false;let pendingMessageReflowTops=null;\n${source.slice(start, end)}\nglobalThis.hideMessages=hideMessages;`, context);
(async () => {
  const result = await context.hideMessages([7, 8]);
  assert.equal(result, true);
  assert.deepEqual(animations.map(item => item[0]), ['7', '8']);
  assert.ok(animations.every(item => item[1].collapse === false));
  assert.deepEqual(animations.map(item => item[1].particleTarget.kind), ['bubble-7', 'bubble-8']);
  assert.deepEqual(context.state.messages.map(message => message.id), [9]);
  assert.equal(context.state.reply, null);
  assert.deepEqual(renders, [[9]]);
  assert.equal(loads.length, 0, 'the local filtered history is rendered once; no second reload replaces it');
  assert.match(index, /wichat\/wichat\.js\?v=[^"]*message-reflow-01/, 'the message reflow script cache key is fresh');
  console.log('PASS single and multi message delete use particle animations and refresh once');
})().catch(error => { console.error(error); process.exitCode = 1; });

(async () => {
  const reflowStart = source.indexOf('  function animateMessageReflow(previousTops){');
  const reflowEnd = source.indexOf('\n  }', reflowStart) + 4;
  assert(reflowStart >= 0 && reflowEnd > reflowStart, 'message reflow helper is discoverable');
  const animations = [];
  const article = {dataset: {messageId: '9'}, getBoundingClientRect: () => ({top: 240}), animate: (frames, options) => { animations.push({frames, options}); }};
  const context = vm.createContext({
    window: {matchMedia: () => ({matches: false})},
    $: () => ({querySelectorAll: () => [article]}),
  });
  vm.runInContext(`${source.slice(reflowStart, reflowEnd)}\nglobalThis.reflow=animateMessageReflow;`, context);
  context.reflow(new Map([['9', 180]]));
  assert.equal(animations.length, 1);
  assert.equal(animations[0].frames[0].transform, 'translateY(-60px)');
  assert.equal(animations[0].options.duration, 280);
  assert.equal(animations[0].options.easing, 'cubic-bezier(.22,1,.36,1)');
  console.log('PASS remaining chat bubbles reflow upward after message deletion');
})().catch(error => { console.error(error); process.exitCode = 1; });
