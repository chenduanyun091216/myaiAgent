/* Browser file-handle contract tests; no user directories or network. */
const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');
const {webcrypto,createHash}=require('crypto');
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
let clock=0;
class Directory {
  kind='directory';items=new Map();removed=false;
  async *entries(){if(this.removed)throw Object.assign(new Error('missing'),{name:'NotFoundError'});yield* this.items.entries();}
  async queryPermission(){return 'granted';}
  async getDirectoryHandle(name,{create=false}={}){
    if(!this.items.has(name)&&create)this.items.set(name,new Directory());
    const value=this.items.get(name);if(!value||value.kind!=='directory')throw Object.assign(new Error('missing'),{name:'NotFoundError'});return value;
  }
  async getFileHandle(name,{create=false}={}){
    if(!this.items.has(name)&&create)this.items.set(name,new Handle(name,''));
    const value=this.items.get(name);if(!value||value.kind!=='file')throw Object.assign(new Error('missing'),{name:'NotFoundError'});return value;
  }
  async removeEntry(name,{recursive=false}={}){const item=this.items.get(name);if(item?.kind==='directory'&&item.items.size&&!recursive)throw Object.assign(new Error('not empty'),{name:'InvalidModificationError'});this.items.delete(name);}
}
class Handle {
  kind='file';
  constructor(name,content){this.name=name;this.set(content);}
  set(content){this.file=new File([content],this.name,{lastModified:++clock});}
  async getFile(){return this.file;}
  async createWritable(){let payload;return {write:async data=>{payload=data;},close:async()=>this.set(payload),abort:async()=>{}};}
}
const script=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const template=fs.readFileSync(path.join(__dirname,'../../templates/manager/agent-studio.html'),'utf8');
const studioCss=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.css'),'utf8');
const sync=script.slice(script.indexOf('  async function scanWorkProject('),script.indexOf('  function renderWorkspaceFiles('));
const scanOnly=script.slice(script.indexOf('  async function scanWorkProject('),script.indexOf('  function syncWorkProject('));
const handles=script.slice(script.indexOf('  async function getLocalFileHandle('),script.indexOf('  async function keepWorkspaceFile('));
const bytes=script.match(/  function workspaceFileBytes\(file\) \{[\s\S]*?\n  \}/)[0];
const hashFileBytes=script.match(/  async function hashFileBytes\(buffer,file=null\) \{[\s\S]*?\n  \}/)[0];
async function scenario(structure=false){
  const root=new Directory(),remote=new Map();let revision=1,closed=false,deny=false,remoteClosed=false;
  const directories=new Map(),deleted=new Map(),deletedDirectories=new Set();
  const put=(path,content,base=content)=>{remoteClosed=false;remote.set(path,{content:Buffer.from(content),base:base===null?'':hash(Buffer.from(base))});const parts=path.split('/');for(let index=1;index<parts.length;index++){const dir=parts.slice(0,index).join('/');if(!directories.has(dir))directories.set(dir,base!==null);}};
  const state=()=>({revision:String(revision),closed:remoteClosed,files:[...remote].map(([path,file])=>({path,content_sha256:hash(file.content),base_sha256:file.base,size_bytes:file.content.length})),...(structure?{directories:[...directories].map(([path,base_exists])=>({path,base_exists})),deleted_files:[...deleted].map(([path,base_sha256])=>({path,base_sha256})),deleted_directories:[...deletedDirectories]}:{})});
  const dialog={open:true,close(){this.open=false;}};
  const context=vm.createContext({
    window:{},Map,Set,Date,TextDecoder,TextEncoder,Uint8Array,File,crypto:webcrypto,atob,btoa,
    workAgent:{id:1},workServerOnly:false,workFiles:[],workDirectoryState:null,workSyncPromise:null,workManualUploadPromise:null,workDownloadAllPromise:null,workSyncTimer:null,workClosing:false,workIsSending:false,workHistoryBusy:false,
    workLocalCache:new Map(),workSyncBaseline:new Map(),workSyncConflicts:new Map(),workLastFullScan:0,workServerRevision:'',workWorkspaceProgress:null,updateWorkspaceProgress(){},beginWorkspaceProgress(){return null;},finishWorkspaceProgress(){},base:'/api',document:{hidden:false},
    setInterval:()=>1,clearInterval(){},el:()=>dialog,setWorkspaceStatus(){},renderWorkspaceFiles(){},alerts:[],uiAlert:async message=>context.alerts.push(message),uiConfirm:async()=>true,
    ignoredProjectPath:path=>path.startsWith('.git/'),loadProjectHandle:async()=>deny?null:root,
    api:async(url,options)=>{
      const body=JSON.parse(options.body);
      if(url.endsWith('/query'))return state();
      if(url.endsWith('/read')){
        const file=remote.get(body.path);return {file:{path:body.path,content:file.content.toString(),content_sha256:hash(file.content),base_sha256:file.base}};
      }
      if(url.endsWith('/sync')){
        for(const item of body.changes){
          if(item.ack_deleted){assert.equal(deleted.get(item.path),item.expected);deleted.delete(item.path);continue;}
          const file=remote.get(item.path);assert.equal(file?hash(file.content):'',item.expected);
          if(item.deleted)remote.delete(item.path);
          else if(item.ack)file.base=hash(file.content);
          else put(item.path,Buffer.from(item.content_base64,'base64'));
        }
        for(const item of body.directories||[]){
          assert.equal(directories.has(item.path),item.expected);
          if(item.exists)directories.set(item.path,true);
          else {assert(![...remote.keys(),...directories.keys()].some(path=>path.startsWith(item.path+'/')));directories.delete(item.path);deletedDirectories.delete(item.path);}
        }
        revision++;return state();
      }
      if(url.endsWith('/close')){assert.equal(body.revision,String(revision));remoteClosed=true;closed=true;revision++;return {closed:true};}
      throw new Error(url);
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/workspace-sync.js'),'utf8'),context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/workspace-files.js'),'utf8'),context);
  context.ignoredProjectPath=context.window.AgentStudioWorkspaceFiles.ignoredProjectPath;
  vm.runInContext(sync+handles+bytes,context);
  root.items.set('local.txt',new Handle('local.txt','local'));
  await context.syncWorkProject(true);
  assert.equal(remote.get('local.txt').content.toString(),'local');
  put('docs/model.txt','generated',null);
  await context.syncWorkProject(true);
  const docs=await root.getDirectoryHandle('docs');
  assert.equal(await (await (await docs.getFileHandle('model.txt')).getFile()).text(),'generated');
  assert.equal(remote.get('docs/model.txt').base,hash(Buffer.from('generated')));
  root.items.get('local.txt').set('edited');await context.syncWorkProject();
  assert.equal(remote.get('local.txt').content.toString(),'edited');
  // A server snapshot cleared by startup cleanup is restored from the bound local project.
  remote.clear();directories.clear();remoteClosed=true;revision++;
  await context.syncWorkProject();
  assert(root.items.has('local.txt'));
  assert.equal(remote.get('local.txt').content.toString(),'edited');
  root.items.delete('local.txt');await context.syncWorkProject();assert(!remote.has('local.txt'));
  put('docs/model.txt','server change','generated');
  (await docs.getFileHandle('model.txt')).set('local change');
  root.items.set('independent.txt',new Handle('independent.txt','still syncs'));
  await assert.rejects(context.syncWorkProject(true),/同步冲突/);
  assert.equal(remote.get('docs/model.txt').content.toString(),'server change');
  assert.equal(remote.get('independent.txt').content.toString(),'still syncs');
  await context.closeWorkAgent();assert(dialog.open);assert(!closed);
  context.uiConfirm=async()=>false;
  await context.resolveWorkspaceConflict('docs/model.txt','local');
  assert.equal(remote.get('docs/model.txt').content.toString(),'server change');
  context.uiConfirm=async()=>true;
  await context.resolveWorkspaceConflict('docs/model.txt','local');
  assert.equal(remote.get('docs/model.txt').content.toString(),'local change');
  put('docs/model.txt','next server','local change');
  (await docs.getFileHandle('model.txt')).set('next local');
  await assert.rejects(context.syncWorkProject(true),/同步冲突/);
  await context.resolveWorkspaceConflict('docs/model.txt','server');
  assert.equal(await (await (await docs.getFileHandle('model.txt')).getFile()).text(),'next server');
  remote.delete('docs/model.txt');revision++;
  await context.syncWorkProject();assert(!docs.items.has('model.txt'));
  if(structure){
    put('move.txt','move bytes',null);await context.syncWorkProject(true);
    remote.delete('move.txt');deleted.set('move.txt',hash(Buffer.from('move bytes')));put('archive/moved.txt','move bytes',null);
    context.workSyncBaseline.clear();
    await context.syncWorkProject(true);
    assert(!root.items.has('move.txt'));
    const archive=await root.getDirectoryHandle('archive');
    assert.equal(await (await (await archive.getFileHandle('moved.txt')).getFile()).text(),'move bytes');
    assert.equal(deleted.size,0,'deleted source must be acknowledged even after clearing browser baseline');
    directories.set('empty',false);await context.syncWorkProject(true);assert(root.items.has('empty'));
    directories.delete('empty');deletedDirectories.add('empty');directories.set('renamed-empty',false);
    await context.syncWorkProject(true);assert(!root.items.has('empty'));assert(root.items.has('renamed-empty'));
    root.items.set('local-empty',new Directory());await context.syncWorkProject(true);assert(directories.has('local-empty'));
    root.items.delete('local-empty');await context.syncWorkProject(true);assert(!directories.has('local-empty'));
    remote.delete('archive/moved.txt');deleted.set('archive/moved.txt',hash(Buffer.from('move bytes')));directories.delete('archive');deletedDirectories.add('archive');
    archive.items.set('new.txt',new Handle('new.txt','new edit'));
    await assert.rejects(context.syncWorkProject(true),/文件夹同步冲突/);assert(archive.items.has('moved.txt'));
    archive.items.delete('new.txt');archive.items.set('.env',new Handle('.env','do not delete'));
    await assert.rejects(context.syncWorkProject(true),/已保留未同步内容/);assert(archive.items.has('.env'));
    archive.items.delete('.env');await context.syncWorkProject(true);assert(!root.items.has('archive'));assert.equal(deletedDirectories.size,0);
  }
  put('preserved.txt','server workspace',null);root.removed=true;await context.closeWorkAgent();assert(!dialog.open);assert(!closed);assert.equal(context.workAgent,null);assert(context.alerts.at(-1).includes('如需更换目录，请新建工作型智能体'));assert(remote.has('preserved.txt'),'server workspace must be preserved');
  context.workAgent={id:1};context.workServerOnly=false;dialog.open=true;root.removed=false;
  deny=true;await context.closeWorkAgent();assert(!dialog.open);assert(!closed);assert.equal(context.workAgent,null);assert(context.alerts.at(-1).includes('部分文件暂未同步'));assert(remote.has('preserved.txt'),'server workspace must be preserved when local bridge is unavailable');
  context.workAgent={id:1};dialog.open=true;deny=false;await context.closeWorkAgent();assert(!dialog.open);assert(closed);assert.equal(context.workAgent,null);assert(remote.has('preserved.txt'),'normal close must retain server files');
}
async function projectBindingHydratesMissingWorkspaceContent(){
  const root=new Directory(),remoteFiles=new Map([
    ['src/nested/README.md',Buffer.from('server workspace')],
    ['keep.txt',Buffer.from('server version')],
  ]);
  root.items.set('keep.txt',new Handle('keep.txt','local version'));
  const getLocalAndHydrate=script.slice(script.indexOf('  async function getLocalFileHandle('),script.indexOf('  async function keepWorkspaceFile('));
  const readBytes=script.match(/  function workspaceFileBytes\(file\) \{[\s\S]*?\n  \}/)[0];
  const hydrate=vm.runInNewContext(`${getLocalAndHydrate}\n${readBytes}\nhydrateProjectHandleFromWorkspace`,{
    base:'/api',TextEncoder,
    api:async(url,options)=>url.endsWith('/query')?{
      directories:[{path:'src/nested',base_exists:true},{path:'src',base_exists:true}],
      files:[...remoteFiles].map(([path,content])=>({path,content_sha256:hash(content)})),
    }:{file:{content:remoteFiles.get(JSON.parse(options.body).path).toString(),is_binary:false,content_sha256:hash(remoteFiles.get(JSON.parse(options.body).path))}},
  });
  await hydrate(7,root);
  const source=await (await root.getDirectoryHandle('src')).getDirectoryHandle('nested');
  assert.equal(await (await source.getFileHandle('README.md')).getFile().then(file=>file.text()),'server workspace');
  assert.equal(await (await root.getFileHandle('keep.txt')).getFile().then(file=>file.text()),'local version');
}

