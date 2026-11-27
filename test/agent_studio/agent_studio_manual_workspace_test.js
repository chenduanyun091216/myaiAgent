const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');
const script=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const css=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.css'),'utf8');
const template=fs.readFileSync(path.join(__dirname,'../../templates/manager/agent-studio.html'),'utf8');
const index=fs.readFileSync(path.join(__dirname,'../../templates/manager/index.html'),'utf8');
const workspaceFiles=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/workspace-files.js'),'utf8');
const extract=(name,source=script)=>{
  const match=source.match(new RegExp(`  (?:async )?function ${name}\\([\\s\\S]*?\\n  \\}`));
  assert(match,`${name} must exist`);
  return match[0];
};

async function uploadsOnlyMissingPaths(){
  const uploads=[];
  const files=[
    {path:'new.txt',file:{size:3,arrayBuffer:async()=>Uint8Array.from([110,101,119]).buffer}},
    {path:'existing.txt',file:{size:7,arrayBuffer:async()=>Uint8Array.from([99,104,97,110,103,101,100]).buffer}},
    {path:'deleted.txt',file:{size:3,arrayBuffer:async()=>Uint8Array.from([111,108,100]).buffer}},
    {path:'deleted.txt/child.txt',file:{size:3,arrayBuffer:async()=>Uint8Array.from([111,108,100]).buffer}},
    {path:'docs/guide.txt',file:{size:5,arrayBuffer:async()=>Uint8Array.from([103,117,105,100,101]).buffer}},
  ];
  const context={
    base:'/api',el:()=>null,
    collectSelectedProjectFiles:async()=>({name:'',files,skipped:2}),
    api:async(url,options)=>{
      if(url.endsWith('/query'))return {files:[{path:'existing.txt'}],directories:[{path:'docs'}],deleted_files:[{path:'deleted.txt'}],deleted_directories:[]};
      if(url.endsWith('/sync')){uploads.push(JSON.parse(options.body));return {};}
      throw new Error(url);
    },
    btoa:value=>Buffer.from(value,'binary').toString('base64'),
    Uint8Array,Map,Set,
  };
  vm.runInNewContext(`${extract('planManualProjectUpload',workspaceFiles)}\n${extract('uploadManualProjectFiles')}\nglobalThis.run=uploadManualProjectFiles;`,context);
  const result=await context.run({id:7,agent_type:'work',project_name:'project'},[{}]);
  assert.deepEqual(JSON.parse(JSON.stringify(result)),{uploaded:2,skipped:5});
  assert.equal(uploads.length,1);
  const changes=uploads[0].changes;
  assert.equal(uploads[0].server_upload,true);
  assert.deepEqual(changes.map(item=>item.path),['new.txt','docs/guide.txt']);
  assert(changes.every(item=>item.expected===''));
  assert.equal(Buffer.from(changes[0].content_base64,'base64').toString(),'new');
}

async function systemWorkAgentUploadsFilesAndFolders(){
  const definitions=script.match(/  const systemAgents = \[[\s\S]*?\n  \];/);
  const clickHandler=script.match(/  el\('agentStudioList'\)\.addEventListener\('click',[\s\S]*?\n  \}\);/);
  assert(definitions);
  assert(clickHandler);
  const uploads=[];
  let click,agent;
  const context={
    el:()=>({addEventListener:(_event,handler)=>{click=handler;},querySelectorAll:()=>[]}),
    defaultEngine:'chat',closeChatAgent(){},openWorkAgent:async value=>{agent=value;},
    base:'/api',ignoredProjectPath:()=>false,TextDecoder,
    api:async(url,options)=>{
      assert.match(url,/^\/api\/agents\/0\/workspace\/(files\/query|sync)$/);
      if(url.endsWith('/query'))return {directories:[{path:'docs/sub'}]};
      uploads.push(JSON.parse(options.body));
    },
    btoa:value=>Buffer.from(value,'binary').toString('base64'),
  };
  vm.runInNewContext(`${definitions[0]}\n${clickHandler[0]}\n${extract('collectSelectedProjectFiles',workspaceFiles)}\n${extract('planManualProjectUpload',workspaceFiles)}\n${extract('uploadManualProjectFiles')}\nglobalThis.upload=uploadManualProjectFiles;`,context);
  await click({target:{closest:selector=>selector==='[data-agent-select]'?{dataset:{agentSelect:'system:work-agent'}}:null}});
  const file={name:'note.txt',size:1,arrayBuffer:async()=>Uint8Array.of(65).buffer};
  await context.upload(agent,[file]);
  await context.upload(agent,[{...file,webkitRelativePath:'folder/sub/note.txt'}]);
  await context.upload(agent,[file],undefined,'docs/sub');
  assert.equal(agent.name,'WorkAgent');
  assert.equal(uploads.length,3);
  assert.deepEqual(uploads.map(body=>body.changes[0].path),['note.txt','folder/sub/note.txt','docs/sub/note.txt']);
  assert(uploads.every(body=>body.server_upload===false));
  assert.equal(uploads[2].upload_directory,'docs/sub');
}

