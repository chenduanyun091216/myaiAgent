const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');

const optionsSource=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-extension/options.js'),'utf8');
const optionsPage=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-extension/options.html'),'utf8');
const contentScriptSource=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-extension/content-script.js'),'utf8');

function createOptions(grant=true,initialSettings={},source=optionsSource,openTabs=[]){
  const elements=new Map();
  for(const id of ['site-form','site-url','save-site','reset-site','status','fixed-address']){
    elements.set(id,{value:'',textContent:'',dataset:{},disabled:false,hidden:id==='site-form'||id==='fixed-address',handlers:{},addEventListener(name,handler){this.handlers[name]=handler;},click(){return this.handlers.click?.({preventDefault(){}});}});
  }
  const settings={...initialSettings};
  const requests=[];
  const removedPermissions=[];
  const scripts=new Map();
  const injections=[];
  const chrome={
    storage:{local:{
      get:async keys=>Object.fromEntries(keys.filter(key=>key in settings).map(key=>[key,settings[key]])),
      set:async values=>Object.assign(settings,values),
      remove:async keys=>keys.forEach(key=>delete settings[key]),
    }},
    permissions:{
      request:async value=>{requests.push(value);return grant;},
      remove:async value=>{removedPermissions.push(value);return true;},
    },
    scripting:{
      getRegisteredContentScripts:async filter=>[...scripts.values()].filter(item=>!filter?.ids||filter.ids.includes(item.id)),
      registerContentScripts:async values=>values.forEach(item=>scripts.set(item.id,item)),
      unregisterContentScripts:async filter=>filter.ids.forEach(id=>scripts.delete(id)),
      executeScript:async injection=>{injections.push(injection);return [{result:true}];},
    },
    tabs:{query:async filter=>{
      const pattern=filter.url?.[0]||'';
      const origin=pattern.split('/jxai/manager')[0];
      return openTabs.filter(tab=>tab.url.startsWith(`${origin}/jxai/manager`));
    }},
  };
  const context=vm.createContext({document:{getElementById:id=>elements.get(id)},chrome,URL,Math,String,Object});
  vm.runInContext(source,context);
  return {elements,settings,requests,removedPermissions,scripts,injections};
}

async function flushOptionsLoad(){await new Promise(resolve=>setImmediate(resolve));}

async function configuresAndClearsChangingTestOrigins(){
  const openTabs=[
    {id:7,url:'http://10.20.30.40:28081/jxai/manager?view=agent-studio'},
    {id:8,url:'http://10.20.30.99:28081/jxai/manager?view=agent-studio'},
  ];
  const fixture=createOptions(true,{},optionsSource,openTabs);
  await flushOptionsLoad();
  const form=fixture.elements.get('site-form');
  const input=fixture.elements.get('site-url');
  const status=fixture.elements.get('status');

  input.value='http://10.20.30.40:28081/other';
  await form.handlers.submit({preventDefault(){}});
  assert.match(status.textContent,/路径应|指向 \/jxai\/manager/);
  assert.equal(fixture.requests.length,0,'invalid paths must not request site access');

  input.value='http://10.20.30.40:28081/jxai/manager?view=agent-studio';
  await form.handlers.submit({preventDefault(){}});
  assert.deepEqual(fixture.requests,[{origins:['http://10.20.30.40:28081/*']}]);
  assert.equal(fixture.settings.customAppOrigin,'http://10.20.30.40:28081');
  assert.equal(fixture.scripts.size,1);
  const script=[...fixture.scripts.values()][0];
  assert.deepEqual(script.matches,['http://10.20.30.40:28081/jxai/manager*']);
  assert.deepEqual(script.js,['content-script.js']);
  assert.equal(script.persistAcrossSessions,true);
  assert.deepEqual(fixture.injections,[],'saving an address must not inject into a page that may hold an invalidated extension context');
  assert.match(status.textContent,/请刷新测试环境的 Agent Studio 页面/);

  input.value='http://10.20.30.41:28081/jxai/manager';
  openTabs.push({id:9,url:'http://10.20.30.41:28081/jxai/manager?view=agent-studio'});
  await form.handlers.submit({preventDefault(){}});
  assert.equal(fixture.settings.customAppOrigin,'http://10.20.30.41:28081');
  assert.equal(fixture.scripts.size,1,'changing test IP should replace the previous registered site');
  assert.deepEqual([...fixture.scripts.values()][0].matches,['http://10.20.30.41:28081/jxai/manager*']);
  assert.deepEqual(fixture.injections,[],'new origin takes effect after a fresh page load');
  assert.match(status.textContent,/请刷新测试环境的 Agent Studio 页面/);
  assert.deepEqual(fixture.removedPermissions,[{origins:['http://10.20.30.40:28081/*']}]);

  await fixture.elements.get('reset-site').click();
  assert.equal(fixture.settings.customAppOrigin,undefined);
  assert.equal(fixture.settings.customScriptId,undefined);
  assert.equal(fixture.scripts.size,0);
  assert.deepEqual(fixture.removedPermissions,[
    {origins:['http://10.20.30.40:28081/*']},
    {origins:['http://10.20.30.41:28081/*']},
  ]);
  assert.match(status.textContent,/恢复生产默认地址/);
}

