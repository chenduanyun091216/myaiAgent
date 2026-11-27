const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');

const source=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-extension/service-worker.js'),'utf8');

async function fixture({origin='http://192.168.1.5:28081',granted=true,production=false}={}){
  const events={};
  const scripts=new Map();
  const registrations=[];
  const permissionRequests=[];
  const chrome={
    storage:{local:{get:async()=>({customAppOrigin:origin,customScriptId:'jxai-agent-studio-custom-saved'})}},
    permissions:{contains:async value=>{permissionRequests.push(value);return granted;}},
    scripting:{
      getRegisteredContentScripts:async({ids})=>ids.flatMap(id=>scripts.has(id)?[scripts.get(id)]:[]),
      registerContentScripts:async values=>{for(const script of values){assert(!scripts.has(script.id),'concurrent recovery must not duplicate registration');scripts.set(script.id,script);registrations.push(script);}},
    },
    runtime:{onMessage:{addListener(){}},onInstalled:{addListener:fn=>events.installed=fn},onStartup:{addListener:fn=>events.startup=fn}},
  };
  vm.runInNewContext(production?source.replace('const ALLOW_CUSTOM_ORIGIN = true;','const ALLOW_CUSTOM_ORIGIN = false;'):source,{chrome,importScripts(){},URL,console});
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  await flush();
  return {events,scripts,registrations,permissionRequests,flush};
}

async function restoresMissingRegistrationAndSurvivesReload(){
  const state=await fixture();
  assert.equal(state.registrations.length,1,'worker startup must restore a saved test site without another Save click');
  const script=state.registrations[0];
  assert.deepEqual(Array.from(script.matches),['http://192.168.1.5:28081/jxai/manager*']);
  assert.deepEqual(Array.from(script.js),['content-script.js']);
  assert.equal(script.persistAcrossSessions,true);
  assert.equal(script.runAt,'document_start');
  state.events.startup();state.events.installed();
  await state.flush();
  assert.equal(state.registrations.length,1,'existing registrations must be preserved');
  state.scripts.clear();
  state.events.installed();state.events.startup();
  await state.flush();
  assert.equal(state.registrations.length,2,'reload must recover lost registration once');
}

async function respectsPermissionAndProductionBoundaries(){
  for(const options of [{granted:false},{origin:''},{origin:'file:///tmp/project'},{origin:'https://example.com/other'},{origin:'https://user:secret@example.com'},{production:true}]){
    const state=await fixture(options);
    assert.equal(state.registrations.length,0,JSON.stringify(options));
  }
}

Promise.all([restoresMissingRegistrationAndSurvivesReload(),respectsPermissionAndProductionBoundaries()])
  .then(()=>console.log('PASS extension registration recovery and permission boundaries'))
  .catch(error=>{console.error(error);process.exitCode=1;});