async function scanReusesPersistedFingerprintsAndReadsOnlyChangedFiles(){
  const original=Buffer.from('cached'),changed=Buffer.from('updated');
  let content=original,modified=10,reads=0;
  const saved=[];
  const root={kind:'directory',bridgeAgentId:'4',async *entries(){
    yield ['local.txt',{kind:'file',async getFile(){
      const snapshot=Buffer.from(content),lastModified=modified;
      return {name:'local.txt',size:snapshot.length,lastModified,async arrayBuffer(){reads++;return Uint8Array.from(snapshot).buffer;}};
    }}];
  }};
  const context=vm.createContext({
    window:{AgentStudioLocalFileBridge:{
      getFingerprintCache:async()=>({cached:true,checkedAt:Date.now(),files:[{path:'local.txt',hash:hash(original),size:original.length,modified:10}]}),
      saveFingerprintCache:async(agentId,userKey,files,checkedAt)=>{saved.push({agentId,userKey,files,checkedAt});},
    }},
    Map,Set,Date,Number,String,TextDecoder,Uint8Array,crypto:webcrypto,
    workLocalCache:new Map(),workLastFullScan:0,workFiles:[],workDirectoryState:null,workSyncBaseline:new Map(),workWorkspaceProgress:null,updateWorkspaceProgress(){},
    ignoredProjectPath:()=>false,localFileBridgeUserKey:()=> 'alice',
  });
  vm.runInContext(hashFileBytes,context);
  vm.runInContext(script.match(/  async function restoreWorkFingerprintCache\(agent,handle\) \{[\s\S]*?\n  \}/)[0],context);
  assert.equal(await context.restoreWorkFingerprintCache({id:4},{bridgeAgentId:'4'}),true);
  vm.runInContext(scanOnly,context);
  let files=await context.scanWorkProject(root,false);
  assert.equal(reads,0,'matching persisted metadata reuses the cached hash without reading file bytes');
  assert.equal(files.get('local.txt').hash,hash(original));
  content=changed;modified=11;
  files=await context.scanWorkProject(root,false);
  assert.equal(reads,1,'a changed file is read once to compute its new hash');
  assert.equal(files.get('local.txt').hash,hash(changed));
  assert.equal(saved.length,1,'changed fingerprints are persisted by the extension');
  assert.deepEqual(JSON.parse(JSON.stringify(saved[0])),{agentId:'4',userKey:'alice',files:[{path:'local.txt',hash:hash(changed),size:changed.length,modified:11}],checkedAt:context.workLastFullScan});
}

