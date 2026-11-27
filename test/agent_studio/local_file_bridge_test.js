const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');
const {webcrypto}=require('crypto');

const root='/jxai/manager/assets/manager/agent-studio';
const bridgeSource=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-bridge.js'),'utf8');
const agentStudioSource=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const directoryScript=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/local-file-extension/directory.js'),'utf8');
const template=fs.readFileSync(path.join(__dirname,'../../templates/manager/agent-studio.html'),'utf8');
const managerIndex=fs.readFileSync(path.join(__dirname,'../../templates/manager/index.html'),'utf8');
const extensionRoot=path.join(__dirname,'../../static/manager/agent-studio/local-file-extension');
const manifest=JSON.parse(fs.readFileSync(path.join(extensionRoot,'manifest.json'),'utf8'));

async function bridgeHandleUsesExtensionRpc(){
  const listeners=[];
  const files=new Map([['README.md',{bytes:Buffer.from('local source'),lastModified:12}]]);
  const calls=[];
  const window={
    addEventListener:(name,listener)=>{if(name==='message')listeners.push(listener);},
    postMessage(message,origin){
      assert.equal(origin,'http://25.60.243.179:18080');
      calls.push(message);
      const reply=(response,type='response')=>listeners.forEach(listener=>listener({source:window,origin,data:{channel:'jxai-agent-studio-local-files',type,requestId:message.requestId,...response}}));
      setTimeout(()=>{
        if(message.operation==='ping')reply({ok:true,data:{available:true}});
        else if(message.operation==='get-binding')reply({ok:true,data:{bound:true,name:'demo-project',permission:'granted'}});
        else if(message.operation==='fingerprints-read')reply({ok:true,data:{cached:true,checkedAt:123,files:[{path:'README.md',hash:'a'.repeat(64),size:12,modified:12}]}});
        else if(message.operation==='fingerprints-write')reply({ok:true,data:{cached:true,count:message.payload.files.length}});
        else if(message.operation==='list')reply({ok:true,data:{entries:[{name:'README.md',kind:'file',size:12,lastModified:12}]}});
        else if(message.operation==='stat'){
          const file=files.get(message.payload.path);
          if(file)reply({ok:true,data:{kind:'file',name:path.basename(message.payload.path),size:file.bytes.length,lastModified:file.lastModified}});
          else reply({ok:false,error:{name:'NotFoundError',message:'missing'}});
        }else if(message.operation==='read'){
          const file=files.get(message.payload.path);
          reply({ok:true,data:{contentBase64:file.bytes.toString('base64'),sha256:'local-hash'}});
        }else if(message.operation==='write'){
          calls.push({write:message.payload});
          files.set(message.payload.path,{bytes:Buffer.from(message.payload.contentBase64,'base64'),lastModified:13});
          reply({ok:true,data:{sha256:'written-hash'}});
        }else if(message.operation==='mkdir'||message.operation==='remove')reply({ok:true,data:{created:true,removed:true}});
        else if(message.operation==='select-directory'){
          reply({},'pending');
          setTimeout(()=>reply({ok:true,data:{name:'picked-project',bindingId:message.payload.pendingId}},'response'),5);
        }else reply({ok:false,error:{message:`unexpected ${message.operation}`}});
      },0);
    },
  };
  const context=vm.createContext({
    window,location:{origin:'http://25.60.243.179:18080'},crypto:{getRandomValues(bytes){bytes.fill(7);return bytes;}},
    Uint8Array,ArrayBuffer,TextDecoder,Blob,Date,Map,Promise,Error,TypeError,
    setTimeout,clearTimeout,btoa,atob,
  });
  vm.runInContext(bridgeSource,context);
  const bridge=context.window.AgentStudioLocalFileBridge;
  assert.equal(await bridge.available(),true);
  const rootHandle=await bridge.getBinding(9,'alice');
  assert.equal(rootHandle.name,'demo-project');
  const fingerprintCache=await bridge.getFingerprintCache(9,'alice');
  assert.equal(fingerprintCache.cached,true);
  assert.equal(fingerprintCache.files[0].path,'README.md');
  await bridge.saveFingerprintCache(9,'alice',fingerprintCache.files,fingerprintCache.checkedAt);
  const entries=[];
  for await(const [name,handle] of rootHandle.entries())entries.push({name,handle});
  assert.equal(entries.length,1);
  const file=await entries[0].handle.getFile();
  assert.equal(await file.text(),'local source');
  const target=await rootHandle.getFileHandle('new.txt',{create:true});
  const writer=await target.createWritable({expectedHash:''});
  await writer.write(new TextEncoder().encode('new content'));
  await writer.close();
  assert.equal(calls.find(item=>item.write)?.write.expectedHash,'');
  assert.equal(files.get('new.txt').bytes.toString(),'new content');
  const picked=await bridge.selectDirectory('a'.repeat(32),'alice');
  assert.equal(picked.bridgePending,true);
  assert.equal(picked.name,'picked-project');
  assert.equal(calls.find(item=>item.operation==='select-directory').payload.userKey,'alice');
  assert.equal(calls.filter(item=>item.operation==='read').length,1);
  assert.equal(calls.filter(item=>item.operation==='fingerprints-read').length,1);
  assert.equal(calls.filter(item=>item.operation==='fingerprints-write').length,1);
  assert.equal(calls.find(item=>item.operation==='fingerprints-write').payload.checkedAt,123);
}

