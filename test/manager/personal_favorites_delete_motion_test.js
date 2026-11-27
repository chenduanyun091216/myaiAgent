const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source=fs.readFileSync('static/manager/personal-favorites/personal-favorites.js','utf8');
const marker="  $('favoritesList').addEventListener('click', async event => {";
const start=source.indexOf(marker)+marker.length;
const end=source.indexOf('\n  });',start);
assert.ok(start>=marker.length&&end>start);
async function check({fail=false,cancel=false,stale=false}={}){
  const item={id:'owned',title:'Example',kind:'file'},state={items:[item],session:1,request:0};
  const card={dataset:{favoriteId:item.id}},button={dataset:{favoriteAction:'delete'}},calls=[];
  let finish;
  const ctx={state,endpoint:'/favorites',uiConfirm:async()=>!cancel,notifyFilesChanged:()=>calls.push('file-change'),
    api:async(url,options)=>{if(!options){calls.push('reload');return {items:[],total:0};}calls.push('delete');if(fail)throw Error('failed');return {file_cleanup_pending:true};},
    animateManagerCardDelete:target=>{assert.equal(target,card);calls.push('animate');return new Promise(resolve=>{finish=resolve;});},
    render:reflow=>{assert.equal(reflow,true);calls.push('render');},size:String,URLSearchParams,$:()=>({value:'',disabled:false}),message:text=>{if(text&&text!=='正在读取…')calls.push(text);}};
  vm.runInNewContext(source.slice(source.indexOf('  async function load('),source.indexOf('  function textPayload('))+'\nasync function click(event){'+source.slice(start,end)+'}',ctx);
  const pending=ctx.click({target:{closest:selector=>selector==='[data-favorite-action]'?button:selector==='[data-favorite-id]'?card:null}});
  await new Promise(resolve=>setImmediate(resolve));
  if(cancel){assert.deepEqual(calls,[]);return;}
  if(fail){await pending;assert.deepEqual(calls,['delete','failed']);assert.equal(button.disabled,false);return;}
  assert.deepEqual(calls,['delete','file-change','reload','animate']);
  if(stale)state.session++;
  finish();await pending;
  if(stale)assert.deepEqual(calls,['delete','file-change','reload','animate']);
  else {assert.deepEqual(calls,['delete','file-change','reload','animate','render','收藏已删除，附件清理失败，请联系管理员']);assert.equal(button.disabled,false);}
}
(async()=>{await check();await check({fail:true});await check({cancel:true});await check({stale:true});console.log('PASS personal favorites particles: success ordering, failure, cancellation, session isolation and file cleanup notice');})().catch(error=>{console.error(error);process.exitCode=1;});
