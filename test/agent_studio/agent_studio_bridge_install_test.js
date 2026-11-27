const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '../../');
const source = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.js'), 'utf8');
const template = fs.readFileSync(path.join(root, 'templates/manager/agent-studio.html'), 'utf8');
const managerIndex = fs.readFileSync(path.join(root, 'templates/manager/index.html'), 'utf8');
const studioCss = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.css'), 'utf8');
const installPage = fs.readFileSync(path.join(root, 'static/manager/agent-studio/local-file-bridge-install.html'), 'utf8');

async function missingBridgeBlocksPersonalWorkEntryButNotSystemExample() {
  let shown = 0;
  const messages={};
  const dialog = {open:false,showModal(){this.open=true;shown++;}};
  const helperSource = source.slice(source.indexOf('  function showLocalBridgeInstallDialog('), source.indexOf('  async function openWorkAgent('));
  const helperContext = vm.createContext({
    window:{AgentStudioLocalFileBridge:{available:async options=>{assert.equal(options.force,true);return false;},getLastError:()=>({message:'扩展连接已失效，请刷新页面。'})}},
    setText:(id,value)=>{messages[id]=value;},
    el:id=>{assert.equal(id,'agentStudioBridgeInstallDialog');return dialog;},
  });
  vm.runInContext(`${helperSource}\nglobalThis.ensure=ensureLocalBridgeAvailableForWork;`, helperContext);
  assert.equal(await helperContext.ensure(), false);
  assert.equal(dialog.open, true);
  assert.equal(shown, 1);
  assert.equal(messages.agentStudioBridgeInstallDescription,'扩展连接已失效，请刷新页面。');
  dialog.open=false;
  helperContext.window.AgentStudioLocalFileBridge.available=async()=>true;
  assert.equal(await helperContext.ensure(), true);
  assert.equal(shown, 1, 'an active extension should not show the install prompt');

  const openStart = source.indexOf('  async function openWorkAgent(');
  const openEnd = source.indexOf('  async function requestWorkProjectPermission(', openStart);
  const openSource = source.slice(openStart, openEnd);
  let personalBridgeChecks=0;
  const entryContext = vm.createContext({
    canManageAgent:()=>true,
    ensureLocalBridgeAvailableForWork:async()=>{personalBridgeChecks++;return false;},
    uiAlert:async()=>{},
  });
  vm.runInContext(`${openSource}\nglobalThis.open=openWorkAgent;`, entryContext);
  await entryContext.open({id:7,is_demo:false});
  assert.equal(personalBridgeChecks,1,'personal WorkAgents still require an active extension');
  assert.equal(entryContext.workAgent,undefined,'personal work mode must remain closed when the extension is unavailable');

  let demoBridgeChecks=0,serverReads=0;
  const demoDialog={open:false,hidePopover(){},show(){this.open=true;}};
  const demoNodes={
    agentStudioWorkbench:demoDialog,
    agentStudioWorkbenchDirectory:{title:''},
    agentStudioManualUploadButton:{classList:{toggle(){}}},
    agentStudioWorkspaceSearch:{value:''},
  };
  let demoContext;
  demoContext=vm.createContext({
    renderWorkPendingFiles(){},workAgent:null,activeWorkConversationId:'',workConversations:[],workFiles:[],workBatchMode:false,workSelectedConversationIds:[],
    workLocalCache:new Map(),workSyncBaseline:new Map(),workSyncConflicts:new Map(),workLastFullScan:0,workServerRevision:'',workDirectoryState:null,
    defaultEngine:'chat',canManageAgent:()=>true,ensureLocalBridgeAvailableForWork:async()=>{demoBridgeChecks++;return false;},
    setText(){},el:id=>demoNodes[id]||{title:'',classList:{toggle(){}},hidePopover(){},show(){}},setWorkspaceStatus(){},renderAgents(){},raiseWorkbenchOverlayControls(){},
    requestAnimationFrame:callback=>callback(),syncAgentStudioWorkbenchCloseButton(){},
    loadProjectHandle:async()=>{throw new Error('system example must not access local directory binding');},
    startWorkSync(){},loadWorkConversations:async()=>{demoContext.workConversations=[{id:'shared'}];demoContext.activeWorkConversationId='shared';},
    refreshWorkspaceFiles:async()=>{serverReads++;},
  });
  vm.runInContext(`${openSource}\nglobalThis.open=openWorkAgent;`,demoContext);
  await demoContext.open({id:0,is_demo:true,name:'WorkAgent',project_name:'system-example'});
  assert.equal(demoBridgeChecks,0,'system examples do not require the local-file extension');
  assert.equal(demoContext.workAgent.id,0);
  assert.equal(demoContext.workServerOnly,true,'system examples use the server workspace');
  assert.equal(serverReads,1,'system examples load their server-side sample files');
  assert.equal(demoDialog.open,true,'the system example workbench opens without a local extension');

  const warningMessage={textContent:''};
  dialog.querySelector=()=>warningMessage;
  const statusStart=source.indexOf('  async function updateLocalBridgeInstallLink(');
  const statusEnd=source.indexOf('  function openProjectFilePicker(',statusStart);
  const statusContext=vm.createContext({
    window:{isSecureContext:true,showDirectoryPicker(){},AgentStudioLocalFileBridge:{available:async()=>false,getLastError:()=>({message:'当前站点未授权。'})}},
    el:id=>{assert.equal(id,'agentStudioLocalBridgeInstall');return dialog;},
  });
  vm.runInContext(`${source.slice(statusStart,statusEnd)}\nglobalThis.refresh=updateLocalBridgeInstallLink;`,statusContext);
  await statusContext.refresh();
  assert.equal(dialog.hidden,false,'show a warning when the extension is missing even in a secure context');
  assert.equal(warningMessage.textContent,'当前站点未授权。');
  statusContext.window.AgentStudioLocalFileBridge.available=async()=>true;
  await statusContext.refresh();
  assert.equal(dialog.hidden,true,'hide the warning once the extension responds');
}