async function extensionReadyEventRetriesCachedUnavailableProbe(){
  const listeners=[];
  let extensionAvailable=false;
  let pingCount=0;
  const window={
    addEventListener:(name,listener)=>{if(name==='message')listeners.push(listener);},
    postMessage(message,origin){
      assert.equal(origin,'http://25.60.243.179:18080');
      if(message.type!=='request')return;
      if(message.operation==='ping')pingCount++;
      setTimeout(()=>listeners.forEach(listener=>listener({
        source:window,origin,data:{channel:'jxai-agent-studio-local-files',type:'response',requestId:message.requestId,
          ...(extensionAvailable?{ok:true,data:{available:true}}:{ok:false,error:{code:'EXTENSION_CONTEXT_INVALIDATED',message:'请刷新 Agent Studio 页面后重试。'}})},
      })),0);
    },
  };
  const context=vm.createContext({
    window,location:{origin:'http://25.60.243.179:18080'},crypto:{getRandomValues(bytes){bytes.fill(3);return bytes;}},
    Uint8Array,ArrayBuffer,Date,Map,Promise,Error,setTimeout,clearTimeout,
  });
  vm.runInContext(bridgeSource,context);
  const bridge=context.window.AgentStudioLocalFileBridge;
  assert.equal(await bridge.available(),false);
  assert.equal(bridge.getLastError().code,'EXTENSION_CONTEXT_INVALIDATED','probe must preserve the actual extension failure');
  extensionAvailable=true;
  listeners.forEach(listener=>listener({source:window,origin:'http://25.60.243.179:18080',data:{channel:'jxai-agent-studio-local-files',type:'ready'}}));
  assert.equal(await bridge.available(),true);
  assert.equal(pingCount,2,'the ready signal must clear the cached unavailable result');
  assert.equal(bridge.getLastError(),null,'successful recovery must clear the old failure');
  extensionAvailable=false;
  assert.equal(await bridge.available(),true,'normal probes may use the success cache');
  assert.equal(await bridge.available({force:true}),false,'entering work mode must bypass stale success cache');
  extensionAvailable=true;
  assert.equal(await bridge.available({force:true}),true,'manual retry must bypass the failure cache');
}

async function coldWorkerCanRespondAfterTheOldProbeDeadline(){
  let listener;
  const window={
    addEventListener:(name,fn)=>{listener=fn;},
    postMessage(message,origin){
      setTimeout(()=>listener({source:window,origin,data:{
        channel:message.channel,type:'response',requestId:message.requestId,ok:true,data:{available:true},
      }}),1200);
    },
  };
  vm.runInNewContext(bridgeSource,{
    window,location:{origin:'http://192.168.1.5:28081'},crypto:webcrypto,
    Uint8Array,Date,Map,Promise,Error,setTimeout,clearTimeout,
  });
  assert.equal(await window.AgentStudioLocalFileBridge.available(),true,'a 1.2 second cold start must not be reported as missing');
}