async function closeUsesIncrementalSyncAndAccurateConfirmation(){
  const closeSource=script.slice(script.indexOf('  async function closeWorkAgent() {'),script.indexOf('  async function resolveWorkspaceConflict('));
  const dialog={open:true,close(){this.open=false;}};
  const syncModes=[],prompts=[],requests=[];
  const context=vm.createContext({
    workAgent:{id:7},workServerOnly:false,workClosing:false,workSyncPromise:null,workSyncTimer:1,
    workDownloadAllPromise:null,workManualUploadPromise:null,workIsSending:false,workHistoryBusy:false,
    workLocalCache:new Map(),workSyncBaseline:new Map(),workSyncConflicts:new Map(),base:'/api',
    beginWorkspaceProgress:()=>({}),updateWorkspaceProgress(){},finishWorkspaceProgress(){},
    el:()=>dialog,clearInterval(){},setWorkspaceStatus(){},
    syncWorkProject:async force=>{syncModes.push(force);return {revision:'rev-1'};},
    api:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});return {closed:true};},
    uiAlert:async()=>{},uiConfirm:async message=>{prompts.push(message);return true;},
    workHistoryDialog:async(confirm,message)=>confirm(message),
  });
  vm.runInContext(closeSource,context);
  await context.confirmCloseWorkAgent();
  assert.deepEqual(syncModes,[false],'closing should perform an incremental scan unless a periodic full check is due');
  assert.equal(prompts[0],'关闭前会同步已检测到的本地改动，服务器文件会保留。确定关闭？');
  assert.equal(requests[0].url,'/api/agents/7/workspace/close');
  context.workAgent={id:8};context.workServerOnly=true;dialog.open=true;
  await context.confirmCloseWorkAgent();
  assert.equal(prompts[1],'关闭工作模式不会删除服务器文件。当前未连接本地自动同步，尚未上传的本地改动不会同步。确定关闭？');
  context.workAgent={id:0,is_demo:true};dialog.open=true;
  await context.confirmCloseWorkAgent();
  assert.equal(prompts[2],'关闭工作模式后，个人项目文件会保留在服务器上。确定关闭？');
}

