const queryRetrievalPromptNodes=[
 {key:'conversation_rewrite',group:'通用',label:'会话问题改写',hint:'将依赖上下文的追问改写为独立检索问题。'},
 {key:'evidence_selector',group:'通用',label:'SQL / RAG证据选择',hint:'选择SQL、知识库或两者作为回答证据。变量：{question}、{sql_answer}、{rag_lines}。'},
 {key:'rag_answer_system',group:'通用',label:'RAG回答约束',hint:'知识库检索回答使用的system消息。'},
 {key:'nl2sql_knowledge',group:'NL2SQL',label:'知识合成',hint:'需要知识依据时，用可核验的资料补充说明。'},
 {key:'nl2sql_plan',group:'NL2SQL',label:'查询计划',hint:'仅从获准表生成只读查询，绑定参数或向用户澄清。'},
];
const queryPromptFlowSteps={NL2SQL:[
  {label:'查询计划',keys:['nl2sql_plan']},
  {label:'知识合成',keys:['nl2sql_knowledge']},
]};
const queryPromptModes=Object.keys(queryPromptFlowSteps);
const queryPromptModeIcons={
 NL2SQL:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>',
};
const queryRetrievalPromptCard=document.createElement('article');
queryRetrievalPromptCard.className='template-card app-config-card query-retrieval-prompts-card';
queryRetrievalPromptCard.dataset.noConfigRestore='true';
queryRetrievalPromptCard.innerHTML='<h3>查询检索提示词</h3><p class="hint">配置查询、检查、改写和检索回答各节点使用的提示词；默认内容保留在代码中。</p><button type="button" class="small-btn query-prompts-open">打开提示词配置</button><div class="query-prompts-log-setting"><label class="app-config-check data-switch-label query-prompts-log-toggle" data-app-config-autosave="true"><span>打印提示词</span><input type="checkbox" role="switch" disabled><i class="data-switch-control" aria-hidden="true"></i></label><p class="query-prompts-log-status" aria-live="polite">开启后将完整提示词写入应用日志。</p></div>';
appView.querySelector('.app-config-grid')?.append(queryRetrievalPromptCard);