function extensionIsScopedAndPackaged(){
  assert.equal(manifest.manifest_version,3);
  assert.equal(manifest.version,'1.0.14');
  assert.deepEqual(manifest.content_scripts[0].matches,['http://25.60.243.179:18080/*']);
  assert.deepEqual(manifest.permissions,['scripting','storage']);
  assert.deepEqual(manifest.optional_host_permissions,['http://*/*','https://*/*']);
  assert.equal(manifest.options_ui.page,'options.html');
  for(const filename of ['service-worker.js','content-script.js','directory.html','directory.js','options.html','options.js','storage.js']){
    assert(fs.existsSync(path.join(extensionRoot,filename)),`${filename} must ship with the extension`);
  }
  const worker=fs.readFileSync(path.join(extensionRoot,'service-worker.js'),'utf8');
  assert(worker.includes("url.origin === APP_ORIGIN"));
  assert(worker.includes("part === '..'"));
  assert(worker.includes("case 'bind-pending'"));
  assert(worker.includes('pending.userKey !== payload.userKey'));
  assert(directoryScript.includes('encodeURIComponent(userKey)'));
  assert(fs.existsSync(path.join(extensionRoot,'../local-file-extension-testing.zip')),'testing extension archive must be generated');
  assert(fs.existsSync(path.join(extensionRoot,'../local-file-extension-production.zip')),'production extension archive must be generated');
  assert(agentStudioSource.includes('bridge.selectDirectory(pendingId,localFileBridgeUserKey())'));
  assert(agentStudioSource.includes('bridgePending'));
  assert(bridgeSource.includes("error.code = 'LOCAL_FILE_BRIDGE_UNAVAILABLE'"));
  assert(template.includes('id="agentStudioLocalBridgeInstall"'));
  assert(template.includes('local-file-bridge-install.html'));
  assert(managerIndex.includes('local-file-bridge.js?v=20261031-local-file-bridge-timeout-01-fingerprint-cache-01-close-check-time-01-extension-context-recovery-01-20261107-bridge-recovery-01'));
  assert(managerIndex.includes('agent-studio.js?v=20261031-bridge-install-guide-01'));
}

function missingBridgeUsesRecoveryMessage(){
  assert(agentStudioSource.includes('检测到浏览器桥接插件未生效，请确认已安装并激活，恢复该智能体原目录授权后再试；如需更换目录，请新建智能体。'));
}

async function newAgentCreationUploadsThroughBoundExtension(){
  const uploads=[];let committed='';
  const handle={bridgeAgentId:'9',name:'demo-project'};
  const selected={bridgePending:true,bridgeBindingId:'binding-1234567890123456',name:'demo-project'};
  const context={
    base:'/api',selectedProjectHandle:selected,el:()=>null,
    saveProjectHandle:async(agentId,value)=>{assert.equal(agentId,9);assert.equal(value,selected);committed='bound';},
    loadProjectHandle:async agentId=>{assert.equal(agentId,9);return handle;},
    collectProjectFiles:async value=>{assert.equal(value,handle);return {files:[{path:'README.md',file:{arrayBuffer:async()=>Buffer.from('initial project')}}],directories:['src'],skipped:0};},
    planManualProjectUpload:()=>({additions:[{path:'README.md',file:{arrayBuffer:async()=>Buffer.from('initial project')}}],skipped:0}),
    api:async(url,options)=>{
      if(url.endsWith('/query'))return {files:[],directories:[],deleted_files:[],deleted_directories:[]};
      if(url.endsWith('/sync')){uploads.push(JSON.parse(options.body));return {};}
      throw new Error(url);
    },
    Uint8Array,btoa:value=>Buffer.from(value,'binary').toString('base64'),
  };
  const extract=name=>{
    const match=agentStudioSource.match(new RegExp(`  (?:async )?function ${name}\\([\\s\\S]*?\\n  \\}`));
    assert(match,`${name} must exist`);return match[0];
  };
  vm.runInNewContext(`${extract('uploadSelectedProject')}\nglobalThis.run=uploadSelectedProject;`,context);
  const result=await context.run(9,[],selected);
  assert.equal(committed,'bound');
  assert.deepEqual(uploads[0].directories,[{path:'src',expected:false,exists:true}]);
  assert.equal(uploads[1].changes[0].path,'README.md');
  assert.equal(Buffer.from(uploads[1].changes[0].content_base64,'base64').toString(),'initial project');
  assert.deepEqual(JSON.parse(JSON.stringify(result)),{uploaded:1,skipped:0});
}