async function restoresDownloadAllAfterManualUpload(){
  const downloadButton={disabled:false},uploadButton={disabled:false,isConnected:true};
  const input={files:[{}],value:'selected'};
  const nodes={agentStudioDownloadAllButton:downloadButton,agentStudioManualUploadButton:uploadButton,agentStudioManualFileUploadButton:{disabled:false}};
  const context={
    workAgent:{id:9},workFiles:[],workDirectoryState:null,workIsSending:false,workClosing:false,workSyncPromise:null,
    workManualUploadPromise:null,workDownloadAllPromise:null,workUploadDirectory:'',
    el:id=>nodes[id],uploadManualProjectFiles:async()=>({uploaded:1,skipped:0}),
    refreshWorkspaceFiles:async()=>{context.workFiles=[{path:'new.txt'}];context.updateDownloadAllButton();assert.equal(downloadButton.disabled,true);},
    setWorkspaceStatus(){},uiAlert:async()=>{},
  };
  vm.runInNewContext(`${extract('updateDownloadAllButton')}\n${extract('handleManualProjectUpload')}\nglobalThis.updateDownloadAllButton=updateDownloadAllButton;globalThis.run=handleManualProjectUpload;`,context);
  await context.run(input);
  assert.equal(downloadButton.disabled,false);
  assert.equal(uploadButton.disabled,false);
  assert.equal(input.value,'');
}

async function downloadsOneWorkspaceFile(){
  let savedLink;
  let revoked='';
  const classes=new Set();
  const button={disabled:false,isConnected:true};
  button.classList={add:value=>classes.add(value)};
  const context={
    workAgent:{id:9},workDownloadedFiles:new Map(),base:'/api',
    loadProjectHandle:async()=>null,
    api:async(url,options)=>{assert(url.endsWith('/agents/9/workspace/files/read'));assert.equal(JSON.parse(options.body).path,'src/main.py');return {file:{path:'src/main.py',content:'print(1)',content_sha256:'sha-v1',media_type:'text/x-python'}};},
    workspaceFileBytes:file=>new TextEncoder().encode(file.content),
    Blob,
    URL:{createObjectURL:blob=>{context.downloadBlob=blob;return 'blob:test';},revokeObjectURL:url=>{revoked=url;}},
    document:{createElement:()=>({click(){savedLink=this;},remove(){}}),body:{append(){}}},
    setTimeout:callback=>callback(),setWorkspaceStatus:message=>{context.status=message;},uiAlert:async()=>{},
    TextEncoder,
  };
  vm.runInNewContext(`${extract('workspaceFileWasDownloaded')}\n${extract('rememberWorkspaceFileDownload')}\n${extract('downloadWorkspaceFile')}\nglobalThis.run=downloadWorkspaceFile;`,context);
  await context.run('src/main.py',button);
  assert.equal(savedLink.href,'blob:test');
  assert.equal(savedLink.download,'src__main.py');
  assert.equal(revoked,'blob:test');
  assert.equal(context.workDownloadedFiles.get('9:src/main.py'),'sha-v1');
  assert(classes.has('is-downloaded'));
  assert(context.status.includes('src/main.py'));
  assert.equal(button.disabled,false);
}

async function writesIntoBoundProjectFolder(){
  let writtenPath='';
  const button={disabled:false,isConnected:true};
  button.classList={add(){}};
  const context={
    workAgent:{id:9},workDownloadedFiles:new Map(),loadProjectHandle:async()=>({name:'project'}),
    keepWorkspaceFile:async(path,target)=>{writtenPath=path;assert.equal(target,button);context.rememberWorkspaceFileDownload(9,path,'sha-v1',target);},
    rememberWorkspaceFileDownload(agentId,path,hash,target){this.workDownloadedFiles.set(`${agentId}:${path}`,hash);target.classList.add('is-downloaded');},
  };
  vm.runInNewContext(`${extract('downloadWorkspaceFile')}\nglobalThis.run=downloadWorkspaceFile;`,context);
  await context.run('src/main.py',button);
  assert.equal(writtenPath,'src/main.py');
  assert.equal(context.workDownloadedFiles.get('9:src/main.py'),'sha-v1');
}

