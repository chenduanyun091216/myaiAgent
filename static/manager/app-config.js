let managerAppConfigDirty=false;
let managerAppConfigResetCookieKey=false;
let managerAvailableRagCollections=[];
let managerDefaultRagCollections=[];
const markManagerAppConfigDirty = event => {
  const target = event?.target;
  if (target?.closest?.('[data-app-config-autosave="true"]')) return;
  if (target?.closest?.('.manager-connection-card')) {
    if (target.name && target.form) target.form.dataset.connectionDirty = 'true';
    return;
  }
  managerAppConfigDirty = true;
};
appView.addEventListener('input',markManagerAppConfigDirty);
appView.addEventListener('change',markManagerAppConfigDirty);
const validateRagConfigOnSave=()=>{const topK=Number($('appRagTopK')?.value),topN=Number($('appRagLlmTopN')?.value),batchSize=Number($('appImportBatchSize')?.value),maxFileMb=Number($('appImportMaxFileMb')?.value),timeoutMinutes=Number($('appImportTimeoutMinutes')?.value);if(!Number.isInteger(topK)||topK<2||topK>50)throw new Error('RAG召回候选数必须在2到50之间');const maxTopN=Math.floor(topK/2);if(!Number.isInteger(topN)||topN<1||topN>maxTopN)throw new Error(`送入LLM条数必须在1到召回候选数的50% 之间（当前最多${maxTopN}条）`);if(!Number.isInteger(batchSize)||batchSize<1||batchSize>8)throw new Error('导入批次必须是1到8的整数');if(!Number.isInteger(maxFileMb)||maxFileMb<1||maxFileMb>200)throw new Error('文件上限必须是1到200 MB的整数');if(!Number.isInteger(timeoutMinutes)||timeoutMinutes<1||timeoutMinutes>10)throw new Error('最长处理时间必须是1到10分钟的整数');};
const saveManagerAppConfig=async()=>{validateRagConfigOnSave();const payload={rag_collection:$('appRagCollections').value.split(/\n|,/).map(v=>v.trim()).filter(Boolean),cors_allowed_origins:$('appCorsAllowedOrigins').value.split(/\n|,/).map(v=>v.trim()).filter(Boolean),proxy_routes:JSON.parse($('appProxyRoutes').value||'[]'),cookie_aes_key:$('appCookieKey').value,cookie_aes_key_reset:managerAppConfigResetCookieKey,system_prompt:$('appSystemPrompt').value,rag_top_k:$('appRagTopK').value,rerank_enabled:$('appRerankEnabled').checked,rag_llm_top_n:$('appRagLlmTopN').value,llm_temperature:$('appTemperature').value,llm_top_p:$('appTopP').value,privacy_enabled:$('appPrivacy').checked,agent_studio_default_engine:$('appAgentStudioDefaultEngine')?.value,manager_chat_rewrite_enabled:$('appManagerChatRewrite').checked,manager_chat_answer_validation_enabled:$('appManagerChatAnswerValidation').checked,manager_chat_tokens_per_second:$('appManagerChatTokensPerSecond').value,import_batch_size:$('appImportBatchSize').value,import_max_file_bytes:Number($('appImportMaxFileMb').value)*1048576,import_task_timeout:Number($('appImportTimeoutMinutes').value)*60};await api('/myai/apijson/manager/app-config',{method:'PUT',body:JSON.stringify(payload)});$('appCookieKey').value='';managerChatRewriteEnabled=payload.manager_chat_rewrite_enabled;managerChatSqlMode=payload.manager_chat_sql_mode;managerChat.sqlMode=managerChatSqlMode;managerChatTokensPerSecond=Math.max(1,Number(payload.manager_chat_tokens_per_second)||100);managerAppConfigResetCookieKey=false;managerAppConfigDirty=false;};
const addManagerConfigRestoreButtons=()=>{document.querySelectorAll('#view-app-config .app-config-card').forEach(card=>{if(card.dataset.noConfigRestore==='true'||card.querySelector('.app-config-restore'))return;const button=document.createElement('button');button.type='button';button.className='app-config-restore';button.textContent='恢复默认';button.dataset.configRestore='1';card.append(button);});};
const restoreManagerConfigCard=card=>{const set=(id,value)=>{const input=$(id);if(input)input.value=value;};if($('appRagCollections')&&card.contains($('appRagCollections'))){set('appRagCollections',managerDefaultRagCollections.join('\n'));}else if($('appCorsAllowedOrigins')&&card.contains($('appCorsAllowedOrigins'))){set('appCorsAllowedOrigins','');}else if($('appProxyRoutes')&&card.contains($('appProxyRoutes'))){setProxyRoutes([]);}else if($('appCookieKey')&&card.contains($('appCookieKey'))){set('appCookieKey','');managerAppConfigResetCookieKey=true;}else if($('appSystemPrompt')&&card.contains($('appSystemPrompt'))){set('appSystemPrompt','');}else if($('appRagTopK')&&card.contains($('appRagTopK'))){set('appRagTopK','20');set('appTemperature','0.7');set('appTopP','1');}else if($('appPrivacy')&&card.contains($('appPrivacy'))){$('appPrivacy').checked=true;}else if($('appRerankEnabled')&&card.contains($('appRerankEnabled'))){$('appRerankEnabled').checked=true;set('appRagLlmTopN','8');}else if($('appManagerChatStream')&&card.contains($('appManagerChatStream'))){$('appManagerChatAnswerValidation').checked=true;$('appManagerChatStream').checked=managerChatStreamEnabled;set('appManagerChatTokensPerSecond',String(managerChatTokensPerSecond));}else if($('appImportBatchSize')&&card.contains($('appImportBatchSize'))){set('appImportBatchSize','4');set('appImportMaxFileMb','20');set('appImportTimeoutMinutes','5');}if(card.querySelector('.scope-editor'))card.querySelectorAll('.scope-editor').forEach(editor=>{const hidden=editor.querySelector('textarea'),rows=editor.querySelector('.scope-rows');rows.replaceChildren();(hidden.value?hidden.value.split('\n'):[]).forEach(value=>editor._addScope(value,false));});managerAppConfigDirty=true;};
appView.addEventListener('click',event=>{const button=event.target.closest('[data-config-restore]');if(button)restoreManagerConfigCard(button.closest('.app-config-card'));});
const managerSwitchView=switchView;
switchView = async (name, ...args) => {
  if (name === 'app-config' && document.querySelector('#view-app-config')?.classList.contains('active')
      && document.querySelector('#view-app-config [data-manager-app-config-tab][aria-selected="true"]')) return;
  if (name !== 'app-config') {
    const pending = '.manager-connection-card form[data-connection-dirty="true"]';
    if (document.querySelector(pending) && !await uiConfirm('连接表单尚未保存。确定放弃本次编辑并离开？')) return;
    if (managerAppConfigDirty) {
      if (await uiConfirm('应用配置有未保存的修改。点击“确定”保存后离开，点击“取消”放弃修改并离开。')) {
        try { await saveManagerAppConfig(); }
        catch (error) { uiAlert(error.message); return; }
      } else {
        managerAppConfigDirty = false;
        managerAppConfigResetCookieKey = false;
        if (!await loadAppConfig()) return;
      }
    }
    if (document.querySelector(pending)) {
      for (const form of document.querySelectorAll(pending)) delete form.dataset.connectionDirty;
    }
  }
  return managerSwitchView(name, ...args);
};
window.addEventListener('beforeunload', event => {
  if (managerAppConfigDirty || document.querySelector('.manager-connection-card form[data-connection-dirty="true"]')) {
    event.preventDefault();
    event.returnValue = '';
  }
});
const appConfigGridContainer=appView.querySelector('.app-config-grid'),retainedImportBatchCard=appConfigGridContainer?.querySelector('.import-batch-card');if(appConfigGridContainer){appConfigGridContainer.innerHTML='<article class="template-card app-config-card"><h3>向量collection策略</h3><p class="hint">添加允许Chat检索的向量collection，可按知识域拆分。</p><div class="scope-editor" data-scope="rag"><div class="rag-collection-summary" aria-live="polite"></div><div class="rag-collection-picker"><button type="button" class="small-btn secondary scope-add rag-collection-trigger">＋ 选择collection</button><div id="appRagCollectionOptions" class="rag-collection-menu" role="group" aria-label="现有向量collection" hidden></div></div><div class="scope-rows" hidden></div><textarea id="appRagCollections" hidden></textarea></div></article><article class="template-card app-config-card"><h3>接口安全</h3><p class="hint">用于Cookie和接口AES加密。修改后旧的加密Cookie将失效。</p><label>Cookie/接口AES加密密钥</label><div class="secret-field"><input id="appCookieKey" type="text" autocomplete="off" spellcheck="false" style="-webkit-text-security:disc"></div></article><article class="template-card app-config-card"><h3>系统提示词</h3><p class="hint">仅注入 <code>/myai/apijson/llm/chat</code> 与 <code>/simple_chat</code>，用于统一约束输出风格和安全边界。</p><textarea id="appSystemPrompt" class="app-system-prompt" placeholder="输入系统级提示词"></textarea></article><article class="template-card app-config-card"><h3>模型参数</h3><p class="hint">控制向量检索数量和普通对话接口的生成参数。</p><div class="app-config-fields"><div><label>RAG Top-K</label><input id="appRagTopK" type="number" min="1" max="20"></div><div><label>LLM温度</label><input id="appTemperature" type="number" min="0" max="2" step="0.1"></div><div><label>LLM Top-P</label><input id="appTopP" type="number" min="0" max="1" step="0.05"></div></div><p class="config-note">Top-K越大召回内容越多；温度越高回答越有发散性。</p></article><article class="template-card app-config-card"><h3>隐私保护</h3><p class="hint">开启后，查询结果中的手机号、座机、身份证号、地址门牌等敏感信息会自动脱敏，以星号替换部分内容。</p><label class="app-config-check data-switch-label"><span>启用敏感信息脱敏</span><input id="appPrivacy" type="checkbox" role="switch"><i class="data-switch-control" aria-hidden="true"></i></label><p class="config-note">仅影响查询结果展示，不会修改数据库原始数据。</p></article>';if(retainedImportBatchCard)appConfigGridContainer.append(retainedImportBatchCard);}
const corsConfigCard=document.createElement('article');corsConfigCard.className='template-card app-config-card';corsConfigCard.innerHTML='<h3>CORS跨域访问</h3><p class="hint">逐条添加允许的来源，支持 *。</p><label>允许的来源（Origin）</label><div class="scope-editor" data-scope="cors"><div class="scope-rows"></div><button type="button" class="small-btn secondary scope-add">＋ 添加来源</button><textarea id="appCorsAllowedOrigins" hidden></textarea></div>';appView.querySelector('.app-config-grid')?.append(corsConfigCard);
const proxyConfigCard=document.createElement('article');proxyConfigCard.className='template-card app-config-card proxy-route-card';proxyConfigCard.innerHTML='<h3>接口转发</h3><p class="hint">配置请求地址与目标地址（默认HTTP）。验证登录后转发，保留方法、请求体和查询参数；请求地址不能覆盖管理台，也不能与目标地址同主机同端口。</p><div class="proxy-route-editor"><div class="proxy-route-rows manager-scrollbars"></div><button type="button" class="small-btn secondary proxy-route-add">＋ 添加转发规则</button><textarea id="appProxyRoutes" hidden></textarea></div>';appView.querySelector('.app-config-grid')?.append(proxyConfigCard);const proxyRouteStyle=document.createElement('style');proxyRouteStyle.textContent='.proxy-route-card{grid-column:1 / -1}.proxy-route-editor{display:flex;min-height:0;flex-direction:column;gap:10px;overflow:hidden}.proxy-route-rows{display:grid;height:calc(3 * var(--proxy-route-row-height, 32px) + 2 * 8px);align-content:start;gap:8px;overflow-y:auto;padding-right:4px;min-height:0}.proxy-route-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 32px;gap:8px;align-items:center}.proxy-route-row input{min-width:0}.proxy-route-editor .proxy-route-add{align-self:flex-start}@media(max-width:760px){.proxy-route-row{grid-template-columns:minmax(0,1fr) 32px}.proxy-route-row input[data-route=\"upstream\"]{grid-column:1;grid-row:2}.proxy-route-row .scope-remove{grid-column:2;grid-row:1 / span 2}.proxy-route-rows{--proxy-route-row-height:72px}}';document.head.append(proxyRouteStyle);
const rerankCard=document.createElement('article');rerankCard.className='template-card app-config-card';rerankCard.innerHTML='<h3>RAG重排序</h3><p class="hint">reranker模型重排</p><label class="app-config-check data-switch-label"><span>启用Rerank</span><input id="appRerankEnabled" type="checkbox" role="switch"><i class="data-switch-control" aria-hidden="true"></i></label><div class="app-config-fields"><div data-rerank-recall></div><div><label>送入LLM条数</label><input id="appRagLlmTopN" type="number" min="1" max="25"></div></div><p class="config-note">候选不足时按实际命中数送入；送入LLM条数最多为召回候选数的50%。</p>';const privacyCard=appView.querySelector('.app-config-card:last-child');privacyCard?.before(rerankCard);const ragTopField=$('appRagTopK')?.closest('div');if(ragTopField){ragTopField.querySelector('label').textContent='召回候选数';ragTopField.querySelector('input').min='2';ragTopField.querySelector('input').max='50';rerankCard.querySelector('[data-rerank-recall]').replaceWith(ragTopField);}const modelCard=$('appTemperature')?.closest('.app-config-card');if(modelCard){modelCard.querySelector('.hint').textContent='控制普通对话接口的生成随机性与采样范围。';modelCard.querySelector('.config-note').textContent='温度越高回答越有发散性；Top-P越小采样越集中。';}ensureManagerChatOutputConfig();
appView.querySelector('[data-scope="rag"]')?.closest('.app-config-card')?.querySelector('.hint')?.replaceChildren('点击选择collection，每次打开都会刷新列表；已配置的collection会保持勾选。');
const cookieKeyInput=$('appCookieKey');if(cookieKeyInput){cookieKeyInput.placeholder='留空保持当前密钥；输入新密钥以轮换';cookieKeyInput.autocomplete='off';cookieKeyInput.addEventListener('input',()=>{managerAppConfigResetCookieKey=false;});}
const appConfigIconPaths={'群聊 A宝设置':'<circle cx="9" cy="8" r="3"/><path d="M3 19v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2M16 5a3 3 0 0 1 0 6m5 8v-2a4 4 0 0 0-3-3.9"/>','数据库表策略':'<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9h16M4 14h16M9 4v16M15 4v16"/>','向量collection策略':'<path d="m12 3 8 4.5-8 4.5-8-4.5L12 3Z"/><path d="m4 12 8 4.5 8-4.5M4 16.5l8 4.5 8-4.5"/>','接口安全':'<path d="M12 3 19 6v5c0 4.4-2.9 8-7 10-4.1-2-7-5.6-7-10V6l7-3Z"/><path d="m9 12 2 2 4-4"/>','系统提示词':'<path d="M5 5.5h14A1.5 1.5 0 0 1 20.5 7v8a1.5 1.5 0 0 1-1.5 1.5H11l-4.5 3v-3H5A1.5 1.5 0 0 1 3.5 15V7A1.5 1.5 0 0 1 5 5.5Z"/><path d="M7 9h10M7 12.5h6"/>','模型参数':'<path d="M4 7h16M4 12h16M4 17h16"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="11" cy="17" r="2"/>','CORS跨域访问':'<circle cx="12" cy="12" r="8.5"/><path d="M3.8 9h16.4M3.8 15h16.4M12 3.5c2.2 2.3 3.3 5.1 3.3 8.5s-1.1 6.2-3.3 8.5c-2.2-2.3-3.3-5.1-3.3-8.5S9.8 5.8 12 3.5Z"/>','接口转发':'<circle cx="6" cy="12" r="2"/><circle cx="18" cy="7" r="2"/><circle cx="18" cy="17" r="2"/><path d="m8 11 8-3M8 13l8 3"/>','RAG重排序':'<path d="M5 6h14M5 12h10M5 18h6"/><path d="m16 10 3 2-3 2"/>','智能对话':'<path d="M5 5.5h10A2.5 2.5 0 0 1 17.5 8v4A2.5 2.5 0 0 1 15 14.5H9l-4 3v-3.2A2.5 2.5 0 0 1 2.5 12V8A2.5 2.5 0 0 1 5 5.5Z"/><path d="M17 9h2a2.5 2.5 0 0 1 2.5 2.5v3.5A2.5 2.5 0 0 1 19 17.5h-1v2l-3-2"/>','Chat引擎提示词':'<path d="M12 3v4M12 17v4M3 12h4m10 0h4"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.6"/>','查询检索提示词':'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5M8 10h5M8 13h3"/>','SQLAI提示词':'<ellipse cx="12" cy="5" rx="7" ry="2.5"/><path d="M5 5v6c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V5M5 11v6c0 1.4 3.1 2.5 7 2.5 1.5 0 2.9-.2 4-.6"/><path d="m15 17 2 2 4-4"/>','A宝提示词':'<rect x="4" y="7" width="16" height="13" rx="4"/><path d="M12 3v4M8 20v2m8-2v2M2 12h2m16 0h2"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/><path d="M9 16h6"/>','隐私保护':'<path d="M12 3 19 6v5c0 4.4-2.9 8-7 10-4.1-2-7-5.6-7-10V6l7-3Z"/><path d="m9 9 6 6M15 9l-6 6"/>','第三方接口安全策略':'<path d="M12 3 19 6v5c0 4.4-2.9 8-7 10-4.1-2-7-5.6-7-10V6l7-3Z"/><circle cx="12" cy="11" r="2.2"/><path d="M12 13.2V16"/>','文档导入配置':'<path d="M6 4h9l3 3v13H6z"/><path d="M15 4v4h4M12 11v6M9 14l3 3 3-3"/>'};
const decorateManagerAppConfigIcons=()=>{appView.querySelectorAll('.app-config-card h3').forEach(title=>{if(title.querySelector('.app-config-title-icon'))return;const icon=document.createElement('span'),label=document.createElement('span'),name=title.textContent.trim();icon.className='app-config-title-icon';icon.setAttribute('aria-hidden','true');icon.innerHTML=`<svg viewBox="0 0 24 24" focusable="false">${appConfigIconPaths[name]||'<circle cx="12" cy="12" r="8"/><path d="M12 8v8M8 12h8"/>'}</svg>`;label.className='app-config-title-label';label.textContent=name;title.replaceChildren(icon,label);});};
function initManagerScopeEditor(editor,{onChange=markManagerAppConfigDirty,overlayRoot=document.getElementById("shell")}={}){
const rows=editor.querySelector(".scope-rows");if(rows)rows.classList.add("manager-scrollbars");const hidden=editor.querySelector("textarea"),isRag=editor.dataset.scope==="rag",addButton=editor.querySelector(".scope-add");
if(isRag){
const picker=editor.querySelector(".rag-collection-picker"),menu=editor.querySelector(".rag-collection-menu"),summary=editor.querySelector(".rag-collection-summary"),card=editor.closest(".app-config-card"),trigger=addButton;
overlayRoot.append(menu);
const listeners=new AbortController();
const embedded=overlayRoot.tagName==="DIALOG";
let availableCollections=[];
const selectedValues=()=>hidden.value.split(/\n|,/).map(value=>value.trim()).filter(Boolean);
const updateSummary=()=>{const names=selectedValues();summary.replaceChildren();summary.title=names.join("、");if(!names.length){summary.textContent="尚未选择collection";return;}const count=document.createElement("span");count.className="rag-collection-summary-count";count.textContent="已选择"+names.length+"个：";summary.append(count);names.forEach(name=>{const chip=document.createElement("span");chip.className="rag-collection-chip";chip.append(document.createTextNode(name));const remove=document.createElement("button");remove.type="button";remove.className="rag-collection-remove";remove.setAttribute("aria-label","移除collection "+name);remove.title="移除"+name;remove.innerHTML='<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3.5 3.5l5 5m0-5-5 5"/></svg>';remove.addEventListener("click",()=>{hidden.value=selectedValues().filter(value=>value!==name).join("\n");updateSummary();onChange();});chip.append(remove);summary.append(chip);});};
const renderCollections=collections=>{
menu.replaceChildren();
const selected=selectedValues(),available=new Set(collections.map(item=>item.name)),items=collections.map(item=>({...item}));
selected.filter(name=>!available.has(name)).forEach(name=>items.push({name,document_count:null,missing:true}));
if(!items.length){const empty=document.createElement("div");empty.className="rag-collection-empty";empty.textContent="当前没有可用collection";menu.append(empty);return;}
items.forEach(item=>{
const label=document.createElement("label");label.className="rag-collection-option";
const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.checked=selected.includes(item.name);checkbox.setAttribute("aria-label",item.name+(item.missing?"，当前collection不存在":""));
const name=document.createElement("span");name.className="rag-collection-name";name.textContent=item.name;
label.append(checkbox,name);
if(item.document_count!==null&&item.document_count!==undefined){const count=document.createElement("span");count.className="rag-collection-count";count.textContent=String(item.document_count)+"个文档";label.append(count);}
if(item.missing){const status=document.createElement("span");status.className="rag-collection-missing";status.textContent="当前不存在";label.append(status);}
checkbox.addEventListener("change",()=>{
const names=selectedValues(),next=new Set(names);
if(checkbox.checked)next.add(item.name);else next.delete(item.name);
hidden.value=[...next].join("\n");updateSummary();onChange();
if(item.missing&&!checkbox.checked)checkbox.disabled=true;
});
menu.append(label);
});
};
const closePicker=()=>{
picker._requestId=(picker._requestId||0)+1;trigger.setAttribute("aria-expanded","false");card?.classList.remove("rag-picker-open");picker.classList.remove("opens-up");
if(picker._positionMenu){window.removeEventListener("scroll",picker._positionMenu,embedded);window.removeEventListener("resize",picker._positionMenu);picker._positionMenu=null;}
if(menu.hidden||menu.classList.contains("manager-dropdown-closing"))return;
const finish=()=>{menu.hidden=true;menu.removeAttribute("aria-hidden");};
if(window.closeManagerDropdown)window.closeManagerDropdown(menu,finish);else finish();
};
editor._addScope=value=>{
const names=selectedValues();if(value&&!names.includes(value))names.push(value);hidden.value=names.join("\n");updateSummary();
if(!menu.hidden)renderCollections(availableCollections);
};
trigger.textContent="＋ 选择collection";trigger.setAttribute("aria-controls",menu.id||"appRagCollectionOptions");trigger.setAttribute("aria-expanded","false");
trigger.onclick=async()=>{
if(!menu.hidden&&!menu.classList.contains("manager-dropdown-closing")){closePicker();return;}
if(window.cancelManagerDropdownClose)window.cancelManagerDropdownClose(menu);
menu.hidden=false;menu.removeAttribute("aria-hidden");trigger.setAttribute("aria-expanded","true");card?.classList.add("rag-picker-open");
const positionMenu=()=>{
if(menu.hidden)return;
const rect=trigger.getBoundingClientRect(),bounds=embedded?overlayRoot.getBoundingClientRect():{left:0,top:0};
const opensUp=window.innerHeight-rect.bottom<250&&rect.top>250;picker.classList.toggle("opens-up",opensUp);
const width=Math.min(280,window.innerWidth-48),left=Math.max(12,Math.min(rect.left,window.innerWidth-width-12));
menu.style.left=(left-bounds.left-(embedded?overlayRoot.clientLeft:0))+"px";
menu.style.top=((opensUp?Math.max(0,rect.top-menu.offsetHeight-6):rect.bottom+6)-bounds.top-(embedded?overlayRoot.clientTop:0))+"px";
};
window.addEventListener("scroll",positionMenu,{passive:true,capture:embedded});window.addEventListener("resize",positionMenu);picker._positionMenu=positionMenu;
menu.setAttribute("aria-busy","true");menu.replaceChildren();const loading=document.createElement("div");loading.className="rag-collection-empty";loading.textContent="正在刷新collection列表…";menu.append(loading);positionMenu();
const requestId=(picker._requestId||0)+1;picker._requestId=requestId;
try{
const data=await api("/myai/apijson/chromadb/collections",{method:"POST",body:"{}"});
if(menu.hidden||picker._requestId!==requestId)return;
availableCollections=(data.collections||[]).map(item=>({name:String(item.name||""),document_count:Number(item.document_count||0)})).filter(item=>item.name);
if(!embedded)managerAvailableRagCollections=availableCollections;
renderCollections(availableCollections);positionMenu();
}catch(error){
if(!menu.hidden&&picker._requestId===requestId){const message=document.createElement("div");message.className="rag-collection-empty";message.textContent="刷新失败："+error.message;menu.replaceChildren(message);}
}finally{if(picker._requestId===requestId)menu.removeAttribute("aria-busy");}
};
const handleEscape=event=>{if(event.key==="Escape"&&!menu.hidden){event.preventDefault();closePicker();trigger.focus();}};
picker.addEventListener("keydown",handleEscape);
menu.addEventListener("keydown",handleEscape);
document.addEventListener("click",event=>{if(!picker.contains(event.target)&&!menu.contains(event.target)&&!menu.hidden)closePicker();},{signal:listeners.signal});
editor._closeScope=closePicker;
editor._disposeScope=()=>{closePicker();listeners.abort();menu.remove();};
updateSummary();
return;
}
const sync=()=>{hidden.value=[...rows.querySelectorAll("input")].map(control=>control.value.trim()).filter(Boolean).join("\n");onChange();};
const add=(value,focus=true)=>{const row=document.createElement("div");row.className="scope-row";row.innerHTML='<input type="text" placeholder="'+(editor.dataset.scope==="cors"?"https://app.example.com:8443":"输入名称")+'" value=""><button type="button" class="scope-remove" aria-label="删除策略">×</button>';const control=row.querySelector("input");control.value=value||"";control.oninput=()=>{hidden.value=[...rows.querySelectorAll("input")].map(input=>input.value.trim()).filter(Boolean).join("\n");};row.querySelector(".scope-remove").onclick=()=>{row.remove();sync();};rows.append(row);if(focus)control.focus();};
editor._addScope=add;addButton.textContent=editor.dataset.scope==="cors"?"＋ 添加来源":"＋ 添加策略";addButton.onclick=()=>add("");
}
appView.querySelectorAll(".scope-editor").forEach(editor=>initManagerScopeEditor(editor));
function syncProxyRoutes(){const rows=document.querySelector('#view-app-config .proxy-route-rows');$('appProxyRoutes').value=JSON.stringify([...rows.querySelectorAll('.proxy-route-row')].map(row=>({request_route:row.querySelector('[data-route="request"]').value.trim(),upstream_route:row.querySelector('[data-route="upstream"]').value.trim()})).filter(route=>route.request_route||route.upstream_route));markManagerAppConfigDirty();}
function setProxyRoutes(routes){const rows=document.querySelector('#view-app-config .proxy-route-rows');rows.replaceChildren();(Array.isArray(routes)?routes:[]).forEach(route=>addProxyRoute(route.request_route,route.upstream_route,false));$('appProxyRoutes').value=JSON.stringify(routes||[]);}
function addProxyRoute(requestRoute='',upstreamRoute='',focus=true){const rows=document.querySelector('#view-app-config .proxy-route-rows'),row=document.createElement('div');row.className='proxy-route-row';row.innerHTML='<input data-route="request" type="text" placeholder="http://localhost:9000/example" aria-label="请求路由"><input data-route="upstream" type="text" placeholder="23.45.66.122:18080/zhuanfa/jsonapi" aria-label="映射路由"><button type="button" class="scope-remove" aria-label="删除转发规则">×</button>';row.querySelector('[data-route="request"]').value=requestRoute||'';row.querySelector('[data-route="upstream"]').value=upstreamRoute||'';row.querySelectorAll('input').forEach(input=>input.addEventListener('input',syncProxyRoutes));row.querySelector('.scope-remove').onclick=()=>{row.remove();syncProxyRoutes();};rows.append(row);if(focus)row.querySelector('[data-route="request"]').focus();}
proxyConfigCard.querySelector('.proxy-route-add').onclick=()=>addProxyRoute();
async function loadAppConfig(){try{const data=await api('/myai/apijson/manager/app-config');const cfg=data.config||{};managerDefaultRagCollections=cfg.rag_collection_default||[];$('appRagCollections').value=(cfg.rag_collection||[]).join('\n');$('appCorsAllowedOrigins').value=(cfg.cors_allowed_origins||[]).join('\n');setProxyRoutes(cfg.proxy_routes||[]);appView.querySelectorAll('.scope-editor').forEach(editor=>{const hidden=editor.querySelector('textarea'),rows=editor.querySelector('.scope-rows');rows.replaceChildren();(hidden.value?hidden.value.split('\n'):[]).forEach(value=>editor._addScope(value,false));});$('appCookieKey').value='';$('appCookieKey').placeholder=cfg.cookie_aes_key_configured?'已配置，留空保持当前密钥':'未配置，请输入密钥';$('appSystemPrompt').value=cfg.system_prompt||'';$('appRagTopK').value=cfg.rag_top_k??20;$('appRerankEnabled').checked=cfg.rerank_enabled!==false;$('appRagLlmTopN').value=cfg.rag_llm_top_n??8;$('appTemperature').value=cfg.llm_temperature??0.7;$('appTopP').value=cfg.llm_top_p??1;$('appPrivacy').checked=cfg.privacy_enabled!==false;$('appImportBatchSize').value=cfg.import_batch_size??4;$('appImportMaxFileMb').value=Math.floor((cfg.import_max_file_bytes??52428800)/1048576);$('appImportTimeoutMinutes').value=Math.floor((cfg.import_task_timeout??300)/60);return cfg;}catch(error){uiAlert(error.message);return null;}}
document.querySelector('#saveAppConfig')?.addEventListener('click',async()=>{const payload={rag_collection:$('appRagCollections').value.split(/\n|,/).map(v=>v.trim()).filter(Boolean),cookie_aes_key:$('appCookieKey').value,system_prompt:$('appSystemPrompt').value,rag_top_k:$('appRagTopK').value,rerank_enabled:$('appRerankEnabled').checked,rag_llm_top_n:$('appRagLlmTopN').value,llm_temperature:$('appTemperature').value,llm_top_p:$('appTopP').value,privacy_enabled:$('appPrivacy').checked};try{await api('/myai/apijson/manager/app-config',{method:'PUT',body:JSON.stringify(payload)});}catch(error){uiAlert(error.message);}});if(managerCurrentUser?.is_admin)loadAppConfig();
const loadManagerAppConfigBase=loadAppConfig;loadAppConfig=async()=>{const cfg=await loadManagerAppConfigBase();if(!cfg)return null;const stream=$('appManagerChatStream'),speed=$('appManagerChatTokensPerSecond'),rewrite=$('appManagerChatRewrite'),answerValidation=$('appManagerChatAnswerValidation');if(answerValidation)answerValidation.checked=cfg.manager_chat_answer_validation_enabled===true;if(rewrite){rewrite.checked=cfg.manager_chat_rewrite_enabled!==false;managerChatRewriteEnabled=rewrite.checked;}if(stream){stream.checked=cfg.manager_chat_stream_enabled!==false;managerChatStreamEnabled=stream.checked;}if(speed){speed.value=cfg.manager_chat_tokens_per_second??100;managerChatTokensPerSecond=Math.max(1,Number(speed.value)||100);}return cfg;};document.querySelector('#saveAppConfig')?.addEventListener('click',async event=>{if(!$('appManagerChatStream')||!$('appManagerChatTokensPerSecond'))return;event.preventDefault();event.stopImmediatePropagation();const button=event.currentTarget;if(!await uiConfirm('确认保存应用配置吗？'))return;try{await saveManagerAppConfig();window.ManagerActionFeedback?.success(button,'配置已保存');}catch(error){uiAlert(error.message);}},true);

const usageTitle=document.querySelector('.usage-head h3');if(usageTitle)usageTitle.textContent='近14日大模型使用量';
function ensureManagerChatOutputConfig(){if($('appManagerChatRewrite'))return;const card=document.createElement('article');card.className='template-card app-config-card';card.innerHTML='<h3>智能对话</h3><p class="hint">控制问题改写与输出；关闭校验后跳过事实校验、修订及兜底。</p><div class="app-config-fields manager-chat-fields"><label class="app-config-check data-switch-label"><span>启用改写</span><input id="appManagerChatRewrite" type="checkbox" role="switch"><i class="data-switch-control" aria-hidden="true"></i></label><label class="app-config-check data-switch-label"><span>开启校验</span><input id="appManagerChatAnswerValidation" type="checkbox" role="switch"><i class="data-switch-control" aria-hidden="true"></i></label><div><label>非流式速度（token/秒）</label><input id="appManagerChatTokensPerSecond" type="number" min="1" max="1000" step="1"></div></div><input id="appManagerChatStream" type="checkbox" hidden>' ;document.querySelector('#view-app-config .app-config-card:last-child')?.before(card);}
ensureManagerChatOutputConfig();
