const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const templateSource = fs.readFileSync('static/manager/templates/actions.js', 'utf8');
const knowledgeSource = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
async function templateCheck(fail) {
  let handler, finish;
  const calls=[], card={dataset:{index:'0'}};
  const ctx={templates:[{identifier:'owned'}],managerCanManageResource:()=>true,
    $:id=>id==='templateRows'?{addEventListener:(_,fn)=>{handler=fn;}}:{},setManagerPermission(){},
    uiConfirm:async()=>true,uiAlert:()=>calls.push('error'),
    api:async()=>{calls.push('delete');if(fail)throw Error('failed');},
    animateManagerCardDelete:target=>{assert.equal(target,card);calls.push('animate');return new Promise(resolve=>{finish=resolve;});},
    loadTemplates:()=>calls.push('reload')};
  vm.runInNewContext(templateSource,ctx);
  const pending=handler({target:{closest:selector=>selector==='.template-card[data-index]'?card:selector==='.template-cancel'?{}:null}});
  await new Promise(resolve=>setImmediate(resolve));
  if(fail)assert.deepEqual(calls,['delete','error']);
  else {assert.deepEqual(calls,['delete','animate']);finish();}
  await pending;
  if(!fail)assert.deepEqual(calls,['delete','animate','reload']);
}
async function knowledgeCheck(fail) {
  const start=knowledgeSource.indexOf('  async function deleteKnowledgeItem(');
  const end=knowledgeSource.indexOf('\n  function ',start);
  assert.ok(start>=0&&end>start);
  let finish, finishReload;
  const calls=[], button={},list={children:[{}]},search={children:[{}]};
  const card={dataset:{knowledgeItem:'42'},parentElement:list,style:{},remove(){calls.push('remove');}};
  const preview={dataset:{previewItem:'42'}}, dialog={hidden:false};
  const ctx={pendingDeletes:new Set(),knowledgeScopeRequest:1,currentScope:'mine',uiConfirm:async()=>true,
    request:async path=>{if(path==='/list'){calls.push('reload');return new Promise(resolve=>{finishReload=resolve;});}calls.push('delete');if(fail)throw Error('failed');},closePreview:()=>calls.push('close'),
    $:id=>({knowledgePreview:preview,knowledgeScopeList:list,knowledgeResultsList:search,knowledgeDialog:dialog})[id],
    document:{querySelectorAll:()=>[card]},
    renderItems:(target,items,empty,reflow)=>{assert.equal(target,list);assert.equal(reflow,true);calls.push('render');},
    animateManagerCardDelete:target=>{assert.equal(target,card);calls.push('animate');return new Promise(resolve=>{finish=resolve;});},
    loadHome:async()=>calls.push('home'),showError:()=>calls.push('error')};
  vm.runInNewContext(knowledgeSource.slice(start,end),ctx);
  const pending=ctx.deleteKnowledgeItem('42',card,button);
  await new Promise(resolve=>setImmediate(resolve));
  if(fail){assert.deepEqual(calls,['delete','error']);assert.equal(button.disabled,false);}
  else {
    assert.deepEqual(calls,['delete','close','animate']);
    finish();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(card.style.visibility,'hidden');
    finishReload({items:[]});
  }
  await pending;
  if(!fail)assert.deepEqual(calls,['delete','close','animate','reload','render','remove','home']);
}
(async()=>{for(const fail of [false,true]){await templateCheck(fail);await knowledgeCheck(fail);}console.log('PASS template and own knowledge deletion: success, failure, target card and animation before refresh');})().catch(error=>{console.error(error);process.exitCode=1;});