async function savesAddressWhenNoMatchingPageIsOpen(){
  const fixture=createOptions(true,{},optionsSource,[]);
  await flushOptionsLoad();
  fixture.elements.get('site-url').value='http://10.20.30.40:28081/jxai/manager';
  await fixture.elements.get('site-form').handlers.submit({preventDefault(){}});
  assert.equal(fixture.injections.length,0);
  assert.match(fixture.elements.get('status').textContent,/刷新测试环境的 Agent Studio 页面/);
}

async function deniedSitePermissionDoesNotChangeConfig(){
  const fixture=createOptions(false,{customAppOrigin:'http://10.20.30.50:28081',customScriptId:'existing'});
  await flushOptionsLoad();
  fixture.elements.get('site-url').value='http://10.20.30.40:28081/jxai/manager';
  await fixture.elements.get('site-form').handlers.submit({preventDefault(){}});
  assert.equal(fixture.settings.customAppOrigin,'http://10.20.30.50:28081');
  assert.equal(fixture.scripts.size,0);
  assert.match(fixture.elements.get('status').textContent,/没有更改/);
}

async function productionOptionsCannotChangeTheAddress(){
  const source=optionsSource.replace('const ALLOW_CUSTOM_ORIGIN = true;','const ALLOW_CUSTOM_ORIGIN = false;');
  assert.notEqual(source,optionsSource,'production package must disable custom origins');
  const fixture=createOptions(true,{},source);
  await flushOptionsLoad();
  assert.equal(fixture.elements.get('site-form').hidden,true);
  assert.equal(fixture.elements.get('fixed-address').hidden,false);
  fixture.elements.get('site-url').value='http://10.20.30.40:28081/jxai/manager';
  await fixture.elements.get('site-form').handlers.submit({preventDefault(){}});
  await fixture.elements.get('reset-site').click();
  assert.equal(fixture.requests.length,0);
  assert.equal(fixture.settings.customAppOrigin,undefined);
  assert.match(fixture.elements.get('status').textContent,/生产版地址固定/);
}

function saveButtonUsesLightPrimaryColor(){
  assert(optionsPage.includes('button.primary { border-color:#b8ddd5; color:#116f69; background:#e0f2ee; box-shadow:0 3px 10px #147a7812; }'));
}

function optionsRequireReloadInsteadOfInjectingIntoOpenTabs(){
  assert(!optionsSource.includes('injectIntoOpenTabs'));
  assert(optionsSource.includes('请刷新测试环境的 Agent Studio 页面后使用'));
}

function staleContentScriptReportsRefreshInsteadOfThrowing(){
  const listeners=new Map();
  const posted=[];
  const window={
    addEventListener:(type,handler)=>listeners.set(type,handler),
    postMessage:(message,origin)=>posted.push({message,origin}),
  };
  const chrome={runtime:{
    lastError:null,
    sendMessage(){throw new Error('Extension context invalidated.');},
    onMessage:{addListener(){}},
  }};
  vm.runInNewContext(contentScriptSource,{window,chrome,location:{origin:'http://10.20.30.40:28081'}});
  listeners.get('message')({
    source:window,
    origin:'http://10.20.30.40:28081',
    data:{channel:'jxai-agent-studio-local-files',type:'request',requestId:'request-1',operation:'ping'},
  });
  const response=posted.find(item=>item.message.type==='response')?.message;
  assert.equal(response?.ok,false);
  assert.match(response?.error?.message||'',/刷新 Agent Studio 页面/);
}

Promise.all([configuresAndClearsChangingTestOrigins(),savesAddressWhenNoMatchingPageIsOpen(),deniedSitePermissionDoesNotChangeConfig(),productionOptionsCannotChangeTheAddress(),saveButtonUsesLightPrimaryColor(),optionsRequireReloadInsteadOfInjectingIntoOpenTabs()])
  .then(()=>staleContentScriptReportsRefreshInsteadOfThrowing())
  .then(()=>console.log('PASS Agent Studio extension site settings and optional permission flow'))
  .catch(error=>{console.error(error);process.exitCode=1;});