async function httpPageUsesExtensionHashWithoutWebCryptoSubtle(){
  const match=agentStudioSource.match(/  async function hashFileBytes\([\s\S]*?\n  \}/);
  assert(match,'hashFileBytes must exist');
  const context=vm.createContext({crypto:{},Uint8Array,Error});
  vm.runInContext(`${match[0]}\nglobalThis.run=hashFileBytes;`,context);
  assert.equal(await context.run(new Uint8Array([1,2,3]),{__localBridgeHash:'extension-sha256'}),'extension-sha256');
  await assert.rejects(context.run(new Uint8Array([1,2,3]),{}),/本地文件扩展已连接/);
}

class MemoryFileHandle{
  constructor(name,bytes=Buffer.alloc(0)){this.kind='file';this.name=name;this.bytes=Buffer.from(bytes);this.lastModified=12;}
  async getFile(){const bytes=Buffer.from(this.bytes);return {name:this.name,size:bytes.length,lastModified:this.lastModified,arrayBuffer:async()=>bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)};}
  async createWritable(){let value=Buffer.alloc(0);return {write:async bytes=>{value=Buffer.from(bytes);},close:async()=>{this.bytes=value;this.lastModified++;},abort:async()=>{}};}
}

class MemoryDirectoryHandle{
  constructor(name=''){this.kind='directory';this.name=name;this.children=new Map();}
  async queryPermission(){return 'granted';}
  async requestPermission(){return 'granted';}
  async getDirectoryHandle(name,{create=false}={}){
    const current=this.children.get(name);
    if(current){if(current.kind!=='directory')throw Object.assign(new Error('wrong type'),{name:'TypeMismatchError'});return current;}
    if(!create)throw Object.assign(new Error('missing'),{name:'NotFoundError'});
    const directory=new MemoryDirectoryHandle(name);this.children.set(name,directory);return directory;
  }
  async getFileHandle(name,{create=false}={}){
    const current=this.children.get(name);
    if(current){if(current.kind!=='file')throw Object.assign(new Error('wrong type'),{name:'TypeMismatchError'});return current;}
    if(!create)throw Object.assign(new Error('missing'),{name:'NotFoundError'});
    const file=new MemoryFileHandle(name);this.children.set(name,file);return file;
  }
  async removeEntry(name,{recursive=false}={}){
    const current=this.children.get(name);if(!current)throw Object.assign(new Error('missing'),{name:'NotFoundError'});
    if(current.kind==='directory'&&current.children.size&&!recursive)throw Object.assign(new Error('not empty'),{name:'InvalidModificationError'});
    this.children.delete(name);
  }
  async *entries(){for(const entry of this.children)yield entry;}
}