function workspaceProgressIndicatorIsDelayedAndAccessible(){
  assert(template.includes('id="agentStudioWorkspaceProgress"'));
  assert(template.includes('role="progressbar" aria-label="本地文件检查进度"'));
  assert(studioCss.includes('.agent-studio-workspace-progress[hidden] { display:none; }'));
  assert.match(studioCss, /\.agent-studio-workspace-progress \{[^}]*top:\s*50%;[^}]*left:\s*50%;[^}]*transform:\s*translate\(-50%,-50%\)/, 'the progress card is centered in both axes inside the workbench');
  assert(studioCss.includes('@keyframes agent-studio-workspace-progress'));
  const helperSource=script.slice(script.indexOf('  function beginWorkspaceProgress('),script.indexOf('  async function refreshWorkspaceFiles('));
  let timerCallback=null,timerDelay=0;
  const attributes={};
  const nodes={
    agentStudioWorkspaceProgress:{hidden:true},
    agentStudioWorkspaceProgressLabel:{textContent:''},
    agentStudioWorkspaceProgressBar:{setAttribute:(name,value)=>{attributes[name]=value;}},
  };
  const context=vm.createContext({
    workWorkspaceProgress:null,el:id=>nodes[id],setText:(id,value)=>{nodes[id].textContent=String(value);},
    setTimeout:(callback,delay)=>{timerCallback=callback;timerDelay=delay;return 3;},clearTimeout(){timerCallback=null;},
  });
  vm.runInContext(helperSource,context);
  const progress=context.beginWorkspaceProgress('正在检查本地项目文件…');
  assert.equal(timerDelay,250);
  assert.equal(nodes.agentStudioWorkspaceProgress.hidden,true,'fast checks do not flash the progress card');
  timerCallback();
  assert.equal(nodes.agentStudioWorkspaceProgress.hidden,false);
  context.updateWorkspaceProgress(progress,'正在检查本地文件 · 已检查 20 项');
  assert.equal(nodes.agentStudioWorkspaceProgressLabel.textContent,'正在检查本地文件 · 已检查 20 项');
  assert.equal(attributes['aria-valuetext'],'正在检查本地文件 · 已检查 20 项');
  context.finishWorkspaceProgress(progress);
  assert.equal(nodes.agentStudioWorkspaceProgress.hidden,true,'completion hides the progress card');
  assert.equal(context.workWorkspaceProgress,null);
}