async function fileDownloadRecoversAutomaticSyncAfterPermissionGrant(){
  const events=[],button={disabled:false,isConnected:true};
  const handle={name:'project'};
  const target={createWritable:async()=>({write:async()=>events.push('write-local'),close:async()=>events.push('close-local')})};
  const context={
    workAgent:{id:9,project_name:'project',runtime_engine:'chat'},workServerOnly:true,defaultEngine:'chat',
    workDownloadedFiles:new Map(),workLocalCache:new Map([['old',{}]]),workSyncBaseline:new Map([['old','hash']]),
    workSyncConflicts:new Map([['old',{}]]),workLastFullScan:42,workServerRevision:'revision-1',workSyncTimer:4,
    base:'/api',loadProjectHandle:async()=>handle,requestWorkProjectPermission:async()=>events.push('permission'),
    getLocalFileHandle:async(_handle,_path,create)=>create?target:null,hashLocalFile:async()=>'',workspaceFileBytes:()=>new Uint8Array([1]),
    api:async url=>{if(url.endsWith('/files/read')){events.push('read-server');return {file:{path:'src/main.py',content:'print(1)',content_sha256:'sha-v1',base_sha256:''}};}if(url.endsWith('/files/keep')){events.push('keep-server');return {};}throw new Error(url);},
    rememberWorkspaceFileDownload:()=>events.push('remember'),refreshWorkspaceFiles:async()=>events.push('refresh'),
    hydrateProjectHandleFromWorkspace:async()=>events.push('hydrate'),startWorkSync:()=>events.push('start-sync'),
    syncWorkProject:async force=>{events.push(`sync:${force}`);assert.equal(context.workServerOnly,false);return {};},
    setText(){},setWorkspaceStatus:message=>{context.status=message;},uiAlert:async message=>events.push(`alert:${message}`),
    clearInterval:id=>events.push(`clear:${id}`),
  };
  vm.runInNewContext(`${extract('resumeWorkSyncForBoundHandle')}\n${extract('keepWorkspaceFile')}\nglobalThis.run=keepWorkspaceFile;`,context);
  await context.run('src/main.py',button);
  assert(events.indexOf('permission')<events.indexOf('read-server'));
  assert(events.indexOf('keep-server')<events.indexOf('hydrate'));
  assert(events.indexOf('hydrate')<events.indexOf('start-sync'));
  assert(events.indexOf('start-sync')<events.indexOf('sync:true'));
  assert.equal(context.workServerOnly,false);
  assert.equal(context.workLocalCache.size,0);
  assert.equal(context.workSyncBaseline.size,0);
  assert.equal(context.workSyncConflicts.size,0);
  assert(context.status.includes('本地自动同步已恢复'));
  assert.equal(button.disabled,false);
}

async function keepsServerOnlyModeWhenSyncRecoveryFails(){
  const events=[],agent={id:9,project_name:'project',runtime_engine:'chat'},handle={name:'project'};
  const context={
    workAgent:agent,workServerOnly:true,defaultEngine:'chat',workLocalCache:new Map(),workSyncBaseline:new Map(),
    workSyncConflicts:new Map(),workLastFullScan:0,workServerRevision:'',workSyncTimer:12,
    hydrateProjectHandleFromWorkspace:async()=>events.push('hydrate'),setText:(_id,message)=>events.push(`hint:${message}`),
    startWorkSync:()=>events.push('start-sync'),syncWorkProject:async()=>{throw new Error('directory scan failed');},
    clearInterval:id=>events.push(`clear:${id}`),
  };
  vm.runInNewContext(`${extract('resumeWorkSyncForBoundHandle')}\nglobalThis.run=resumeWorkSyncForBoundHandle;`,context);
  await assert.rejects(context.run(agent,handle),/directory scan failed/);
  assert.equal(context.workServerOnly,true);
  assert.equal(context.workSyncTimer,null);
  assert(events.includes('clear:12'));
  assert(events.some(event=>event.includes('服务器工作区会保留')));
}

