const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const start = source.indexOf('  function showKnowledgeCardMenu(');
assert.ok(start >= 0, 'knowledge cards expose a shared context menu');
const end = source.indexOf('\n  async function ', start);
const menu = {
  buttons: [], style: {},
  setAttribute() {}, append(button) { this.buttons.push(button); },
  getBoundingClientRect: () => ({width:120, height:90}),
  querySelectorAll: () => menu.buttons.filter(button => !button.disabled),
};
const calls = [];
const context = {
  closeKnowledgeCardMenu: () => { menu.buttons = []; },
  document: {createElement: tag => tag === 'div' ? menu : {setAttribute(){}, focus(){}}},
  window: {innerWidth:500, innerHeight:400},
  $: () => ({append(){}}),
  pendingDeletes: new Set(),
  openItem: id => calls.push(['view', id]),
  toggleLike: (id, button) => calls.push(['like', id, button]),
  deleteKnowledgeItem: (id, card) => calls.push(['delete', id, card]),
};
vm.runInNewContext(source.slice(start, end), context);
function open(owned, liked) {
  const like = {disabled:owned, getAttribute: () => String(liked)};
  const card = {isConnected:true, dataset:{knowledgeItem:'42', knowledgeOwned:String(owned)}, querySelector: selector => selector === '[data-knowledge-like]' ? like : {focus(){}}};
  context.showKnowledgeCardMenu(card, 490, 390);
  return {card, like, buttons:menu.buttons};
}
let {card, buttons} = open(true, false);
assert.deepEqual(buttons.map(button => [button.textContent, button.disabled]), [['点赞',true],['查看',false],['删除',false]]);
buttons[0].onclick();
buttons[2].onclick();
assert.deepEqual(calls.pop(), ['delete','42',card]);
let {like, buttons:otherButtons} = open(false, true);
assert.deepEqual(otherButtons.map(button => [button.textContent, button.disabled]), [['取消点赞',false],['查看',false],['删除',true]]);
otherButtons[2].onclick();
otherButtons[0].onclick();
otherButtons[1].onclick();
assert.deepEqual(calls, [['like','42',like],['view','42']]);
assert.equal(menu.style.left, '376px');
assert.equal(menu.style.top, '306px');
console.log('PASS knowledge context menu permissions, actions and viewport clamping');
