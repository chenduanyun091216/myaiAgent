const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const appended=[];
let workflows=0, reset;
const context={window:{addEventListener:(name,handler)=>{reset=handler;},loadWorkflows:async()=>{workflows++;}},document:{querySelector:()=>({dataset:{src:'/fixture.js?v=one'}}),createElement:()=>({remove(){}}),head:{append:script=>appended.push(script)},getElementById:()=>({setAttribute(){},removeAttribute(){}})}};
vm.runInNewContext(fs.readFileSync('static/manager/shared/manager-assets.js','utf8'),context);
(async()=>{
  const a=context.window.loadManagerWorkflow(),b=context.window.loadManagerWorkflow();
  assert.equal(appended.length,1);appended[0].onload();await Promise.all([a,b]);
  await context.window.loadManagerWorkflow();assert.equal(workflows,1);
  const failed=context.window.loadManagerAsset('screenshot');appended[1].onerror();await assert.rejects(failed);
  const retry=context.window.loadManagerAsset('screenshot');assert.equal(appended.length,3);appended[2].onload();await retry;
  reset(); await context.window.loadManagerWorkflow(); assert.equal(workflows,2,'new login must reload workflow data');
  const html=fs.readFileSync('templates/manager/index.html','utf8');
  for(const name of ['screenshot','workflow'])assert.match(html,new RegExp('type="application/x-manager-script" data-manager-asset="'+name+'" data-src='));
  console.log('PASS lazy assets concurrent loads, workflow once and failure retry');
})().catch(error=>{console.error(error);process.exitCode=1;});
