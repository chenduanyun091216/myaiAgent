const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js','utf8');
const start=source.indexOf('  function renderItems(');
const end=source.indexOf('\n  function ',start+1);
function check(reduce=false,broken=false){
  const animations=[];
  const card=(id,left,top)=>({dataset:{knowledgeItem:id},getBoundingClientRect:()=>({left,top}),animate(frames,options){if(broken)throw Error('interrupted');animations.push({id,frames,options});return {finished:Promise.resolve()};}});
  let cards=[card('deleted',0,0),card('second',210,0),card('third',0,180)];
  const target={querySelectorAll:()=>cards,set innerHTML(html){this.html=html;cards=html?[card('second',0,0),card('third',210,0)]:[];}};
  const ctx={window:{matchMedia:()=>({matches:reduce})},itemMarkup:item=>item.id,esc:String};
  vm.runInNewContext(source.slice(start,end),ctx);
  ctx.renderItems(target,[{id:'second'},{id:'third'}],'empty',true);
  if(reduce||broken)assert.equal(animations.length,0);
  else {
    assert.equal(animations.length,2);
    assert.equal(animations[0].frames[0].translate,'210px 0px');
    assert.equal(animations[1].frames[0].translate,'-210px 180px');
    assert.equal(animations[0].options.duration,750);
    assert.equal(animations[0].options.easing,'cubic-bezier(.4,0,.25,1)');
    assert.equal(animations[0].frames[1].translate,'0px 0px');
  }
  ctx.renderItems(target,[],'empty',true);
  assert.match(target.html,/empty/);
}
check();check(true);check(false,true);
console.log('PASS knowledge deletion reflow: same-row and cross-row movement, reduced motion, animation failure and empty state');