function downloadedAppearanceTracksFileVersion(){
  const context={workAgent:{id:9},workDownloadedFiles:new Map([['9:src/main.py','sha-v1']])};
  vm.runInNewContext(`${extract('workspaceFileWasDownloaded')}\nglobalThis.run=workspaceFileWasDownloaded;`,context);
  assert.equal(context.run({path:'src/main.py',content_sha256:'sha-v1'}),true);
  assert.equal(context.run({path:'src/main.py',content_sha256:'sha-v2'}),false);
  assert.equal(context.run({path:'other.py',content_sha256:'sha-v1'}),false);
}

async function downloadsEntireWorkspaceAsOneArchive(){
  let savedLink;
  let revoked='';
  const button={disabled:false,isConnected:true};
  const context={
    base:'/api',workAgent:{id:9,project_name:'project'},workFiles:[{path:'src/main.py'}],workServerOnly:true,
    workIsSending:false,workClosing:false,workManualUploadPromise:null,workDownloadAllPromise:null,
    el:id=>{assert.equal(id,'agentStudioDownloadAllButton');return button;},
    fetch:async(url,options)=>{assert.equal(url,context.expectedUrl);assert.equal(options.method,'GET');return {ok:true,blob:async()=>new Blob(['zip']),headers:{get:()=>''}};},
    expectedUrl:'/api/agents/9/workspace/download',
    Blob,URL:{createObjectURL:()=> 'blob:archive',revokeObjectURL:url=>{revoked=url;}},
    document:{createElement:()=>({click(){savedLink=this;},remove(){}}),body:{append(){}}},
    setTimeout:callback=>callback(),setWorkspaceStatus:message=>{context.status=message;},uiAlert:async()=>{},
  };
  vm.runInNewContext(`${extract('updateDownloadAllButton')}\n${extract('downloadAllWorkspaceFiles')}\nglobalThis.run=downloadAllWorkspaceFiles;`,context);
  await context.run();
  assert.equal(savedLink.href,'blob:archive');
  assert.equal(savedLink.download,'project.zip');
  assert.equal(revoked,'blob:archive');
  assert(context.status.includes('完整项目 ZIP'));
  assert.equal(button.disabled,false);
  context.expectedUrl='/api/agents/9/workspace/download?folder=src%2Ffiles';
  await context.run('src/files',button);
  assert.equal(savedLink.download,'files.zip');
}

assert(template.includes('id="agentStudioManualUploadButton"'));
assert(template.includes('id="agentStudioDownloadAllButton"'));
assert(!template.includes('agentStudioReconnectProject'));
assert(template.includes('id="agentStudioManualUploadInput"'));
assert(script.includes('expected:\'\''));
assert(script.includes("addAction('下载文件',"));
assert(!script.includes('reconnectWorkProject'));
assert.match(css,/\.agent-studio-workspace-search \{[^}]*margin:0/);
assert.match(css,/\.agent-studio-workspace-search input \{[^}]*height:36px; min-height:36px;[^}]*border-radius:10px/);
assert(css.includes('.agent-studio-workspace-search input:hover:not(:focus) { transform:translateY(-1px); border-color:color-mix(in srgb,var(--brand) 38%,var(--line)); box-shadow:0 5px 12px color-mix(in srgb,var(--brand) 10%,transparent); }'));
assert(css.includes('@media(prefers-reduced-motion: reduce) { .agent-studio-workspace-search input { transition:none; } .agent-studio-workspace-search input:hover:not(:focus) { transform:none; } }'));
assert.match(css, /\.agent-studio-workspace-uploads \.agent-studio-manual-upload\s*\{[^}]*width:28px;[^}]*height:28px;/);
assert.match(index,/agent-studio\/agent-studio\.css\?v=[^"]*search-hover-01/);
assert(!/\.agent-studio-work-file \{[^}]*border:\s*1px solid/.test(css));
Promise.all([uploadsOnlyMissingPaths(),systemWorkAgentUploadsFilesAndFolders(),restoresDownloadAllAfterManualUpload(),downloadsOneWorkspaceFile(),writesIntoBoundProjectFolder(),fileDownloadRecoversAutomaticSyncAfterPermissionGrant(),keepsServerOnlyModeWhenSyncRecoveryFails(),downloadedAppearanceTracksFileVersion(),downloadsEntireWorkspaceAsOneArchive()]).then(()=>console.log('PASS manual workspace upload and file downloads')).catch(error=>{console.error(error);process.exitCode=1;});