function installPromptAndGuideAreLinked(){
  assert(template.includes('id="agentStudioBridgeInstallDialog"'));
  assert(template.includes('href="/jxai/manager/assets/manager/agent-studio/local-file-bridge-install.html?v=20261104-extension-context-reload-01" target="_blank"'));
  assert(template.includes('title="插件安装点这里">插件安装点这里'));
  assert(template.includes('id="agentStudioBridgeInstallClose"'));
  assert(template.includes('class="agent-studio-local-bridge-warning" role="status" aria-live="polite"'));
  assert(template.includes('href="/jxai/manager/assets/manager/agent-studio/local-file-bridge-install.html?v=20261104-extension-context-reload-01" target="_blank" rel="noopener" title="插件安装点这里">插件安装点这里'));
  assert(source.includes("el('agentStudioBridgeInstallClose').addEventListener('click'"));
  assert(source.includes('if(work&&!isSystem)updateLocalBridgeInstallLink();'));
  assert(studioCss.includes('#agentStudioLocalBridgeInstall { display:flex; flex-wrap:wrap; align-items:center; gap:3px 7px; color:#b42332;'));
  assert.match(studioCss, /^\.agent-studio-bridge-install-card p \{[^}]*max-width:100%;[^}]*white-space:normal;[^}]*overflow-wrap:anywhere;/m,
    'long bridge messages wrap inside the card on desktop as well as narrow screens');
  assert.equal((installPage.match(/<svg viewBox=/g)||[]).length,4,'four installation step illustrations must be embedded');
  for(const item of ['chrome://extensions','edge://extensions','开发者模式','加载已解压的扩展程序','扩展选项','测试地址','local-file-extension','manifest.json','local-file-extension.zip?v=1.0.14','然后刷新 Agent Studio 页面；无需重新生成扩展包']){
    assert(installPage.includes(item),`installation guide must include ${item}`);
  }
  assert(installPage.includes('data-browser-address="chrome://extensions/" aria-label="复制 Chrome 扩展程序管理地址"'));
  assert(installPage.includes('data-browser-address="edge://extensions/" aria-label="复制 Edge 扩展程序管理地址"'));
  assert(installPage.includes('id="browser-url-copy-status" role="status" aria-live="polite"'));
  assert(installPage.includes('document.execCommand(\'copy\')'));
  assert(installPage.includes("fetch('./local-file-extension/manifest.json'"));
  assert(installPage.includes('class="download" href="/jxai/manager/assets/manager/agent-studio/local-file-extension.zip?v=1.0.14" download'));
  assert.match(installPage,/\.download \{[^}]*min-height:38px;[^}]*color:#176f66;[^}]*background:#eaf6f3;/);
  assert(installPage.includes('.hero::after {'));
  assert(installPage.includes('.step:hover {'));
  assert(installPage.includes('@media(prefers-reduced-motion: reduce)'));
  const inlineScript=installPage.match(/<script>([\s\S]*?)<\/script>/)?.[1];
  assert(inlineScript,'installation page must include the address display script');
  new Function(inlineScript);
  assert(managerIndex.includes('agent-studio.css?v=')&&managerIndex.includes('-bridge-install-guide-01'));
  assert(managerIndex.includes('agent-studio.js?v=20261031-bridge-install-guide-01-delete-motion-immediate-01-bridge-warning-link-01'));
}

Promise.resolve()
  .then(missingBridgeBlocksPersonalWorkEntryButNotSystemExample)
  .then(installPromptAndGuideAreLinked)
  .then(()=>console.log('PASS Agent Studio bridge install gate and guide'))
  .catch(error=>{console.error(error);process.exitCode=1;});
