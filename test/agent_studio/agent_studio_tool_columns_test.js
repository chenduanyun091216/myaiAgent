const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const css = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(css, /@property --agent-tool-panel-width \{ syntax: '<length-percentage>'; inherits: false; initial-value: 35%; \}/, 'the tool panel width is a registered animatable property');
assert.match(css, /#view-agent-studio\[data-chat-agent="open"\] \.agent-studio-tools\s*\{[^}]*grid-template-columns:\s*min\(100%,\s*var\(--agent-tool-card-width,\s*100%\)\)/, 'the single tool column preserves the original card width within the available space');
assert.match(css, /\.agent-studio-layout \{ transition:--agent-tool-panel-width \.6s cubic-bezier\(\.16,1,\.3,1\); \}/, 'the tool column width is animated');
assert.match(script, /function chatAgentToolCardRects\(\)/, 'card positions are captured before the column change');
assert.match(script, /let chatAgentLayoutTimer = 0;/, 'the left-width cleanup timer is declared before open/close use it');
assert.match(script, /function pinChatAgentLayout\(layout, previousRects\)/, 'the existing grid is measured before opening the conversation');
assert.match(script, /chatAgentToolRectsBeforeOpen\.get\(card\.dataset\.toolId\)\?\.height;\s*if\(cardHeight>0\)card\.style\.height=/, 'single-column cards preserve their original rendered heights');
assert.match(script, /const pinned=Number\.parseFloat\(layout\.style\.getPropertyValue\('--agent-left-panel-width'\)\)/, 'an existing pinned left width is reused across repeated clicks');
assert.match(script, /if\(!\(pinned>0\)\)/, 'only a real base layout gets a fresh left-width measurement');
assert.doesNotMatch(script, /agent-studio-list-panel'\)\?\.getBoundingClientRect\(\)\.width/, 'panel margins are not mistaken for the grid track width');
assert.match(script, /function openChatAgent\(agent=null\) \{[\s\S]*?const previousRects = chatAgentToolCardRects\(\);[\s\S]*?applyChatAgentOpen\(agent\);[\s\S]*?animateChatAgentToolCards\(previousRects\);/, 'opening the chat page starts the staggered insertion from old card positions');
assert.match(script, /function closeChatAgent\(\) \{[\s\S]*?const previousRects = chatAgentToolCardRects\(\);[\s\S]*?applyChatAgentClose\(\);[\s\S]*?animateChatAgentToolCards\(previousRects\);/, 'closing the chat page starts the reverse stagger');
assert.match(script, /delay: Math\.min\(index \* 30, 180\)/, 'cards enter one after another instead of all at once');
assert.match(script, /duration: 540/, 'the staggered insertion uses a soft 340ms duration');
assert.doesNotMatch(script, /before\.width - after\.width|width: `\$\{before\.width\}px`/, 'the old width-scaling FLIP no longer fights the layout');
assert.match(script, /--agent-left-panel-width/, 'the left list width is pinned while the tool column changes');
assert.match(script, /wasOpen=chatAgentOpen\(\)/, 'closing an already closed chat page does not schedule a stale left-width reset');
assert.match(script, /if\(layout&&wasOpen\)\{/, 'left-width cleanup only runs after a real chat close');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*tool-columns-soft-02/, 'the tool column script cache key is fresh');
assert.match(index, /agent-studio\/agent-studio\.css\?v=[^"]*tool-columns-soft-02/, 'the tool column style cache key is fresh');

const start = script.indexOf('  function animateChatAgentToolCards(previousRects) {');
const end = script.indexOf('\n  }', start) + 4;
assert(start >= 0 && end > start);
const animations = [];
const cards = ['a', 'b', 'c'].map((id, index) => ({
  dataset: {toolId: id},
  getBoundingClientRect: () => ({left: 200, top: 100 + index * 84, width: 240, height: 76}),
  animate: (frames, options) => animations.push({id, frames, options}),
}));
const context = vm.createContext({
  window: {matchMedia: () => ({matches: false})},
  el: () => ({querySelectorAll: () => cards}),
});
vm.runInContext(`${script.slice(start, end)}\nglobalThis.animateColumns=animateChatAgentToolCards;`, context);
context.animateColumns(new Map([
  ['a', {left: 200, top: 40}],
  ['b', {left: 200, top: 124}],
  ['c', {left: 200, top: 208}],
]));
assert.equal(animations.length, 3);
assert.deepEqual(animations.map(item => item.options.delay), [0, 30, 60]);
assert.deepEqual(animations.map(item => item.frames[0].transform), ['translate(0px,-60px)', 'translate(0px,-60px)', 'translate(0px,-60px)']);
assert.equal(animations[0].options.duration, 540);
assert.equal(animations[0].options.easing, 'cubic-bezier(.16,1,.3,1)');
console.log('PASS chat page narrows the tool panel and staggers cards into their new rows');

(async () => {
  const start = script.indexOf('  function pinChatAgentLayout(layout, previousRects) {');
  const end = script.indexOf('  function applyChatAgentOpen(agent=null) {', start);
  assert(start >= 0 && end > start);
  const view = {dataset: {}, querySelector: selector => selector === '.agent-studio-layout' ? layout : null};
  const properties = new Map();
  const layout = {
    style: {
      setProperty: (name, value) => properties.set(name, value),
      getPropertyValue: name => properties.get(name) || '',
      removeProperty: name => properties.delete(name),
    },
    classList: {add() {}, remove() {}},
  };
  let computedCalls = 0;
  const toolGrid = {querySelectorAll: () => []};
  const context = vm.createContext({
    el: id => id === 'view-agent-studio' ? view : id === 'agentStudioTools' ? toolGrid : null,
    window: {matchMedia: () => ({matches: false})},
    getComputedStyle: node => {
      computedCalls++;
      return node === layout ? {gridTemplateColumns: '350px 600px 500px'}
        : {gridTemplateColumns: '236.5px 236.5px', columnGap: '7px'};
    },
    chatAgentOpen: () => view.dataset.chatAgent === 'open',
    applyChatAgentOpen: () => { view.dataset.chatAgent = 'open'; },
    applyChatAgentClose: () => { delete view.dataset.chatAgent; },
    clearTimeout,
    setTimeout,
  });
  vm.runInContext(`let chatAgentLayoutTimer=0,chatAgentToolRectsBeforeOpen=new Map();\n${script.slice(start, end)}\nglobalThis.openChat=openChatAgent;globalThis.closeChat=closeChatAgent;`, context);
  context.openChat();
  assert.equal(properties.get('--agent-left-panel-width'), '350px');
  assert.equal(properties.get('--agent-tool-card-width'), '236.5px');
  assert.equal(properties.get('--agent-chat-tool-panel-width'), '256.5px');
  context.closeChat();
  context.openChat();
  assert.equal(properties.get('--agent-left-panel-width'), '350px', 'repeat click keeps the original pinned left width');
  assert.equal(computedCalls, 2, 'repeat click does not remeasure the transient closed layout');
  await new Promise(resolve => setTimeout(resolve, 800));
  assert.equal(properties.get('--agent-left-panel-width'), '350px', 'the stale close timer cannot clear the newly opened left width');
  console.log('PASS repeated dialogue-mode clicks keep the left agent column width pinned');
})().catch(error => { console.error(error); process.exitCode = 1; });
