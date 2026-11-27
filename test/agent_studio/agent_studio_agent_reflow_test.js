const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(script, /animateManagerCardDelete\(card,\{collapse:false\}\)/, 'agent cards are not collapsed before the list is re-rendered');
assert.match(script, /agents=agents\.filter\(item=>String\(item\.id\)!==String\(agent\.id\)\)[\s\S]*?if\(String\(activeAgentId\)===String\(agent\.id\)\)resetEditor\(\);[\s\S]*?else renderAgents\(\);[\s\S]*?animateAgentCardReflow\(previousTops\);/, 'the remaining agent cards reflow after the final render');
assert.match(script, /card\.style\.visibility='hidden'/, 'the deleted card stays in layout until the API completes, avoiding a premature jump');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*agent-delete-reflow-02/, 'the agent reflow cache key is fresh');

const start = script.indexOf('  function animateAgentCardReflow(previousTops) {');
const end = script.indexOf('\n  }', start) + 4;
assert(start >= 0 && end > start, 'agent reflow helper is discoverable');
const animations = [];
const button = {dataset: {agentSelect: 'a2'}};
const card = {querySelector: () => button, getBoundingClientRect: () => ({top: 260}), animate: (frames, options) => { animations.push({frames, options}); }};
const context = vm.createContext({
  window: {matchMedia: () => ({matches: false})},
  el: () => ({querySelectorAll: () => [card]}),
});
vm.runInContext(`${script.slice(start, end)}\nglobalThis.reflow=animateAgentCardReflow;`, context);
context.reflow(new Map([['a2', 180]]));
assert.equal(animations.length, 1);
assert.equal(animations[0].frames[0].transform, 'translateY(-80px)');
assert.equal(animations[0].options.duration, 280);
assert.equal(animations[0].options.easing, 'cubic-bezier(.22,1,.36,1)');
console.log('PASS agent cards reflow softly after the deleted card leaves the grid');

const render = script.slice(script.indexOf('  function renderAgents() {'), script.indexOf('  function renderPublishedAgentApis() {'));
function selectionMotion(tab, previousWasSystem, reduced = false, inFlight = false) {
  const animations = [];
  function node() {
    return {
      style:{}, dataset:{}, append(){}, setAttribute(){}, remove(){},
      classList:{add(){}, remove(){}, toggle(){}, contains:() => previousWasSystem},
      getBoundingClientRect:() => ({left:0, top:120, width:250, height:110}),
      animate(frames, options) { animations.push({frames, options}); return {}; }
    };
  }
  const previous = {...node(), querySelector:() => ({dataset:{agentSelect:'1'}}),
    getBoundingClientRect:() => ({left:0, top:0, width:250, height:110})};
  const motion = inFlight ? {...node(), getBoundingClientRect:() => ({left:0, top:50, width:250, height:110})} : null;
  const root = {
    ...node(), clientLeft:0, clientTop:0, scrollLeft:0, scrollTop:0,
    replaceChildren(){ this.rendering = true; },
    querySelector(selector) {
      if (selector === '.agent-studio-selection-motion') return motion;
      if (selector.includes('-system.active') && !previousWasSystem) return null;
      return this.rendering ? node() : previous;
    }
  };
  const agent = {id:2, name:'测试 Agent', agent_type:'scenario', is_system:tab === 'system'};
  const context = {el:id => id === 'agentStudioList' ? root : null, document:{createElement:node},
    window:{matchMedia:() => ({matches:reduced})}, getComputedStyle:() => ({}), updateAgentTabs(){},
    activeAgentTab:tab, activeAgentId:'2', systemAgents:[agent], agents:[agent], sortAgentsByPin:items => items,
    chatAgentOpen:() => false, systemAgentIconPaths:{}, managerUserDisplayName:() => '测试用户',
    setManagerPermission(){}, managerCurrentUser:{}, defaultEngine:'agent'};
  vm.runInNewContext(render + '\nrenderAgents();', context);
  return animations;
}
const systemMotion = selectionMotion('system', true);
const personalMotion = selectionMotion('mine', false);
assert.equal(personalMotion.length, 1);
assert.equal(JSON.stringify(personalMotion), JSON.stringify(systemMotion));
assert.equal(selectionMotion('mine', false, false, true)[0].frames[0].transform, 'translate(0px, -70px) scale(1, 1)');
assert.equal(selectionMotion('mine', true).length, 0);
assert.equal(selectionMotion('mine', false, true).length, 0);
console.log('PASS personal and system selection use the same motion and respect reduced motion');