async function workerEnforcesBindingPathsAndWritePreconditions(){
  const rootHandle=new MemoryDirectoryHandle('demo-project');
  rootHandle.children.set('README.md',new MemoryFileHandle('README.md','original'));
  const records=new Map([['agent:alice:12',{handle:rootHandle,name:'demo-project'}],['fingerprints:agent:alice:12',[{path:'README.md',hash:'a'.repeat(64),size:8,modified:1}]],['fingerprints:agent:alice:13',[{path:'old.txt',hash:'b'.repeat(64),size:3,modified:1}]],['pending:pending-key-12345678',{handle:new MemoryDirectoryHandle('new-project'),name:'new-project',userKey:'alice'}]]);
  const extensionSettings={customAppOrigin:'http://10.20.30.40:28081'};
  let customPermissionGranted=true;
  const tabEvents=[];
  let listener;
  const chrome={
    runtime:{
      onMessage:{addListener:fn=>{listener=fn;}},
      onInstalled:{addListener(){}},onStartup:{addListener(){}},
      getURL:name=>`chrome-extension://test/${name}`,
    },
    storage:{local:{get:async key=>({[key]:extensionSettings[key]})}},
    permissions:{contains:async()=>customPermissionGranted},
    tabs:{
      create:async options=>{tabEvents.push({type:'create',...options});return {id:44};},
      sendMessage:async(tabId,message)=>{tabEvents.push({type:'message',tabId,message});},
      remove:async tabId=>{tabEvents.push({type:'remove',tabId});},
    },
  };
  const context=vm.createContext({
    chrome,crypto:webcrypto,URL,Uint8Array,ArrayBuffer,Error,Promise,Map,Set,Number,String,Boolean,RegExp,JSON,
    btoa,atob,importScripts(){},JxaiLocalFileStorage:{read:async key=>records.get(key)||null,write:async(key,value)=>records.set(key,value),remove:async key=>records.delete(key),cleanupStalePending:async()=>{}},
  });
  vm.runInContext(fs.readFileSync(path.join(extensionRoot,'service-worker.js'),'utf8'),context);
  const send=(message,sender={url:'http://25.60.243.179:18080/jxai/manager?view=agent-studio',tab:{id:7}})=>new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(new Error(`worker timeout: ${message.operation}`)),1000);
    const result=listener(message,sender,value=>{clearTimeout(timeout);resolve(value);});
    if(result!==true)clearTimeout(timeout);
  });
  const bound=await send({source:'agent-studio-page',operation:'bind-pending',requestId:'req',payload:{agentId:13,pendingId:'pending-key-12345678',userKey:'alice'}});
  assert.equal(bound.ok,true);
  assert.equal(records.get('agent:alice:13').name,'new-project');
  assert.equal(records.has('fingerprints:agent:alice:13'),false,'a new agent binding starts without a previous directory fingerprint cache');
  assert.equal(records.has('pending:pending-key-12345678'),false);
  records.set('pending:pending-key-87654322',{handle:new MemoryDirectoryHandle('other-project'),name:'other-project',userKey:'alice'});
  const rebinding=await send({source:'agent-studio-page',operation:'bind-pending',requestId:'req',payload:{agentId:13,pendingId:'pending-key-87654322',userKey:'alice'}});
  assert.equal(rebinding.error.code,'BINDING_IMMUTABLE');
  assert.equal(records.get('agent:alice:13').name,'new-project');
  records.set('pending:pending-key-87654321',{handle:new MemoryDirectoryHandle('private-project'),name:'private-project',userKey:'alice'});
  const crossUserBind=await send({source:'agent-studio-page',operation:'bind-pending',requestId:'req',payload:{agentId:14,pendingId:'pending-key-87654321',userKey:'bob'}});
  assert.equal(crossUserBind.error.code,'USER_MISMATCH');
  const selection=await send({source:'agent-studio-page',operation:'select-directory',requestId:'select-req',payload:{pendingId:'b'.repeat(32),userKey:'alice'}});
  assert.equal(selection.pending,true);
  assert(new URL(tabEvents.find(item=>item.type==='create').url).searchParams.get('userKey'),'alice');
  let activeMetadataReads=0,maxMetadataReads=0;
  for(let index=0;index<40;index++){
    const file=new MemoryFileHandle(`file-${index}.txt`,'content');
    file.getFile=async()=>{
      activeMetadataReads++;maxMetadataReads=Math.max(maxMetadataReads,activeMetadataReads);
      await new Promise(resolve=>setTimeout(resolve,2));
      activeMetadataReads--;
      return {name:file.name,size:file.bytes.length,lastModified:file.lastModified};
    };
    rootHandle.children.set(file.name,file);
  }
  const list=await send({source:'agent-studio-page',operation:'list',requestId:'req',payload:{agentId:12,userKey:'alice',path:''}});
  assert.equal(list.data.entries.length,41);
  assert(list.data.entries.some(entry=>entry.name==='README.md'));
  assert(maxMetadataReads>1,'directory metadata should be fetched concurrently');
  assert(maxMetadataReads<=32,'directory metadata concurrency should remain bounded');
  const fingerprints=await send({source:'agent-studio-page',operation:'fingerprints-read',requestId:'req',payload:{agentId:12,userKey:'alice'}});
  assert.equal(fingerprints.data.cached,true);
  assert.equal(fingerprints.data.files[0].path,'README.md');
  assert.equal(fingerprints.data.checkedAt,0,'legacy array caches remain readable and trigger an initial full validation');
  const savedFingerprints=await send({source:'agent-studio-page',operation:'fingerprints-write',requestId:'req',payload:{agentId:12,userKey:'alice',files:[{path:'src/app.js',hash:'c'.repeat(64),size:5,modified:2}],checkedAt:123}});
  assert.equal(savedFingerprints.data.count,1);
  assert.equal(records.get('fingerprints:agent:alice:12').files[0].path,'src/app.js');
  assert.equal(records.get('fingerprints:agent:alice:12').checkedAt,123);
  const invalidFingerprints=await send({source:'agent-studio-page',operation:'fingerprints-write',requestId:'req',payload:{agentId:12,userKey:'alice',files:[{path:'../outside',hash:'c'.repeat(64),size:5,modified:2}]}});
  assert.equal(invalidFingerprints.error.name,'SecurityError');
  const otherUser=await send({source:'agent-studio-page',operation:'list',requestId:'req',payload:{agentId:12,userKey:'bob',path:''}});
  assert.equal(otherUser.error.code,'NOT_BOUND');
  const originalHash=await webcrypto.subtle.digest('SHA-256',Buffer.from('original'));
  const expected=[...new Uint8Array(originalHash)].map(value=>value.toString(16).padStart(2,'0')).join('');
  const conflict=await send({source:'agent-studio-page',operation:'write',requestId:'req',payload:{agentId:12,userKey:'alice',path:'README.md',contentBase64:Buffer.from('overwritten').toString('base64'),expectedHash:'wrong'}});
  assert.equal(conflict.error.code,'LOCAL_VERSION_CHANGED');
  assert.equal(rootHandle.children.get('README.md').bytes.toString(),'original');
  const written=await send({source:'agent-studio-page',operation:'write',requestId:'req',payload:{agentId:12,userKey:'alice',path:'README.md',contentBase64:Buffer.from('updated').toString('base64'),expectedHash:expected}});
  assert.equal(written.ok,true);
  assert.equal(rootHandle.children.get('README.md').bytes.toString(),'updated');
  const traversal=await send({source:'agent-studio-page',operation:'read',requestId:'req',payload:{agentId:12,userKey:'alice',path:'../outside'}});
  assert.equal(traversal.error.name,'SecurityError');
  const unsafeWrite=await send({source:'agent-studio-page',operation:'write',requestId:'req',payload:{agentId:12,userKey:'alice',path:'README.md',contentBase64:'eA=='}});
  assert.equal(unsafeWrite.error.code,'WRITE_PRECONDITION_REQUIRED');
  const unsafeDelete=await send({source:'agent-studio-page',operation:'remove',requestId:'req',payload:{agentId:12,userKey:'alice',path:'README.md'}});
  assert.equal(unsafeDelete.error.code,'DELETE_PRECONDITION_REQUIRED');
  const denied=await send({source:'agent-studio-page',operation:'ping',requestId:'req'},{url:'http://25.60.243.179:18081/jxai/manager',tab:{id:7}});
  assert.equal(denied.error.code,'ORIGIN_NOT_ALLOWED');
  const customOrigin=await send({source:'agent-studio-page',operation:'ping',requestId:'req'},{url:'http://10.20.30.40:28081/jxai/manager',tab:{id:8}});
  assert.equal(customOrigin.ok,true,'the configured test site should be accepted');
  const customWrongPath=await send({source:'agent-studio-page',operation:'ping',requestId:'req'},{url:'http://10.20.30.40:28081/other',tab:{id:8}});
  assert.equal(customWrongPath.error.code,'ORIGIN_NOT_ALLOWED','custom site access must remain limited to Agent Studio pages');
  customPermissionGranted=false;
  const revokedCustomOrigin=await send({source:'agent-studio-page',operation:'ping',requestId:'req'},{url:'http://10.20.30.40:28081/jxai/manager',tab:{id:8}});
  assert.equal(revokedCustomOrigin.error.code,'ORIGIN_NOT_ALLOWED','revoked browser site permission must stop bridge requests');
  const unbound=await send({source:'agent-studio-page',operation:'unbind',requestId:'req',payload:{agentId:12,userKey:'alice'}});
  assert.equal(unbound.ok,true);
  assert.equal(records.has('fingerprints:agent:alice:12'),false,'unbinding clears cached fingerprints');
}

Promise.all([coldWorkerCanRespondAfterTheOldProbeDeadline(),bridgeHandleUsesExtensionRpc(),extensionReadyEventRetriesCachedUnavailableProbe(),workerEnforcesBindingPathsAndWritePreconditions(),newAgentCreationUploadsThroughBoundExtension(),httpPageUsesExtensionHashWithoutWebCryptoSubtle(),Promise.resolve().then(extensionIsScopedAndPackaged),Promise.resolve().then(missingBridgeUsesRecoveryMessage)])
  .then(()=>console.log('PASS Agent Studio local extension bridge: permission binding, file read/write RPC, origin/path allowlist'))
  .catch(error=>{console.error(error);process.exitCode=1;});