const queryPromptsDialog=document.createElement('dialog');
queryPromptsDialog.className='query-prompts-dialog';
queryPromptsDialog.setAttribute('aria-labelledby','queryPromptsTitle');
queryPromptsDialog.innerHTML='<div class="query-prompts-shell"><header class="query-prompts-header"><div><span class="query-prompts-eyebrow">QUERY &amp; RETRIEVAL PROMPTS</span><h2 id="queryPromptsTitle"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg><span>查询检索提示词</span></h2><p>编辑各模型调用节点的完整提示词。带花括号的变量需保留；字面花括号需写成双花括号。</p></div><button type="button" class="query-prompts-close" aria-label="关闭提示词配置">×</button></header><div class="query-prompts-body"><nav class="query-prompts-nav" aria-label="提示词节点"></nav><section class="query-prompts-editor"><div class="query-prompts-active-title"></div><textarea spellcheck="false" aria-label="当前节点提示词"></textarea></section></div><footer class="query-prompts-footer"><span class="query-prompts-status" aria-live="polite"></span><div><button type="button" class="small-btn secondary query-prompts-save">保存</button></div></footer></div>';
document.body.append(queryPromptsDialog);
const queryPromptsConfirmDialog=document.createElement('dialog');
queryPromptsConfirmDialog.className='query-prompts-confirm-dialog';
queryPromptsConfirmDialog.setAttribute('aria-labelledby','queryPromptsConfirmTitle');
queryPromptsConfirmDialog.innerHTML='<div class="modal-card query-prompts-confirm-card"><h3 id="queryPromptsConfirmTitle">请确认</h3><p class="modal-message">提示词有未保存的修改，确定关闭并放弃吗？</p><div class="modal-actions"><button type="button" class="small-btn secondary query-prompts-confirm-cancel">取消</button><button type="button" class="small-btn query-prompts-confirm-accept">确定</button></div></div>';
document.body.append(queryPromptsConfirmDialog);
const queryPromptsNav=queryPromptsDialog.querySelector('.query-prompts-nav');
const queryPromptsTextarea=queryPromptsDialog.querySelector('textarea');
const queryPromptsStatus=queryPromptsDialog.querySelector('.query-prompts-status');
const closePromptConfigDialog=dialog=>{
 if(!dialog.open||dialog.dataset.closing==='true')return;
 if(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches){dialog.close();return;}
 dialog.dataset.closing='true';dialog.classList.add('is-closing');
 window.setTimeout(()=>{dialog.classList.remove('is-closing');delete dialog.dataset.closing;if(dialog.open)dialog.close();},600);
};
const updateQueryPromptCharacterCount=()=>{
 const count=[...queryPromptsTextarea.value].length;
 const counter=queryPromptsDialog.querySelector('.query-prompts-character-count');
 if(counter)counter.textContent=`字数：${count}`;
};
let queryPromptsDefaults={},queryPromptsDraft={},queryPromptsActive='',queryPromptsSaved={},queryPromptsMode='Toolkit';
let queryPromptsDefaultsEn={};
const queryPromptsLogToggle=queryRetrievalPromptCard.querySelector('.query-prompts-log-toggle input');
const queryPromptsLogStatus=queryRetrievalPromptCard.querySelector('.query-prompts-log-status');
const selectQueryPromptNode=key=>{
 const node=queryRetrievalPromptNodes.find(item=>item.key===key);if(!node)return;
 queryPromptsActive=key;queryPromptsNav.querySelectorAll('.query-prompts-node').forEach(button=>button.setAttribute('aria-current',String(button.dataset.promptKey===key)));
 queryPromptsDialog.querySelector('.query-prompts-active-title').innerHTML=`<div><strong>${escapeHtml(node.label)}</strong><span>${escapeHtml(node.hint)}</span><span class="query-prompts-character-count" aria-live="polite"></span></div><div class="query-prompts-restore-actions"><button type="button" class="small-btn secondary query-prompts-restore" data-language="zh">恢复默认中文提示词</button><button type="button" class="small-btn secondary query-prompts-restore" data-language="en">恢复默认英文提示词</button></div>`;
 queryPromptsDialog.querySelectorAll('.query-prompts-restore').forEach(button=>{button.onclick=()=>{const language=button.dataset.language;const defaults=language==='en'?queryPromptsDefaultsEn:queryPromptsDefaults;queryPromptsDraft[key]=defaults[key]??'';queryPromptsTextarea.value=queryPromptsDraft[key];updateQueryPromptCharacterCount();queryPromptsStatus.textContent=queryPromptsChanged()?`已恢复默认${language==='en'?'英文':'中文'}提示词，点击“保存”后生效。`:`当前提示词已是默认${language==='en'?'英文':'中文'}提示词。`;};});
 queryPromptsTextarea.value=queryPromptsDraft[key]??queryPromptsDefaults[key]??'';
 updateQueryPromptCharacterCount();
};
const saveActiveQueryPromptDraft=()=>{if(queryPromptsActive)queryPromptsDraft[queryPromptsActive]=queryPromptsTextarea.value;};
const renderQueryPromptNavigation=()=>{
 queryPromptsNav.replaceChildren();
 const commonNodes=queryRetrievalPromptNodes.filter(node=>node.group==='通用');
 const commonSection=document.createElement('section');commonSection.className='query-prompts-group-section query-prompts-common-section';
 const commonHeading=document.createElement('button');commonHeading.type='button';commonHeading.className='query-prompts-group-toggle';commonHeading.setAttribute('aria-expanded','true');commonHeading.setAttribute('aria-controls','queryPromptCommonItems');
 commonHeading.innerHTML=`<span class="query-prompts-group-chevron" aria-hidden="true">⌄</span><span>通用</span><span class="query-prompts-group-count">${commonNodes.length}</span>`;
 const commonItems=document.createElement('div');commonItems.className='query-prompts-group-items';commonItems.id='queryPromptCommonItems';
 commonHeading.onclick=()=>{const expanded=commonHeading.getAttribute('aria-expanded')==='true';commonHeading.setAttribute('aria-expanded',String(!expanded));commonItems.hidden=expanded;};
 commonNodes.forEach(node=>commonItems.append(createQueryPromptNodeButton(node)));
 commonSection.append(commonHeading,commonItems);queryPromptsNav.append(commonSection);
 const tabs=document.createElement('div');tabs.className='query-prompts-flow-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','查询引擎');
 queryPromptModes.forEach((mode,index)=>{
  const tab=document.createElement('button');
  const selected=queryPromptsMode===mode;
  tab.type='button';tab.id=`queryPromptTab${mode}`;tab.className='query-prompts-flow-tab';tab.tabIndex=selected?0:-1;
  tab.setAttribute('role','tab');tab.setAttribute('aria-controls','queryPromptFlow');tab.setAttribute('aria-selected',String(selected));
  tab.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true">${queryPromptModeIcons[mode]}</svg><span>${mode}</span>`;
  tab.onclick=()=>changeQueryPromptMode(mode);
  tab.onkeydown=event=>{
   const last=queryPromptModes.length-1;
   const targets={ArrowLeft:index===0?last:index-1,ArrowRight:index===last?0:index+1,Home:0,End:last};
   if(!Object.hasOwn(targets,event.key))return;
   event.preventDefault();
   const nextMode=queryPromptModes[targets[event.key]];
   changeQueryPromptMode(nextMode);queryPromptsNav.querySelector(`#queryPromptTab${nextMode}`).focus();
  };
  tabs.append(tab);
 });
 const indicator=document.createElement('span');indicator.className='query-prompts-flow-tab-indicator';indicator.setAttribute('aria-hidden','true');tabs.append(indicator);
 queryPromptsNav.append(tabs);
 const flow=document.createElement('div');flow.className='query-prompts-flow';flow.id='queryPromptFlow';flow.setAttribute('role','tabpanel');flow.setAttribute('aria-labelledby',`queryPromptTab${queryPromptsMode}`);
 queryPromptsNav.append(flow);renderQueryPromptFlow();positionQueryPromptsTabIndicator();
};
const renderQueryPromptFlow=()=>{
 const flow=queryPromptsNav.querySelector('.query-prompts-flow');if(!flow)return;
 flow.replaceChildren();flow.setAttribute('aria-labelledby',`queryPromptTab${queryPromptsMode}`);
 queryPromptFlowSteps[queryPromptsMode].forEach((step,index)=>{
  const section=document.createElement('section');section.className='query-prompts-step';
  const heading=document.createElement('div');heading.className='query-prompts-step-title';heading.innerHTML=`<span>${index+1}</span><strong>${escapeHtml(step.label)}</strong>`;
  const items=document.createElement('div');items.className='query-prompts-step-items';
  step.keys.forEach(key=>{const node=queryRetrievalPromptNodes.find(item=>item.key===key);if(node)items.append(createQueryPromptNodeButton(node,step.keys.length>1?(key.endsWith('_system')?'系统提示词':'提示词'):node.label));});
  section.append(heading,items);flow.append(section);
 });
};
const positionQueryPromptsTabIndicator=()=>{
 const tabs=queryPromptsNav.querySelector('.query-prompts-flow-tabs'),selected=tabs?.querySelector('[aria-selected="true"]'),indicator=tabs?.querySelector('.query-prompts-flow-tab-indicator');if(!tabs||!selected||!indicator)return;
 const textRange=document.createRange();textRange.selectNodeContents(selected);const textWidth=textRange.getBoundingClientRect().width;
 const width=Math.min(selected.offsetWidth,Math.ceil(textWidth)+12),transform=`translateX(${selected.offsetLeft+(selected.offsetWidth-width)/2}px)`;const indicatorWidth=`${width}px`;
 if(!tabs.dataset.ready){indicator.style.transition='none';indicator.style.transform=transform;indicator.style.width=indicatorWidth;requestAnimationFrame(()=>{indicator.style.removeProperty('transition');tabs.dataset.ready='true';});return;}
 indicator.style.transform=transform;indicator.style.width=indicatorWidth;
};
const changeQueryPromptMode=mode=>{
 if(queryPromptsMode===mode)return;
 saveActiveQueryPromptDraft();queryPromptsMode=mode;
 queryPromptsNav.querySelectorAll('.query-prompts-flow-tab').forEach(tab=>{
  const selected=tab.id===`queryPromptTab${mode}`;
  tab.setAttribute('aria-selected',String(selected));tab.tabIndex=selected?0:-1;
 });
 renderQueryPromptFlow();positionQueryPromptsTabIndicator();selectQueryPromptNode(queryPromptFlowSteps[mode][0].keys[0]);
};
const createQueryPromptNodeButton=(node,label=node.label)=>{
 const button=document.createElement('button');button.type='button';button.className='query-prompts-node';button.dataset.promptKey=node.key;button.textContent=label;button.onclick=()=>{saveActiveQueryPromptDraft();selectQueryPromptNode(node.key);};return button;
};
const queryPromptsChanged=()=>queryRetrievalPromptNodes.some(node=>(queryPromptsDraft[node.key]??queryPromptsDefaults[node.key])!==(queryPromptsSaved[node.key]??queryPromptsDefaults[node.key]));
const closeQueryPrompts=async()=>{
 if(queryPromptsDialog.dataset.closing==='true')return;
 if(queryPromptsChanged()){
  const discard=await new Promise(resolve=>{
   const finish=value=>{queryPromptsConfirmDialog.close();resolve(value);};
   queryPromptsConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick=()=>finish(false);
   queryPromptsConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick=()=>finish(true);
   queryPromptsConfirmDialog.oncancel=event=>{event.preventDefault();finish(false);};
   queryPromptsConfirmDialog.showModal();
  });
  if(!discard)return;
 }
 closePromptConfigDialog(queryPromptsDialog);
};
const openQueryPrompts=async()=>{
 queryPromptsStatus.textContent='正在读取配置…';queryPromptsDialog.showModal();
 try{
  const cfg=(await api('/myai/apijson/manager/app-config')).config||{};
  queryPromptsDefaults=cfg.query_retrieval_prompt_defaults||{};queryPromptsDefaultsEn=cfg.query_retrieval_prompt_defaults_en||{};queryPromptsSaved=cfg.query_retrieval_prompts||{};queryPromptsDraft={...queryPromptsSaved};queryPromptsLogToggle.checked=cfg.query_retrieval_log_prompts===true;
  const activeNode=queryRetrievalPromptNodes.find(node=>node.key===queryPromptsActive);
  if(queryPromptModes.includes(activeNode?.group))queryPromptsMode=activeNode.group;
  renderQueryPromptNavigation();
  queryPromptsActive=queryPromptsActive||queryPromptFlowSteps[queryPromptsMode][0].keys[0];
  selectQueryPromptNode(queryPromptsActive);queryPromptsStatus.textContent='';
 }catch(error){queryPromptsStatus.textContent='读取失败：'+error.message;}
};
const loadQueryPromptsLogSetting=async(config=null)=>{
 if(!config&&!Boolean(managerCurrentUser?.is_admin||(typeof managerCanAccessPermission==='function'&&managerCanAccessPermission('system:app-config'))))return;
 try{const cfg=config||((await api('/myai/apijson/manager/app-config')).config||{});queryPromptsLogToggle.checked=cfg.query_retrieval_log_prompts===true;queryPromptsLogToggle.disabled=false;}
 catch(error){queryPromptsLogStatus.textContent='打印设置读取失败，请刷新页面重试。';}
};
globalThis.loadQueryPromptsLogSetting=loadQueryPromptsLogSetting;
loadQueryPromptsLogSetting();
const managerLoadAppConfigWithPromptSetting=loadAppConfig;
loadAppConfig=async(...args)=>{const cfg=await managerLoadAppConfigWithPromptSetting(...args);if(cfg)loadQueryPromptsLogSetting(cfg);return cfg;};
queryPromptsLogToggle.addEventListener('change',async()=>{
 const enabled=queryPromptsLogToggle.checked;queryPromptsLogToggle.disabled=true;queryPromptsLogStatus.textContent='正在更新打印设置…';
 try{const result=await api('/myai/apijson/manager/app-config',{method:'PUT',body:JSON.stringify({query_retrieval_log_prompts:enabled})});queryPromptsLogToggle.checked=(result.config||{}).query_retrieval_log_prompts===true;queryPromptsLogStatus.textContent=queryPromptsLogToggle.checked?'已开启完整提示词日志。':'已关闭完整提示词日志。';}
 catch(error){queryPromptsLogToggle.checked=!enabled;queryPromptsLogStatus.textContent='更新失败：'+error.message;}
 finally{queryPromptsLogToggle.disabled=false;}
});
queryPromptsTextarea.addEventListener('input',()=>{queryPromptsDraft[queryPromptsActive]=queryPromptsTextarea.value;updateQueryPromptCharacterCount();queryPromptsStatus.textContent=queryPromptsChanged()?'有未保存的修改':'';});
queryPromptsDialog.querySelector('.query-prompts-save').onclick=async event=>{
 const button=event.currentTarget;queryPromptsDraft[queryPromptsActive]=queryPromptsTextarea.value;button.disabled=true;queryPromptsStatus.textContent='正在保存…';
 const overrides={};queryRetrievalPromptNodes.forEach(node=>{const value=queryPromptsDraft[node.key]??queryPromptsDefaults[node.key];if(value!==queryPromptsDefaults[node.key])overrides[node.key]=value;});
 try{const result=await api('/myai/apijson/manager/app-config',{method:'PUT',body:JSON.stringify({query_retrieval_prompts:overrides})});const cfg=result.config||{};queryPromptsDefaults=cfg.query_retrieval_prompt_defaults||queryPromptsDefaults;queryPromptsSaved=cfg.query_retrieval_prompts||{};queryPromptsDraft={...queryPromptsSaved};queryPromptsStatus.textContent='已保存；新请求会使用更新后的提示词。';selectQueryPromptNode(queryPromptsActive);}catch(error){queryPromptsStatus.textContent='保存失败：'+error.message;}finally{button.disabled=false;}
};
queryPromptsDialog.querySelector('.query-prompts-close').onclick=closeQueryPrompts;
queryPromptsDialog.addEventListener('cancel',event=>{event.preventDefault();closeQueryPrompts();});
queryRetrievalPromptCard.querySelector('.query-prompts-open').onclick=openQueryPrompts;
