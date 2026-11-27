const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/manager/personal-favorites/personal-favorites.js','utf8');
const renderSource=source.slice(source.indexOf('  const render ='),source.indexOf('  async function load('));
function check({reduce=false,broken=false,empty=false}={}){
  const animations=[];
  const card=(id,left,top)=>({dataset:{favoriteId:id},getBoundingClientRect:()=>({left,top}),animate(frames,options){if(broken)throw Error('cancelled');animations.push({frames,options});return {finished:Promise.resolve()};}});
  let cards=[card('deleted',0,0),card('second',210,0),card('third',0,180)];
  const list={querySelectorAll:()=>cards,set innerHTML(value){this.html=value;cards=empty?[]:[card('second',0,0),card('third',210,0)];}};
  const ctx={state:{items:empty?[]:[{id:'second',kind:'text',title:'Second'},{id:'third',kind:'text',title:'Third'}],total:2},window:{matchMedia:()=>({matches:reduce})},$:id=>id==='favoritesList'?list:{},types:{text:['文字','≡']},safeUrl:()=>'',escapeHtml:String};
  vm.runInNewContext(renderSource+'\nglobalThis.render=render;',ctx);
  ctx.render(true);
  if(reduce||broken||empty)assert.equal(animations.length,0);
  else {
    assert.equal(animations.length,2);
    assert.equal(animations[0].frames[0].transform,'translate(210px,0px)');
    assert.equal(animations[1].frames[0].transform,'translate(-210px,180px)');
    assert.equal(animations[0].options.duration,360);
  }
  if(empty)assert.equal(list.html,'');
}
check();check({reduce:true});check({broken:true});check({empty:true});
console.log('PASS favorites reflow: same-row/cross-row movement, empty state, reduced motion and animation failure');
for(const first of [false,true])for(const reduce of [false,true]){
  const animations=[];
  const card=(id,left)=>({dataset:{favoriteId:id},getBoundingClientRect:()=>({left,top:0}),animate(frames,options){animations.push({id,frames,options});return {finished:Promise.resolve()};}});
  let cards=first?[]:[card('existing',0)];
  const list={querySelectorAll:()=>cards,set innerHTML(value){cards=[card('new',0),...(first?[]:[card('existing',210)])];}};
  const ctx={state:{items:[{id:'new',kind:'text',title:'New'},...(first?[]:[{id:'existing',kind:'text',title:'Existing'}])],total:first?1:2},window:{matchMedia:()=>({matches:reduce})},$:id=>id==='favoritesList'?list:{},types:{text:['文字','≡']},safeUrl:()=>'',escapeHtml:String};
  vm.runInNewContext(renderSource+'\nglobalThis.render=render;',ctx);
  ctx.render(true,true);
  assert.equal(animations.length,reduce?0:first?1:2);
  if(!reduce){
    assert.equal(animations[0].id,'new');
    assert.equal(animations[0].frames[0].opacity,0);
    assert.equal(animations[0].frames[1].opacity,1);
    assert.equal(animations[0].options.duration,360);
    if(!first)assert.equal(animations[1].frames[0].transform,'translate(-210px,0px)');
  }
}
assert.match(source,/load\(false, null, uploaded > 0\)/,'successful file uploads enable entrance animation');
assert.match(source,/favoritesForm'\)\.onsubmit[\s\S]*?await load\(false, null, true\)/,'new notes and links enable entrance animation');
console.log('PASS favorites insertion: first card, existing cards make room, reduced motion and creation/upload entry points');
