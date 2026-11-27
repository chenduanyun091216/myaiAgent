const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const script = fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const core = fs.readFileSync(path.join(__dirname,'../../static/manager/manager-core-base.js'),'utf8');
const modalLayerSource = core.slice(core.indexOf('async function showManagerModalInLayer('),core.indexOf('function showDuplicateUsernameAlert('));
const css = fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.css'),'utf8');
const source = script.slice(script.indexOf('  function renderWorkConversations('),script.indexOf('  function showLocalBridgeInstallDialog('));
function node(){return {children:[],dataset:{},attributes:{},classList:{toggle(){},add(){},remove(){}},style:{},replaceChildren(){this.children=[];},append(...items){for(const item of items){item.parentNode=this;this.children.push(item);}},setAttribute(name,value){this.attributes[name]=value;},addEventListener(type,listener){(this.listeners||(this.listeners={}))[type]=listener;},querySelectorAll(selector){const matches=[];const visit=item=>{for(const child of item.children||[]){if((selector==='[role="menuitem"]'&&child.attributes?.role==='menuitem')||(selector==='[data-work-conversation]'&&child.dataset?.workConversation!==undefined))matches.push(child);visit(child);}};visit(this);return matches;},remove(){if(this.parentNode?.children)this.parentNode.children=this.parentNode.children.filter(item=>item!==this);},showPopover(){this.popoverOpen=true;},showModal(){this.open=true;},close(){this.open=false;},getBoundingClientRect(){return {left:0,top:0,bottom:90,width:144,height:90};},focus(){}};}
function setup(){
  const nodes={},calls=[],alerts=[],prompts=[],confirms=[];
  let server=[{id:'1',title:'原名称'},{id:'2',title:'第二条'}];
  nodes.agentStudioWorkbench=node();nodes.agentStudioWorkbench.open=true;
  const modalParent=node();modalParent.insertBefore=item=>{item.parentNode=modalParent;};
  nodes.modal=node();nodes.modal.parentNode=modalParent;
  const context=vm.createContext({
    workAgent:{id:7},workIsSending:false,workRunningConversationId:'',workHistoryBusy:false,workBatchMode:false,workSelectedConversationIds:[],workConversationMenuCleanup:null,
    activeWorkConversationId:'1',workConversations:server.map(item=>({...item})),base:'/api',
    el:id=>nodes[id]||(nodes[id]=node()),document:{createElement:node,body:node(),querySelector:()=>({dataset:{theme:'ocean'}}),addEventListener(){},removeEventListener(){}},window:{innerWidth:1000,innerHeight:800},renderWorkMessages(){},
    uiPrompt:async(...args)=>{prompts.push(args);return ' 修改后的名称 ';},uiConfirm:async(...args)=>{confirms.push(args);return true;},uiAlert:async text=>alerts.push(text),setWorkspaceStatus(){},
    api:async(url,options)=>{
      calls.push([url,options]);
      if(url.endsWith('/pin')){const conversation=server.find(item=>url.includes(`/conversations/${item.id}/`));conversation.is_pinned=JSON.parse(options.body).is_pinned;return {is_pinned:conversation.is_pinned};}
      if(url.endsWith('/rename'))return {conversation:{title:JSON.parse(options.body).title}};
      if(url.endsWith('/delete')){server=server.filter(item=>!url.includes(`/conversations/${item.id}/`));return {};}
      if(url.endsWith('/query'))return {conversations:server.map(item=>({...item}))};
      if(url.endsWith('/conversations')){server=[{id:'3',title:'新对话'}];return {conversation:server[0]};}
      return {messages:[]};
    },
  });
  // loadWorkConversation is outside the tested source section.
  context.loadWorkConversation=async id=>{context.activeWorkConversationId=String(id);context.renderWorkConversations();};
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../../static/manager/shared/card-delete-motion.js'),'utf8'),context);
  vm.runInContext(`const $=id=>el(id);\n${modalLayerSource}\n${source}`,context);
  return {context,nodes,calls,alerts,prompts,confirms};
}
(async()=>{
  let {context,nodes,calls,prompts,confirms}=setup();
  context.renderWorkConversations();
  const row=nodes.agentStudioConversationList.children[0];
  assert.equal(row.children.length,1,'conversation rows no longer show rename or delete buttons');
  assert.equal(row.children[0].children.length,1,'ordinary conversations show only their title without a bubble');
  assert.equal(row.children[0].children[0].textContent,'原名称');
  assert.equal(nodes.agentStudioConversationList.children.at(-1),nodes.agentStudioConversationSelectAll,'select all belongs at the end of the history list');
  assert.equal(nodes.agentStudioConversationSelectAll.hidden,true);
  context.workBatchMode=true;context.renderWorkConversations();
  assert.equal(nodes.agentStudioConversationSelectAll.hidden,false);
  assert.equal(nodes.agentStudioConversationBatch.textContent,'取消批量操作');
  context.workSelectedConversationIds=['1','2'];context.renderWorkConversations();
  assert.equal(nodes.agentStudioConversationBatch.textContent,'删除选中（2）');
  assert.equal(nodes.agentStudioConversationSelectAll.textContent,'取消全选');
  context.workBatchMode=false;context.workSelectedConversationIds=[];context.renderWorkConversations();
  assert.equal(row.children[0].dataset.workConversationAction,undefined);
  await context.setWorkConversationPinned('2',true);
  assert.equal(context.workConversations.find(item=>item.id==='2').is_pinned,true);
  assert.equal(nodes.agentStudioConversationList.children[0].children[0].dataset.workConversation,'2','pinned conversations sort first');
  const pinnedButton=nodes.agentStudioConversationList.children[0].children[0];
  const workPin=pinnedButton.children.find(child=>child.className==='chat-session-pin');
  assert(workPin,'work conversation uses the shared chat-session pin element');
  assert.equal(workPin.textContent,'📌');
  assert(!pinnedButton.children.some(child=>child.textContent==='⌖'),'the old inline pin glyph is gone');
  assert.doesNotMatch(css,/agent-studio-conversation-row\.is-pinned \.agent-studio-conversation-item \{[^}]*gap/,'pinned work rows do not shift their content');
assert.match(css,/#shell \.agent-studio-workbench-conversations \.chat-session-list \{[^}]*width:calc\(100% \+ 8px\);[^}]*margin-right:-8px;[^}]*padding-right:8px;[^}]*scrollbar-gutter:auto;/,'work conversation rows match the new-conversation button width');
  await context.renameWorkConversation('1');
  assert.equal(context.workConversations.find(item=>item.id==='1').title,'修改后的名称');
  assert(calls.some(([url])=>url.endsWith('/1/rename')));

  ({context,nodes,calls}=setup());
  context.renderWorkConversations();
  context.showWorkConversationMenu({clientX:20,clientY:30},'1');
  let menu=nodes.agentStudioWorkbench.children.find(item=>item.className==='agent-studio-conversation-menu');
  assert(menu,'conversation menu should render inside the open workbench dialog');
  assert.equal(menu.parentNode,nodes.agentStudioWorkbench,'a modal dialog makes body-level popovers inert');
  menu.children[0].listeners.click();
  assert(calls.some(([url])=>url.endsWith('/1/pin')),'pin menu item should reach its action');

  ({context,nodes,prompts}=setup());
  context.renderWorkConversations();
  context.showWorkConversationMenu({clientX:20,clientY:30},'1');
  menu=nodes.agentStudioWorkbench.children.find(item=>item.className==='agent-studio-conversation-menu');
  menu.children[1].listeners.click();
  assert.equal(prompts.length,1,'rename menu item should open the rename prompt');

  ({context,nodes,confirms}=setup());
  context.uiConfirm=async(...args)=>{confirms.push(args);return false;};
  context.renderWorkConversations();
  context.showWorkConversationMenu({clientX:20,clientY:30},'1');
  menu=nodes.agentStudioWorkbench.children.find(item=>item.className==='agent-studio-conversation-menu');
  menu.children[2].listeners.click();
  assert.equal(confirms.length,1,'delete menu item should open the confirmation dialog');
  await new Promise(resolve=>setImmediate(resolve));
  ({context,nodes,calls}=setup());
  context.workBatchMode=true;context.workSelectedConversationIds=['1'];context.renderWorkConversations();
  assert.equal(nodes.agentStudioConversationList.children.find(row=>row.children.some(child=>child.dataset.workConversation==='1')).children[0].attributes['aria-checked'],'true');
  await context.deleteWorkConversations(['1']);
  assert.equal(context.activeWorkConversationId,'2','deleting current conversation must select a remaining one');
  await context.deleteWorkConversations(['2']);
  assert.equal(context.activeWorkConversationId,'3','deleting the final conversation must create a fresh one');
  assert.equal(context.workConversations.length,1);

  ({context,calls}=setup());
  context.uiConfirm=async()=>false;
  await context.deleteWorkConversations(['1']);assert.equal(calls.length,0);
  context.uiPrompt=async()=>false;
  await context.renameWorkConversation('1');assert.equal(calls.length,0);
  context.workIsSending=true;
  await context.deleteWorkConversations(['1']);await context.renameWorkConversation('1');
  assert.equal(calls.length,0,'running tasks must guard history mutations');

  ({context,nodes}=setup());
  context.workIsSending=true;context.workRunningConversationId='1';context.renderWorkConversations();
  const runningRow=nodes.agentStudioConversationList.children.find(row=>row.querySelectorAll('[data-work-conversation]')[0]?.dataset.workConversation==='1');
  const runningButton=runningRow.querySelectorAll('[data-work-conversation]')[0];
  assert.equal(runningButton.disabled,false,'history navigation stays available while another conversation executes');
  assert.equal(runningButton.children.find(child=>child.className==='agent-studio-conversation-status')?.textContent,'执行中','the executing conversation is marked in the list');
  assert.equal(nodes.agentStudioConversationBatch.disabled,true,'batch mutations stay disabled while a conversation executes');
  assert.match(script,/if\(workIsSending\)\{[\s\S]*?workRunController\?\.abort\(\);\s*return;\s*\}/,'the composer send guard still prevents a second concurrent run');

  ({context,nodes}=setup());
  const bindings=script.slice(script.indexOf("  el('agentStudioNewConversation').addEventListener"),script.indexOf("  el('agentStudioDownloadAllButton').addEventListener"));
  vm.runInContext(bindings,context);
  const conversationStart=script.indexOf("  const conversationList=el('agentStudioConversationList');");
  const conversationBindings=script.slice(conversationStart,script.indexOf("  const workspaceTree=el('agentStudioWorkspaceFiles')",conversationStart));
  vm.runInContext(conversationBindings,context);
  let switchedTo='';
  context.workIsSending=true;context.workRunningConversationId='1';context.loadWorkConversation=async id=>{switchedTo=String(id);context.activeWorkConversationId=String(id);};
  const switchButton={dataset:{workConversation:'2'},closest:selector=>selector==='[data-work-conversation]'?switchButton:null};
  nodes.agentStudioConversationList.listeners.click({target:switchButton});
  await Promise.resolve();
  assert.equal(switchedTo,'2','clicking another conversation during execution opens its history');
  context.workIsSending=false;context.workRunningConversationId='';
  nodes.agentStudioConversationBatch.listeners.click();
  assert.equal(context.workBatchMode,true);
  nodes.agentStudioConversationSelectAll.listeners.click();
  assert.deepEqual(Array.from(context.workSelectedConversationIds),['1','2']);
  nodes.agentStudioConversationSelectAll.listeners.click();
  assert.equal(context.workSelectedConversationIds.length,0);
  nodes.agentStudioConversationBatch.listeners.click();
  assert.equal(context.workBatchMode,false,'with nothing selected the batch button exits batch mode');
  context.workHistoryBusy=true;
  nodes.agentStudioConversationSelectAll.listeners.click();
  assert.equal(context.workSelectedConversationIds.length,0,'busy history ignores select-all clicks');
  context.workHistoryBusy=false;
  await nodes.agentStudioNewConversation.listeners.click();
  assert.equal(context.activeWorkConversationId,'3','new conversation becomes active');

  ({context,calls,nodes}=setup());
  const animatedRows=[];
  context.animateManagerCardDelete=(row,options)=>{animatedRows.push({row,options});return Promise.resolve();};
  await context.deleteWorkConversations(['1','2']);
  assert.equal(calls.filter(([url])=>url.endsWith('/delete')).length,2);
  assert.equal(context.activeWorkConversationId,'3');
  assert.equal(animatedRows.length,2,'every selected conversation starts its own delete animation');
  assert(animatedRows.every(item=>item.options.collapse===false),'batch particles keep the remaining cards in place until reflow');

  ({context,nodes}=setup());
  context.renderWorkConversations();
  const remainingRow=nodes.agentStudioConversationList.children.find(row=>row.querySelectorAll('[data-work-conversation]')[0]?.dataset.workConversation==='2');
  context.animateManagerCardDelete=()=>Promise.resolve();
  remainingRow.getBoundingClientRect=()=>({top:40});
  const reflowAnimations=[];
  remainingRow.animate=(keyframes,options)=>{reflowAnimations.push({keyframes,options});return {cancel(){}};};
  context.animateWorkConversationReflow(new Map([['2',100]]));
  assert.equal(reflowAnimations.length,1,'remaining cards animate from their old position');
  assert.equal(reflowAnimations[0].keyframes[0].transform,'translateY(60px)');
  assert.equal(reflowAnimations[0].keyframes[1].transform,'translateY(0)');

  ({context}=setup());
  const originalApi=context.api,partialAlerts=[];
  context.uiAlert=async text=>partialAlerts.push(text);
  context.api=async(url,options)=>{if(url.endsWith('/2/delete'))throw new Error('临时失败');return originalApi(url,options);};
  await context.deleteWorkConversations(['1','2']);
  assert.equal(context.workConversations.length,1);
  assert.equal(context.activeWorkConversationId,'2');
  assert(partialAlerts[0].includes('临时失败'));

  ({context}=setup());
  const sibling={},modal={},parent={insertBefore(item,next){assert.equal(next,sibling);item.parentNode=this;}};
  const dialog={open:true,classList:{add(){},remove(){}},append(item){item.parentNode=this;}};
  sibling.parentNode=parent;modal.parentNode=parent;modal.nextSibling=sibling;
  context.el=id=>id==='modal'?modal:dialog;
  const value=await context.workHistoryDialog(async()=>{assert.equal(modal.parentNode.className,'agent-studio-confirm-layer');return '名称';});
  assert.equal(value,'名称');assert.equal(modal.parentNode,parent);
  await assert.rejects(context.workHistoryDialog(async()=>{throw new Error('弹窗失败');}),/弹窗失败/);
  assert.equal(modal.parentNode,parent,'shared modal must be restored even on failure');
  console.log('PASS work history: pinned order, hidden row actions, rename, delete, batch, last conversation, cancellation, running guard');
})().catch(error=>{console.error(error);process.exitCode=1;});