async function emptyProjectFolderPickerFallback(){
  const helpers=script.slice(script.indexOf('  const {ignoredProjectPath,'),script.indexOf('  function canUseLocalProjectPicker('));
  const picker=script.slice(script.indexOf('  function openProjectFilePicker('),script.indexOf('  async function handleProjectFileInput('));
  const handler=script.slice(script.indexOf('  async function handleProjectFileInput('),script.indexOf('  async function selectProjectFolder('));
  const input={files:[],value:'',click(){this.clicked=true;}},labels={};
  const context=vm.createContext({
    TextDecoder,Uint8Array,Set,Error,input,labels,
    window:{isSecureContext:false},
    el:id=>id==='agentStudioProjectInput'?input:{},
    pendingProjectImportAgentId:'',agents:[],
    uiPrompt:async()=> 'empty-project',uiAlert:async message=>{context.alerts.push(message);},alerts:[],
    selectedProjectName:'',selectedProjectHandle:null,selectedProjectFiles:null,activeAgentDirty:false,activeAgentId:'',
    setText:(id,value)=>{labels[id]=value;},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/workspace-files.js'),'utf8'),context);
  vm.runInContext(helpers+'\n'+picker+'\n'+handler,context);
  context.openProjectFilePicker('7');
  assert.equal(input.webkitdirectory,true);
  assert.equal(input.directory,true);
  assert.equal(input.multiple,true);
  assert.equal(input.clicked,true);
  context.pendingProjectImportAgentId='';
  await context.handleProjectFileInput();
  assert.equal(context.selectedProjectName,'empty-project');
  assert.equal(context.selectedProjectFiles.length,0);
  assert.equal(input.value,'');
}

scenario().then(()=>scenario(true)).then(()=>projectBindingHydratesMissingWorkspaceContent()).then(()=>scanReusesPersistedFingerprintsAndReadsOnlyChangedFiles()).then(()=>closeUsesIncrementalSyncAndAccurateConfirmation()).then(()=>workspaceProgressIndicatorIsDelayedAndAccessible()).then(()=>emptyProjectFolderPickerFallback()).then(()=>console.log('PASS workspace browser contract: delayed validation progress, incremental fingerprint scan and close, retained server files, empty directories, byte-preserving moves, deletion tombstones, conflicts, nonrecursive cleanup, bound-project hydration, HTTP empty-folder fallback')).catch(error=>{console.error(error);process.exitCode=1;});
