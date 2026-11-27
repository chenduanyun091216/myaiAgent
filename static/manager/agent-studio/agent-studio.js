(() => {
  const base = '/myai/apijson/manager/agent-studio';
  const toolNames = {knowledge_search:'知识库检索', read_only_sql:'只读数据查询', read_only_data_query:'只读数据查询', format_sql:'SQL格式化', inspect_json:'JSON数据检查', calculate:'安全计算', current_datetime:'当前日期时间', generate_document:'生成文档', generate_spreadsheet:'生成表格', transform_json:'JSON转换', process_text:'文本处理', calculate_date:'日期计算', search_my_files:'搜索我的文件', read_my_file:'读取我的文件', ocr_my_files:'OCR识别我的图片和文档', list_my_workflows:'查看我的工作流', inspect_my_workflow:'查看工作流结构', list_my_scheduled_tasks:'查看我的定时任务', list_my_data_strategies:'查看我的数据策略', search_my_templates:'搜索我的提示词模板'};
  const systemAgents = [
    {id:'system:smart-report',name:'智能报告',agent_type:'dialogue',runtime_engine:'builtin',model:'平台内置',description:'使用平台内置能力生成业务报告。',instructions:'系统指令由平台内置能力维护；当前页面提供只读说明。',tools:[],collections:[],is_system:true},
    {id:'system:chat-agent',name:'ChatAgent',agent_type:'dialogue',runtime_engine:'chat',model:'平台内置',description:'默认纯 Chat 对话，可在输入框切换为 Agent+工具。',instructions:'平台内置通用对话助手。',tools:[],collections:[],is_system:true},
    {id:'system:work-agent',name:'WorkAgent',agent_type:'work',runtime_engine:'builtin',model:'平台内置',description:'点击进入个人示例项目，体验工作模式。',instructions:'系统为每位用户提供独立工作区和示例文件。',tools:[],collections:[],is_system:true},
  ];
  const systemAgentIconPaths = {
    'system:smart-report':'shared/icons/documents',
    'system:chat-agent':'shared/icons/chat-assistant',
    'system:work-agent':'chat/avatar-assistant',
  };
  const agentScenarioDescriptions = {
    'system:smart-report':{type:'报告分析',summary:'依据模板管理中的提示词，逐一分析各组织报告，归纳优势、劣势等结论，便于快速浏览组织表现。',subject:'各组织的报告数据与评价，按组织分别分析。',basis:'使用模板管理中的提示词，统一分析维度与总结要求。',result:'按组织归纳优势、劣势与报告重点，便于阅读和比较。',highlights:['组织维度分析','模板提示词驱动','优势 / 劣势归纳'],endpoint:'/myai/apijson/templates/chat'},
  };
  let agents = [];
  let collections = [];
  let tools = [];
  const isCustomTool = id => String(id).startsWith('custom_');
  let defaultEngine = 'agent';
  let activeAgentId = '';
  let activeAgentTab = 'system';
  let activeAgentDirty = false;
  let chatAgentMessages = [];
  const chatAgentMessagesByTarget = new Map();
  const chatAgentPendingFilesByTarget = new Map();
  let chatAgentTargetId = '';
  let chatAgentTarget = null;
  let chatAgentPreviousState = null;
  let chatAgentEngine = 'chat';
  let chatAgentSending = false;
  let chatAgentTools = [];
  let chatAgentCollections = [];
  let chatAgentToolsInitialized = false;
  let chatAgentLayoutTimer = 0;
  let chatAgentToolRectsBeforeOpen = new Map();
  const chatAgentFileToolIds = new Set(['generate_document', 'generate_spreadsheet']);
  const chatAgentSupportedFileTypes = new Set(['docx','pptx','xls','xlsx','xlsm','pdf','md','markdown','txt','csv','json','log','xml','html','htm','css','js','py','java','go','rs','bash','c','cc','conf','cpp','h','hpp','ini','sh','sql','toml','ts','tsx','vue','yaml','yml','png','jpg','jpeg','gif','webp','bmp','tif','tiff','heic','heif']);
  let trialRunSequence = 0;
  let agentsLoaded = false;
  let selectedProjectHandle = null;
  let selectedProjectFiles = null;
  let selectedProjectName = '';
  let pendingProjectImportAgentId = '';
  let workAgent = null;
  let workServerOnly = false;
  let activeWorkConversationId = '';
  let workConversations = [];
  let workFiles = [];
  let workIsSending = false;
  let workPendingFiles = [];
  let workIsStopping = false;
  let workCanStop = false;
  let workStopRequested = false;
  let workRunController = null;
  let workRunningConversationId = '';
  let workBatchMode = false;
  let workSelectedConversationIds = [];
  let workHistoryBusy = false;
  let workConversationMenuCleanup = null;
  let workSyncPromise = null;
  let workManualUploadPromise = null;
  let workUploadDirectory = '';
  let workspaceDrag = null;
  let workDownloadAllPromise = null;
  let workDownloadedFiles = new Map();
  let workSyncTimer = null;
  let workClosing = false;
  let workWorkspaceProgress = null;
  let workbenchPageEnterAnimation = null;
  let workbenchCloseButtonOpenPending = false;
  const workbenchCloseButtonAnimations = new WeakSet();
  let workLocalCache = new Map();
  let workSyncBaseline = new Map();
  let workLastFullScan = 0;
  let workServerRevision = '';
  let workDirectoryState = null;
  let workToolCatalog = [];
  let workSyncConflicts = new Map();

  const el = id => document.getElementById(id);
  const setText = (id, value) => { const node=el(id); if(node) node.textContent=String(value ?? ''); };
  function renderAgentScenarioIntroduction(agent) {
    const scenario=agentScenarioDescriptions[agent?.id]||null;
    const isScenario=Boolean(scenario);
    el('agentStudioScenarioIntro').hidden=!isScenario;
    el('agentStudioQuestionField').hidden=isScenario;
    el('agentStudioRunActions').hidden=isScenario;
    el('agentStudioOutputSection').hidden=isScenario;
    el('agentStudioTraceSection').hidden=true;
    el('agentStudioTestDescription').hidden=isScenario;
    setText('agentStudioTestTitle',isScenario?'场景介绍':'试运行');
    setText('agentStudioTestDescription',isScenario?'了解该系统 Agent 的处理对象、依据方式和服务接口。':'测试对话不保存；仅保留运行状态、耗时和工具调用数。');
    setText('agentStudioScenarioType',scenario?.type||'');
    setText('agentStudioScenarioSummary',scenario?.summary||'');
    setText('agentStudioScenarioSubject',scenario?.subject||'');
    setText('agentStudioScenarioBasis',scenario?.basis||'');
    setText('agentStudioScenarioResult',scenario?.result||'');
    ['agentStudioScenarioTag1','agentStudioScenarioTag2','agentStudioScenarioTag3'].forEach((id,index)=>setText(id,scenario?.highlights?.[index]||''));
    setText('agentStudioScenarioEndpoint',scenario?.endpoint||'');
    el('agentStudioScenarioEndpointRow').hidden=!scenario?.endpoint;
  }
  const canManageAgent = agent => Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && (managerCurrentUser.is_admin || agent?.created_by === managerCurrentUser.username));
  const getStudioAgent = id => systemAgents.find(agent=>String(agent.id)===String(id))||agents.find(agent=>String(agent.id)===String(id));
  const sortAgentsByPin = list => list.slice().sort((a,b)=>Number(Boolean(b.is_pinned))-Number(Boolean(a.is_pinned)));
  function updateAgentTabs() {
    const systemTab=el('agentStudioSystemTab'),mineTab=el('agentStudioMineTab');
    systemTab.classList.toggle('is-active',activeAgentTab==='system');
    systemTab.setAttribute('aria-selected',activeAgentTab==='system'?'true':'false');
    mineTab.classList.toggle('is-active',activeAgentTab==='mine');
    mineTab.setAttribute('aria-selected',activeAgentTab==='mine'?'true':'false');
    el('agentStudioList').setAttribute('aria-labelledby',activeAgentTab==='system'?systemTab.id:mineTab.id);
    el('agentStudioCreate').hidden=activeAgentTab!=='mine';
    setText('agentStudioSystemCount',systemAgents.length);
    setText('agentStudioMineCount',agents.length);
  }
  function setAgentEditorAccess(agent) {
    const isSystem=Boolean(agent?.is_system);
    const isScenario=Boolean(agentScenarioDescriptions[agent?.id]);
    const allowed = !agent || (!isSystem && canManageAgent(agent));
    el('agentStudioForm').querySelectorAll('input,textarea,select,button').forEach(control => {
      if(control.matches('button')) setManagerPermission(control,allowed,'无权编辑该智能体，仅创建者或管理员可操作'); else control.disabled = !allowed;
    });
    el('agentStudioTools').querySelectorAll('input').forEach(control=>{control.disabled=!allowed;});
    el('agentStudioCollections').querySelectorAll('input').forEach(control=>{control.disabled=!allowed;});
    el('agentStudioSave').hidden=isSystem;
    if (agent?.agent_type === 'scenario') updateScenarioEditor(true, allowed);
    const onlyOwner = agent?.tools?.some(isCustomTool);
    const canRun = Boolean(agent && !isSystem && typeof managerCurrentUser !== 'undefined' && managerCurrentUser
      && (!onlyOwner || agent.created_by===managerCurrentUser.username)) && agent.agent_type!=='scenario';
    el('agentStudioType').disabled = Boolean(agent) || !allowed;
    el('agentStudioChooseProject').disabled = !allowed || Boolean(agent && agent.agent_type !== 'work');
    el('agentStudioQuestion').readOnly = !canRun || agent?.agent_type==='work'; setManagerPermission(el('agentStudioQuestion'),true);
    el('agentStudioQuestion').disabled = agent?.agent_type==='work'||agent?.agent_type==='scenario';
    setManagerPermission(el('agentStudioRun'),canRun,isScenario?'系统 Agent 请查看场景介绍。':'请先选择智能体并登录后试运行'); el('agentStudioRun').disabled = !canRun;
    if(isSystem) setText('agentStudioRunStatus',isScenario?'请查看场景介绍。':'系统 Agent 由平台统一维护。');
    else if (onlyOwner&&!canRun) setText('agentStudioRunStatus','已启用个人自定义工具，仅创建者可运行。');
    else if (!allowed) setText('agentStudioRunStatus', '只读：可试运行；仅创建者和管理员可编辑、保存或查看运行记录');
  }
  function renderAgentAnswer(value) {
    const root=el('agentStudioAnswer'), text=String(value ?? '');
    root.querySelectorAll('a[data-generated-url]').forEach(link=>URL.revokeObjectURL(link.dataset.generatedUrl));
    root.replaceChildren();
    let parsed, isJson=false;
    try { parsed=JSON.parse(text); isJson=true; } catch(_) {}
    root.classList.toggle('is-json',isJson);
    if(isJson){
      const pretty=JSON.stringify(parsed,null,2), markdown=`\`\`\`json\n${pretty}\n\`\`\``;
      if(typeof window.renderManagerMarkdown==='function') root.innerHTML=window.renderManagerMarkdown(markdown);
      else {const pre=document.createElement('pre');pre.textContent=pretty;root.append(pre);}
    } else if(typeof window.renderManagerMarkdown==='function') {
      root.innerHTML=window.renderManagerMarkdown(text);
    } else root.textContent=text;
  }

  function resizeAgentInstructions() {
    const field=el('agentStudioInstructions');
    field.style.height='54px';
    field.style.height=`${Math.max(54,field.scrollHeight)}px`;
  }

  function formData() {
    if (el('agentStudioType').value === 'scenario') {
      return {name:el('agentStudioName').value.trim(), description:el('agentStudioDescription').value.trim(),
        agent_type:'scenario'};
    }
    return {
      name: el('agentStudioName').value.trim(),
      agent_type: el('agentStudioType').value,
      runtime_engine: el('agentStudioEngine').value,
      project_name: el('agentStudioType').value==='work' ? selectedProjectName : '',
      description: el('agentStudioDescription').value.trim(),
      model: el('agentStudioModel').value.trim(),
      instructions: el('agentStudioInstructions').value.trim(),
      tools: [...document.querySelectorAll('[name="agentStudioTool"]:checked')].map(node=>node.value),
      collections: [...document.querySelectorAll('[name="agentStudioCollection"]:checked')].map(node=>node.value),
    };
  }

  Object.assign(toolNames,{list_files:'列出项目文件',search_files:'搜索项目文件',read_file:'读取项目文件',write_file:'修改项目文件'});
  Object.assign(toolNames,{list_directory:'查看文件夹',create_directory:'创建文件夹',delete_directory:'删除文件夹',move_directory:'移动文件夹',rename_directory:'重命名文件夹',delete_file:'删除文件',move_file:'移动文件',rename_file:'重命名文件',copy_file:'复制文件',move_files:'批量移动文件',replace_text:'精确修改文本'});

  function updateScenarioEditor(scenario, allowed) {
    for (const id of ['agentStudioEngine', 'agentStudioModel', 'agentStudioInstructions']) {
      const field = el(id);
      field.closest('label').classList.toggle('hidden', scenario);
      field.disabled = scenario || !allowed;
    }
    el('agentStudioInstructions').required = !scenario;
    el('agentStudioToolSection').inert = scenario;
  }

  function updateAgentTypeUi(agent=null) {
    const type=agent?.agent_type||el('agentStudioType').value;
    const work=type==='work', scenario=type==='scenario';
    updateScenarioEditor(scenario, !agent || (!agent.is_system && canManageAgent(agent)));
    window.studioScenario?.select(scenario ? agent : null, api);
    if (el('agentStudioScenarioPanel')) el('agentStudioScenarioPanel').hidden=!scenario;
    const isSystem=Boolean(agent?.is_system);
    el('view-agent-studio').dataset.editorType=type;
    el('agentStudioQuestion').disabled=work||scenario;
    el('agentStudioProjectPicker').classList.toggle('hidden',!work||isSystem);
    el('agentStudioChooseProject').classList.toggle('hidden',Boolean(agent));
    el('agentStudioChooseProject').textContent='选择文件夹';
    if(work&&!isSystem)updateLocalBridgeInstallLink();
    else el('agentStudioLocalBridgeInstall').hidden=true;
    if(agent?.project_name){selectedProjectName=agent.project_name;setText('agentStudioProjectName',`${agent.project_name} · 创建后不可更换，如需更换请新建智能体`);}
    else if(!selectedProjectName)setText('agentStudioProjectName','尚未选择项目');
    updateAgentEngineUi();
  }

  function updateAgentEngineUi() {
    const section=el('agentStudioToolSection');
    const current=getStudioAgent(activeAgentId);
    const canEdit=!activeAgentId||(!current?.is_system&&canManageAgent(current));
    section.classList.remove('is-chat-engine');
    section.querySelectorAll('input,select,button:not(#agentStudioCustomTools,[data-studio-tool-edit])').forEach(control=>{control.disabled=!canEdit||el('agentStudioType').value==='scenario';});
  }

  function projectHandleKey(agentId) { return `${managerCurrentUser?.username||'unknown'}:${String(agentId)}`; }
  function localFileBridgeUserKey() { return String(managerCurrentUser?.username||'').trim(); }

  function openProjectHandleDb() {
    return new Promise((resolve,reject)=>{
      const request=indexedDB.open('myai-agent-studio-projects',1);
      request.onupgradeneeded=()=>{if(!request.result.objectStoreNames.contains('folders'))request.result.createObjectStore('folders');};
      request.onsuccess=()=>resolve(request.result); request.onerror=()=>reject(request.error||new Error('无法打开本地项目授权记录'));
    });
  }

  async function saveProjectHandle(agentId, handle) {
    if(handle?.bridgePending&&window.AgentStudioLocalFileBridge){
      await window.AgentStudioLocalFileBridge.bindPending(agentId,handle.bridgeBindingId,localFileBridgeUserKey());
      return;
    }
    if(handle?.bridgeAgentId)return;
    if(window.AgentStudioLocalFileBridge&&await window.AgentStudioLocalFileBridge.available())await window.AgentStudioLocalFileBridge.unbind(agentId,localFileBridgeUserKey());
    const db=await openProjectHandleDb();
    try { await new Promise((resolve,reject)=>{const tx=db.transaction('folders','readwrite');tx.objectStore('folders').put(handle,projectHandleKey(agentId));tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);}); }
    finally { db.close(); }
  }

  async function loadProjectHandle(agentId) {
    if(window.AgentStudioLocalFileBridge){
      try {const handle=await window.AgentStudioLocalFileBridge.getBinding(agentId,localFileBridgeUserKey());if(handle)return handle;}
      catch(error){if(error.code!=='NOT_BOUND')throw error;}
    }
    const db=await openProjectHandleDb();
    try { return await new Promise((resolve,reject)=>{const tx=db.transaction('folders','readonly'),request=tx.objectStore('folders').get(projectHandleKey(agentId));request.onsuccess=()=>resolve(request.result||null);request.onerror=()=>reject(request.error);}); }
    finally { db.close(); }
  }

  async function removeProjectHandle(agentId) {
    try {await window.AgentStudioLocalFileBridge?.unbind(agentId,localFileBridgeUserKey());} catch(_) {}
    try { const db=await openProjectHandleDb(); try { await new Promise((resolve,reject)=>{const tx=db.transaction('folders','readwrite');tx.objectStore('folders').delete(projectHandleKey(agentId));tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);}); } finally {db.close();} } catch(_) {}
  }

  function discardSelectedProjectBinding() {
    if(selectedProjectHandle?.bridgePending)window.AgentStudioLocalFileBridge?.discardPending(selectedProjectHandle.bridgeBindingId).catch(()=>{});
  }

  const {ignoredProjectPath, collectProjectFiles, collectSelectedProjectFiles, planManualProjectUpload}=window.AgentStudioWorkspaceFiles;

  async function uploadManualProjectFiles(agent, fileList, reportProgress, directory='') {
    if(!agent||agent.agent_type!=='work')throw new Error('当前工作型智能体不可用。');
    if(!fileList?.length)throw new Error('没有可上传的文件。');
    const project=await collectSelectedProjectFiles(fileList,'',true);
    if(!agent.is_demo&&project.name===agent.project_name){
      for(const item of project.files)item.path=item.path.slice(project.name.length+1);
    }
    const state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
    if(directory){
      if(!state.directories?.some(item=>item.path===directory))throw new Error('上传目标文件夹已不存在');
      for(const item of project.files)item.path=`${directory}/${item.path}`;
    }
    const {additions,skipped}=planManualProjectUpload(project.files,state);
    let changes=[],batchBytes=0,uploaded=0;
    reportProgress?.(uploaded, additions.length);
    const flush=async()=>{
      if(!changes.length)return;
      await api(`${base}/agents/${agent.id}/workspace/sync`,{method:'POST',body:JSON.stringify({changes,server_upload:!agent.is_demo,...(directory?{upload_directory:directory}:{})}),
        uploadProgress:{anchor:el('agentStudioWorkspaceProgress'),label:`项目文件 · 已保存 ${uploaded}/${additions.length}`}});
      uploaded+=changes.length;changes=[];batchBytes=0;
      reportProgress?.(uploaded, additions.length);
    };
    for(const item of additions){
      const data=new Uint8Array(await item.file.arrayBuffer());
      if(changes.length&&batchBytes+data.length>1024*1024)await flush();
      let binary='';for(let offset=0;offset<data.length;offset+=8192)binary+=String.fromCharCode(...data.subarray(offset,offset+8192));
      changes.push({path:item.path,expected:'',content_base64:btoa(binary)});
      batchBytes+=data.length;
    }
    await flush();
    return {uploaded,skipped:skipped+project.skipped};
  }

  function canUseLocalProjectPicker() {
    return Boolean(window.isSecureContext&&typeof window.showDirectoryPicker==='function');
  }

  async function updateLocalBridgeInstallLink() {
    const warning=el('agentStudioLocalBridgeInstall');
    if(!warning)return;
    let available=false;
    try {available=Boolean(window.AgentStudioLocalFileBridge&&await window.AgentStudioLocalFileBridge.available());} catch(_) {}
    warning.hidden=available;
    const message=warning.querySelector?.('span');
    if(message&&!available)message.textContent=window.AgentStudioLocalFileBridge?.getLastError?.()?.message||'检测到浏览器桥接插件未生效，请确认已安装并激活。';
  }

  function openProjectFilePicker(agentId='') {
    pendingProjectImportAgentId=String(agentId||'');
    const input=el('agentStudioProjectInput');input.webkitdirectory=true;input.directory=true;input.multiple=true;input.value='';input.click();
  }

  async function handleProjectFileInput() {
    const input=el('agentStudioProjectInput'),agentId=pendingProjectImportAgentId;
    pendingProjectImportAgentId='';
    try {
      if(agentId)throw new Error('工作型智能体创建后不能更换项目文件夹；请新建智能体绑定其他文件夹。');
      let emptyFolderName='';
      if(!input.files?.length){
        const accessMode=window.isSecureContext?'当前浏览器未提供原生目录访问API':'当前页面使用HTTP目录上传兼容模式';
        const entered=await uiPrompt(`${accessMode}，空文件夹没有文件路径可读取。请输入项目文件夹名称。`,selectedProjectName);
        if(typeof entered!=='string'||!entered.trim())return;
        emptyFolderName=entered.trim();
      }
      const result=await collectSelectedProjectFiles(input.files,emptyFolderName);
      if(agentId){
        const agent=agents.find(item=>String(item.id)===agentId);
        if(!agent||agent.agent_type!=='work')throw new Error('工作型智能体不存在或已切换。');
        selectedProjectHandle=null;selectedProjectFiles=result.files;selectedProjectName=result.name;
        setText('agentStudioProjectName',`${result.name} · 已选择，保存配置后生效${result.skipped?` · 跳过${result.skipped}项`:''}`);
        activeAgentDirty=true;
        return;
      }
      selectedProjectHandle=null;selectedProjectFiles=result.files;selectedProjectName=result.name;
      setText('agentStudioProjectName',`${result.name} · ${result.files.length}个文件 · HTTP服务器工作区${result.skipped?` · 跳过${result.skipped}项`:''}`);
      activeAgentDirty=Boolean(activeAgentId);
    } catch(error) {
      if(error.name!=='AbortError')await uiAlert(error.message||'读取项目文件夹失败。');
    } finally {input.value='';}
  }

  async function selectProjectFolder() {
    const button=el('agentStudioChooseProject');button.disabled=true;setText('agentStudioProjectName','正在选择项目文件夹…');
    try {
      const existing=agents.find(agent=>String(agent.id)===String(activeAgentId));
      if(existing?.agent_type==='work')throw new Error('工作型智能体创建后不能更换项目文件夹；请新建智能体绑定其他文件夹。');
      const bridge=window.AgentStudioLocalFileBridge;
      if(bridge&&await bridge.available()){
        discardSelectedProjectBinding();
        selectedProjectHandle=null;selectedProjectFiles=null;
        const bytes=new Uint8Array(16);crypto.getRandomValues(bytes);
        const pendingId=[...bytes].map(value=>value.toString(16).padStart(2,'0')).join('');
        setText('agentStudioProjectName','请在新打开的扩展页面中选择项目文件夹…');
        const result=await bridge.selectDirectory(pendingId,localFileBridgeUserKey());
        el('agentStudioLocalBridgeInstall').hidden=true;
        selectedProjectHandle=result;selectedProjectFiles=[];selectedProjectName=result.name;
        setText('agentStudioProjectName',`${result.name} · 本地扩展已绑定，保存 Agent 后生效`);
        activeAgentDirty=Boolean(activeAgentId);
        return;
      }
      discardSelectedProjectBinding();
      selectedProjectHandle=null;selectedProjectFiles=null;
      await updateLocalBridgeInstallLink();
      if(!canUseLocalProjectPicker()){openProjectFilePicker(activeAgentId);return;}
      setText('agentStudioProjectName','正在读取项目文件…');
      const handle=await window.showDirectoryPicker({id:'myai-agent-studio-project',mode:'readwrite'});
      const result=await collectProjectFiles(handle);
      if(existing?.agent_type==='work'){
        selectedProjectHandle=handle;selectedProjectFiles=result.files;selectedProjectName=handle.name;
        setText('agentStudioProjectName',`${handle.name} · 已选择，保存配置后生效 · ${result.files.length}个文本文件`);
        activeAgentDirty=true;
      }else{
        selectedProjectHandle=handle;selectedProjectFiles=result.files;selectedProjectName=handle.name;
        setText('agentStudioProjectName',`${handle.name} · ${result.files.length}个文本文件 · ${(result.totalBytes/1024/1024).toFixed(1)} MB${result.skipped?` · 跳过${result.skipped}项`:''}`);
        activeAgentDirty=Boolean(activeAgentId);
      }
    } catch(error) {
      if(error.name!=='AbortError'){
        const existing=agents.find(agent=>String(agent.id)===String(activeAgentId));
        if(!existing||existing.agent_type!=='work'){selectedProjectHandle=null;selectedProjectFiles=null;selectedProjectName='';setText('agentStudioProjectName','选择失败');}
        else setText('agentStudioProjectName',existing.project_name||'项目上传失败');
        await uiAlert(error.message||'读取项目文件夹失败。');
      }
      else if(!selectedProjectHandle)setText('agentStudioProjectName','尚未选择项目');
    } finally {
      const existing=agents.find(agent=>String(agent.id)===String(activeAgentId));
      button.disabled=Boolean(existing&&(existing.agent_type!=='work'||!canManageAgent(existing)));
    }
  }

  async function uploadSelectedProject(agentId, files, handle=selectedProjectHandle) {
    if(handle?.bridgePending){await saveProjectHandle(agentId,handle);handle=await loadProjectHandle(agentId);}
    if(handle?.bridgeAgentId){
      const project=await collectProjectFiles(handle);
      const state=await api(`${base}/agents/${agentId}/workspace/files/query`,{method:'POST',body:JSON.stringify({local_project_bound:true})});
      const {additions,skipped}=planManualProjectUpload(project.files,state);
      const serverDirectories=new Set((state.directories||[]).map(item=>typeof item==='string'?item:item.path));
      const deletedDirectories=new Set(state.deleted_directories||[]);
      const directories=(project.directories||[]).filter(path=>!serverDirectories.has(path)&&!deletedDirectories.has(path));
      for(let offset=0;offset<directories.length;offset+=100){
        await api(`${base}/agents/${agentId}/workspace/sync`,{method:'POST',body:JSON.stringify({changes:[],directories:directories.slice(offset,offset+100).map(path=>({path,expected:false,exists:true}))})});
      }
      let changes=[],batchBytes=0,uploaded=0;
      const flush=async()=>{
        if(!changes.length)return;
        await api(`${base}/agents/${agentId}/workspace/sync`,{method:'POST',body:JSON.stringify({changes}),
          uploadProgress:{anchor:el('agentStudioProjectName')?.parentElement,label:`项目文件 · 已保存 ${uploaded}/${additions.length}`}});
        uploaded+=changes.length;changes=[];batchBytes=0;
      };
      for(const item of additions){
        const data=new Uint8Array(await item.file.arrayBuffer());
        if(changes.length&&batchBytes+data.length>1024*1024)await flush();
        let binary='';for(let offset=0;offset<data.length;offset+=8192)binary+=String.fromCharCode(...data.subarray(offset,offset+8192));
        changes.push({path:item.path,expected:'',content_base64:btoa(binary)});batchBytes+=data.length;
      }
      await flush();
      return {uploaded,skipped:skipped+project.skipped};
    }
    const body=new FormData();
    body.append('directories',JSON.stringify(files?.directories||[]));
    for(const item of files||[]){body.append('paths',item.path);body.append('files',item.file,item.file.name||'project-file');}
    const result=await api(`${base}/agents/${agentId}/workspace/upload`,{method:'POST',body,
      uploadProgress:{anchor:el('agentStudioProjectName')?.parentElement,label:'项目文件'}});
    if(handle){
      await saveProjectHandle(agentId,handle);
      await api(`${base}/agents/${agentId}/workspace/files/query`,{method:'POST',body:JSON.stringify({local_project_bound:true})});
    }
    return result;
  }

  function setWorkspaceStatus(message) { setText('agentStudioWorkspaceStatus',message);el('agentStudioWorkspaceStatus').title=message; }

  function beginWorkspaceProgress(message) {
    if(workWorkspaceProgress)finishWorkspaceProgress(workWorkspaceProgress);
    const progress={message,visible:false,timer:0};
    workWorkspaceProgress=progress;
    progress.timer=setTimeout(()=>{
      if(workWorkspaceProgress!==progress)return;
      progress.visible=true;
      el('agentStudioWorkspaceProgress').hidden=false;
      updateWorkspaceProgress(progress,progress.message);
    },250);
    return progress;
  }

  function updateWorkspaceProgress(progress,message) {
    if(!progress||workWorkspaceProgress!==progress)return;
    progress.message=message;
    if(!progress.visible)return;
    setText('agentStudioWorkspaceProgressLabel',message);
    el('agentStudioWorkspaceProgressBar').setAttribute('aria-valuetext',message);
  }

  function finishWorkspaceProgress(progress) {
    if(!progress||workWorkspaceProgress!==progress)return;
    clearTimeout(progress.timer);
    el('agentStudioWorkspaceProgress').hidden=true;
    workWorkspaceProgress=null;
  }

  async function refreshWorkspaceFiles() {
    const agent=workAgent;if(!agent)return;
    try {
      const result=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
      if(String(workAgent?.id)!==String(agent.id))return;
      workFiles=result.files||[];if(Array.isArray(result.directories))workDirectoryState=result;renderWorkspaceFiles();
    } catch(error) {
      if(String(workAgent?.id)!==String(agent.id))return;
      setWorkspaceStatus(error.message);
      el('agentStudioWorkspaceFiles').textContent=`读取项目文件失败：${error.message}`;
    }
  }

  async function scanWorkProject(handle,force=false) {
    const files=new Map(),known=new Set([...workFiles.map(file=>file.path),...(workDirectoryState?.deleted_files||[]).map(file=>file.path),...workSyncBaseline.keys()]);
    const previousCache=workLocalCache;
    files.directories=new Set();
    let total=0;
    let scanned=0;
    const full=force||Date.now()-workLastFullScan>60000;
    async function visit(directory,prefix='') {
      for await(const [name,entry] of directory.entries()){
        const path=prefix?`${prefix}/${name}`:name;
        if(ignoredProjectPath(path))continue;
        if(entry.kind==='directory'){if(files.directories.size>=1000)throw new Error('项目文件夹超过1000个上限');files.directories.add(path);await visit(entry,path);continue;}
        scanned++;
        if(scanned===1||scanned%10===0)updateWorkspaceProgress(workWorkspaceProgress,`正在检查本地文件 · 已检查 ${scanned} 项`);
        const file=await entry.getFile();
        if(file.size>64*1024*1024){if(known.has(path))throw new Error(`文件超过同步上限：${path}`);continue;}
        const cached=workLocalCache.get(path);
        let hash=cached&&!full&&cached.size===file.size&&cached.modified===file.lastModified?cached.hash:'';
        if(!hash){
          updateWorkspaceProgress(workWorkspaceProgress,`正在读取并校验本地文件 · 第 ${scanned} 项`);
          const buffer=await file.arrayBuffer();
          if(!/\.(docx|xlsx|pdf)$/i.test(path)){
            try {new TextDecoder('utf-8',{fatal:true}).decode(buffer);if(new Uint8Array(buffer).includes(0))throw new Error();}
            catch(_){if(known.has(path))throw new Error(`已同步文件不再是UTF-8文本：${path}`);continue;}
          }
          hash=await hashFileBytes(buffer,file);
        }
        total+=file.size;
        if(files.size>=1000||total>256*1024*1024)throw new Error('项目超过同步上限（1000个文件、256 MiB）');
        files.set(path,{hash,size:file.size,modified:file.lastModified,file});
      }
    }
    await visit(handle);
    if(full)workLastFullScan=Date.now();
    const cacheChanged=previousCache.size!==files.size||[...files].some(([path,item])=>{
      const previous=previousCache.get(path);
      return !previous||previous.hash!==item.hash||previous.size!==item.size||previous.modified!==item.modified;
    });
    workLocalCache=files;
    if(handle.bridgeAgentId&&(cacheChanged||full)&&window.AgentStudioLocalFileBridge?.saveFingerprintCache){
      const fingerprints=[...files].map(([path,item])=>({path,hash:item.hash,size:item.size,modified:item.modified}));
      await window.AgentStudioLocalFileBridge.saveFingerprintCache(handle.bridgeAgentId,localFileBridgeUserKey(),fingerprints,workLastFullScan).catch(()=>{});
    }
    return files;
  }

  function syncWorkProject(force=false) {
    if(workSyncPromise)return workSyncPromise;
    if(!workAgent)return Promise.resolve();
    const agent=workAgent;
    workSyncPromise=(async()=>{
      const handle=await loadProjectHandle(agent.id);
      if(!handle||await handle.queryPermission({mode:'readwrite'})!=='granted')throw Object.assign(new Error('检测到浏览器桥接插件未生效，请确认已安装并激活，恢复该智能体原目录授权后再试；如需更换目录，请新建智能体。'),{code:'LOCAL_FILE_BRIDGE_UNAVAILABLE'});
      try {await handle.entries().next();}
      catch(error) {if(error.name==='NotFoundError')throw Object.assign(new Error('本地项目文件夹不存在'),{code:'PROJECT_DIRECTORY_MISSING'});throw error;}
      let state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({revision:workServerRevision})});
      workFiles=state.files||workFiles;
      if(Array.isArray(state.directories))workDirectoryState=state;
      if(Array.isArray(state.files)&&state.revision!==workServerRevision)renderWorkspaceFiles();
      // Another tab may have closed/cleared the temporary workspace. Rehydrate
      // from local files; an empty closed workspace is not a remote deletion.
      if(state.closed)workSyncBaseline.clear();
      const local=await scanWorkProject(handle,force);
      const metadata=workDirectoryState||{};
      const directoryPlan=workDirectoryState?window.planAgentWorkspaceDirectories(local.directories,metadata.directories,metadata.deleted_directories,local,workFiles,metadata.deleted_files):{actions:[],conflicts:[]};
      if(directoryPlan.conflicts.length)throw new Error(`文件夹同步冲突，已保留内容：${directoryPlan.conflicts.slice(0,5).join('、')}`);
      const {actions,conflicts}=window.planAgentWorkspaceSync(local,workFiles,workSyncBaseline,metadata.deleted_files);
      // A conflicting file also blocks structural changes to its parent tree.
      if(directoryPlan.actions.some(action=>conflicts.some(path=>path.startsWith(action.path+'/'))))throw new Error(`文件同步冲突，未移动或删除文件夹：${conflicts.slice(0,5).join('、')}`);
      const server=new Map(workFiles.map(file=>[file.path,file]));
      workSyncConflicts=new Map(conflicts.map(path=>[path,{localHash:local.get(path)?.hash||'',serverHash:server.get(path)?.content_sha256||''}]));
      if(workWorkspaceProgress)updateWorkspaceProgress(workWorkspaceProgress,actions.length||directoryPlan.actions.length?`本地检查完成，正在同步 ${actions.length+directoryPlan.actions.length} 项`:'本地文件检查完成，正在结束同步');
      let changes=[],bytes=0;
      const flush=async()=>{
        if(!changes.length)return;
        state=await api(`${base}/agents/${agent.id}/workspace/sync`,{method:'POST',body:JSON.stringify({changes})});
        changes=[];bytes=0;
      };
      const earlyDirectories=[];
      for(const action of directoryPlan.actions){
        if(action.type==='createLocalDirectory'){
          let directory=handle;
          for(const part of action.path.split('/'))directory=await directory.getDirectoryHandle(part,{create:true});
          earlyDirectories.push({path:action.path,expected:true,exists:true});
        }else if(action.type==='createRemoteDirectory'||action.type==='ackDirectory')earlyDirectories.push({path:action.path,expected:action.type==='ackDirectory',exists:true});
      }
      if(earlyDirectories.length)state=await api(`${base}/agents/${agent.id}/workspace/sync`,{method:'POST',body:JSON.stringify({changes:[],directories:earlyDirectories.sort((a,b)=>a.path.split('/').length-b.path.split('/').length)})});
      const priority={download:0,upload:1,ack:2,removeLocal:3,removeRemote:4,ackDeleted:5};
      actions.sort((left,right)=>priority[left.type]-priority[right.type]);
      for(let actionIndex=0;actionIndex<actions.length;actionIndex++){
        const action=actions[actionIndex];
        if(actions.length>1)updateWorkspaceProgress(workWorkspaceProgress,`正在同步文件 ${actionIndex+1}/${actions.length}`);
        const {path,expected}=action;
        if(action.type==='upload'){
          const fileHandle=await getLocalFileHandle(handle,path);
          if(!fileHandle)throw new Error(`同步期间文件发生变化：${path}`);
          const snapshot=local.get(path),currentFile=await fileHandle.getFile();
          if(currentFile.size!==snapshot.size||currentFile.lastModified!==snapshot.modified)throw new Error(`同步期间文件发生变化：${path}`);
          const data=new Uint8Array(await snapshot.file.arrayBuffer());
          if(await hashFileBytes(data,snapshot.file)!==snapshot.hash)throw new Error(`同步期间文件发生变化：${path}`);
          let binary='';for(let offset=0;offset<data.length;offset+=8192)binary+=String.fromCharCode(...data.subarray(offset,offset+8192));
          if(bytes+data.length>2*1024*1024)await flush();
          bytes+=data.length;changes.push({path,expected,content_base64:btoa(binary)});
        }else if(action.type==='removeRemote'){
          // A second lookup prevents treating a racing local creation as a deletion.
          if(await getLocalFileHandle(handle,path))throw new Error(`同步期间文件发生变化：${path}`);
          changes.push({path,expected,deleted:true});
        }else if(action.type==='ack')changes.push({path,expected,ack:true});
        else if(action.type==='ackDeleted')changes.push({path,expected,ack_deleted:true});
        else if(action.type==='download'){
          const result=await api(`${base}/agents/${agent.id}/workspace/files/read`,{method:'POST',body:JSON.stringify({path})});
          const file=result.file;
          const current=await getLocalFileHandle(handle,path);
          const hash=current?await hashLocalFile(await current.getFile()):'';
          if(hash!==expected)throw new Error(`本地文件已变化，未覆盖：${path}`);
          const target=current||await getLocalFileHandle(handle,path,true);
          const writable=await target.createWritable({expectedHash:hash});
          try {await writable.write(workspaceFileBytes(file));await writable.close();}
          catch(error){await writable.abort?.();throw error;}
          if(await hashLocalFile(await target.getFile())!==file.content_sha256)throw new Error(`写回后文件发生变化：${path}`);
          workLocalCache.delete(path);
          changes.push({path,expected:file.content_sha256,ack:true});
        }else if(action.type==='removeLocal'){
          const current=await getLocalFileHandle(handle,path);
          if(!current||await hashLocalFile(await current.getFile())!==expected)throw new Error(`本地文件已变化，未删除：${path}`);
          const parts=path.split('/');let directory=handle;
          for(const part of parts.slice(0,-1))directory=await directory.getDirectoryHandle(part);
          await directory.removeEntry(parts[parts.length-1],{expectedHash:expected});
          workLocalCache.delete(path);
          if(action.ackDeleted)changes.push({path,expected,ack_deleted:true});
        }
        if(changes.length>=1000)await flush();
      }
      await flush();
      const lateDirectories=[];
      for(const action of directoryPlan.actions.sort((a,b)=>b.path.split('/').length-a.path.split('/').length)){
        if(action.type==='removeLocalDirectory'){
          const parts=action.path.split('/');let directory=handle;
          try {
            for(const part of parts.slice(0,-1))directory=await directory.getDirectoryHandle(part);
            await directory.getDirectoryHandle(parts[parts.length-1]);
            await directory.removeEntry(parts[parts.length-1],{recursive:false});
          }catch(error){if(error.name!=='NotFoundError')throw new Error(`文件夹未能删除，已保留未同步内容：${action.path}`);}
          lateDirectories.push({path:action.path,expected:false,exists:false});
        }else if(action.type==='removeRemoteDirectory'||action.type==='ackDeletedDirectory')lateDirectories.push({path:action.path,expected:action.type==='removeRemoteDirectory',exists:false});
      }
      if(lateDirectories.length)state=await api(`${base}/agents/${agent.id}/workspace/sync`,{method:'POST',body:JSON.stringify({changes:[],directories:lateDirectories})});
      // Re-read to cover acknowledgements and changes from another tab.
      if(actions.length||directoryPlan.actions.length||force){
        const confirmed=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({revision:state.revision})});
        if(!confirmed.unchanged)state=confirmed;
      }
      workFiles=state.files||workFiles;
      if(Array.isArray(state.directories))workDirectoryState=state;
      workLocalCache=local;
      const verified=actions.length||directoryPlan.actions.length||force?await scanWorkProject(handle,false):local;
      const remaining=window.planAgentWorkspaceSync(verified,workFiles,workSyncBaseline,workDirectoryState?.deleted_files);
      const remainingDirs=workDirectoryState?window.planAgentWorkspaceDirectories(verified.directories,workDirectoryState.directories,workDirectoryState.deleted_directories,verified,workFiles,workDirectoryState.deleted_files):{actions:[],conflicts:[]};
      if(remainingDirs.actions.length||remainingDirs.conflicts.length)throw new Error('文件夹同步尚未完成，工作区已保留，将重新检查');
      if(remaining.actions.length)throw new Error('同步期间文件发生变化，工作区已保留，将在下一轮重新检查');
      const latest=new Map(workFiles.map(file=>[file.path,file]));
      workSyncConflicts=new Map(remaining.conflicts.map(path=>[path,{localHash:verified.get(path)?.hash||'',serverHash:latest.get(path)?.content_sha256||''}]));
      const nextBaseline=new Map(workFiles.filter(file=>!workSyncConflicts.has(file.path)).map(file=>[file.path,file.content_sha256]));
      for(const path of remaining.conflicts){const hash=workSyncBaseline.get(path)||latest.get(path)?.base_sha256;if(hash)nextBaseline.set(path,hash);}
      workSyncBaseline=nextBaseline;
      workLocalCache=verified;
      if(state.revision!==workServerRevision||conflicts.length||remaining.conflicts.length)renderWorkspaceFiles();
      workServerRevision=state.revision;
      if(remaining.conflicts.length)throw new Error(`同步冲突，已保留双方内容：${remaining.conflicts.slice(0,5).join('、')}${remaining.conflicts.length>5?` 等${remaining.conflicts.length}项`:''}。其他文件已同步，请在右侧选择冲突文件的版本。`);
      setWorkspaceStatus(`自动同步已启用 · ${workFiles.length}个文件${actions.length?` · 本次同步${actions.length}项`:''}`);
      return state;
    })().finally(()=>{workSyncPromise=null;});
    return workSyncPromise;
  }

  function startWorkSync() {
    clearInterval(workSyncTimer);
    if(workServerOnly){workSyncTimer=null;return;}
    workSyncTimer=setInterval(()=>{
      if(!workAgent||!el('agentStudioWorkbench').open||document.hidden||workIsSending||workClosing||workSyncPromise||workDownloadAllPromise||workManualUploadPromise)return;
      syncWorkProject().catch(error=>setWorkspaceStatus(error.message));
    },5000);
  }

  function animateWorkbenchPageEnter() {
    const dialog = el('agentStudioWorkbench');
    if (!dialog?.open || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    el('agentStudioWorkbenchClose')?.hidePopover();
    workbenchPageEnterAnimation?.cancel();
    workbenchPageEnterAnimation = dialog.animate([
      {opacity: .78, transform: 'scale(.99)'},
      {opacity: 1, transform: 'scale(1)'},
    ], {duration: 750, easing: 'cubic-bezier(.22, 1, .36, 1)'});
    workbenchPageEnterAnimation.onfinish = syncAgentStudioWorkbenchCloseButton;
  }

  function syncAgentStudioWorkbenchCloseButton() {
    const dialog = el('agentStudioWorkbench'), closeButton = el('agentStudioWorkbenchClose');
    if (!dialog?.open || !closeButton) {
      try { closeButton?.hidePopover(); } catch (_) {}
      return;
    }
    const animations = dialog.getAnimations?.() || [];
    const runningAnimations = animations.filter(animation => animation.playState === 'running' || animation.playState === 'pending');
    if (workbenchCloseButtonOpenPending || runningAnimations.length) {
      try { closeButton.hidePopover(); } catch (_) {}
      for (const animation of runningAnimations) {
        if (workbenchCloseButtonAnimations.has(animation)) continue;
        workbenchCloseButtonAnimations.add(animation);
        const syncAfterAnimation = () => {
          if (!workbenchCloseButtonAnimations.delete(animation)) return;
          syncAgentStudioWorkbenchCloseButton();
        };
        animation.addEventListener('finish', syncAfterAnimation, {once: true});
      }
      return;
    }
    const rect = dialog.getBoundingClientRect();
    closeButton.style.left = `${rect.right - 14}px`;
    closeButton.style.top = `${rect.top - 6}px`;
    if (!closeButton.matches(':popover-open')) {
      try { closeButton.showPopover(); } catch (_) {}
    }
  }

  async function closeWorkAgent() {
    if(workClosing)return;
    if(workDownloadAllPromise){setWorkspaceStatus('请等待完整项目下载完成后再关闭。');return;}
    if(workManualUploadPromise){setWorkspaceStatus('请等待本地新增文件上传完成后再关闭。');return;}
    if(workIsSending||workHistoryBusy){setWorkspaceStatus('请等待当前操作完成后关闭，以便同步生成的文件');return;}
    workClosing=true;
    const progress=workServerOnly?null:beginWorkspaceProgress('正在检查本地文件…');
    try {
      if(workSyncPromise){updateWorkspaceProgress(progress,'正在等待当前同步完成…');await workSyncPromise;}
      if(!workServerOnly){
        updateWorkspaceProgress(progress,'正在检查并同步已变更的本地文件…');
        const state=await syncWorkProject(false);
        updateWorkspaceProgress(progress,'同步完成，正在关闭工作模式…');
        await api(`${base}/agents/${workAgent.id}/workspace/close`,{method:'POST',body:JSON.stringify({revision:state.revision})});
      }
      clearInterval(workSyncTimer);workSyncTimer=null;
      el('agentStudioWorkbench').close();workAgent=null;
      workServerOnly=false;
      workLocalCache.clear();workSyncBaseline.clear();
    }catch(error){
      if(error.code==='PROJECT_DIRECTORY_MISSING'){
        clearInterval(workSyncTimer);workSyncTimer=null;
        el('agentStudioWorkbench').close();workAgent=null;workServerOnly=false;
        workLocalCache.clear();workSyncBaseline.clear();workSyncConflicts.clear();
        await uiAlert('本地项目文件夹不存在，服务器工作区已保留。如需更换目录，请新建工作型智能体。');
      }else if(error.code==='LOCAL_FILE_BRIDGE_UNAVAILABLE'||error.code==='PERMISSION_REQUIRED'){
        clearInterval(workSyncTimer);workSyncTimer=null;
        el('agentStudioWorkbench').close();workAgent=null;workServerOnly=false;
        workLocalCache.clear();workSyncBaseline.clear();workSyncConflicts.clear();
        await uiAlert('浏览器桥接插件未生效，工作模式已关闭；部分文件暂未同步，服务器工作区已保留。恢复插件后重新打开智能体可继续同步。');
      }else{setWorkspaceStatus(`关闭前同步失败，工作区已保留：${error.message}`);await uiAlert(error.message);}
    }
    finally {finishWorkspaceProgress(progress);workClosing=false;}
  }

  async function confirmCloseWorkAgent() {
    if(!el('agentStudioWorkbench').open)return;
    const message=workAgent?.is_demo
      ?'关闭工作模式后，个人项目文件会保留在服务器上。确定关闭？'
      :workServerOnly
        ?'关闭工作模式不会删除服务器文件。当前未连接本地自动同步，尚未上传的本地改动不会同步。确定关闭？'
        :'关闭前会同步已检测到的本地改动，服务器文件会保留。确定关闭？';
    if(!await workHistoryDialog(uiConfirm,message))return;
    await closeWorkAgent();
  }

  async function resolveWorkspaceConflict(path,choice) {
    if(!workAgent||workIsSending||workClosing||workSyncPromise)return;
    const conflict=workSyncConflicts.get(path),agent=workAgent;
    if(!conflict)return;
    if(!await uiConfirm(`对“${path}”使用${choice==='local'?'本地':'服务端'}版本？另一侧对应文件将被覆盖；如果选定版本已删除，对应文件也将删除。`))return;
    if(workIsSending||workClosing||workSyncPromise||String(workAgent?.id)!==String(agent.id))return;
    workSyncPromise=(async()=>{
      const handle=await loadProjectHandle(agent.id);
      if(!handle||await handle.queryPermission({mode:'readwrite'})!=='granted')throw new Error('请恢复原绑定目录的读写权限；如需更换目录，请新建工作型智能体。');
      const local=await getLocalFileHandle(handle,path),localFile=local?await local.getFile():null;
      const localHash=localFile?await hashLocalFile(localFile):'';
      const state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
      const remote=(state.files||[]).find(file=>file.path===path);
      if(localHash!==conflict.localHash||(remote?.content_sha256||'')!==conflict.serverHash)throw new Error('冲突文件已变化，请等待重新检查后再选择版本');
      let change={path,expected:conflict.serverHash};
      if(choice==='local'){
        if(!localFile)change.deleted=true;
        else{
          if(localFile.size>64*1024*1024)throw new Error('单文件不能超过 64 MiB');
          const data=new Uint8Array(await localFile.arrayBuffer());let binary='';
          for(let offset=0;offset<data.length;offset+=8192)binary+=String.fromCharCode(...data.subarray(offset,offset+8192));
          change.content_base64=btoa(binary);
          const deletion=(state.deleted_files||[]).find(item=>item.path===path);
          if(deletion){change.restore_deleted=true;change.expected=deletion.base_sha256;}
        }
      }else if(remote){
        const {file}=await api(`${base}/agents/${agent.id}/workspace/files/read`,{method:'POST',body:JSON.stringify({path})});
        if(file.content_sha256!==conflict.serverHash)throw new Error('服务端版本已变化，请重新检查');
        const current=await getLocalFileHandle(handle,path);
        if((current?await hashLocalFile(await current.getFile()):'')!==localHash)throw new Error('本地文件已变化，未覆盖');
        const target=current||await getLocalFileHandle(handle,path,true),writable=await target.createWritable({expectedHash:localHash});
        try {await writable.write(workspaceFileBytes(file));await writable.close();}
        catch(error){await writable.abort?.();throw error;}
        if(await hashLocalFile(await target.getFile())!==file.content_sha256)throw new Error('写回后本地文件已变化，请重新检查');
        change.ack=true;
      }else if(local){
        if(await hashLocalFile(await local.getFile())!==localHash)throw new Error('本地文件已变化，未删除');
        const parts=path.split('/');let directory=handle;
        for(const part of parts.slice(0,-1))directory=await directory.getDirectoryHandle(part);
        await directory.removeEntry(parts[parts.length-1],{expectedHash:localHash});
        change.deleted=true;
      }else change.deleted=true;
      await api(`${base}/agents/${agent.id}/workspace/sync`,{method:'POST',body:JSON.stringify({changes:[change]})});
      workSyncConflicts.delete(path);workSyncBaseline.delete(path);workLocalCache.delete(path);
    })().finally(()=>{workSyncPromise=null;});
    try {await workSyncPromise;await syncWorkProject(true);}
    catch(error){setWorkspaceStatus(error.message);await uiAlert(error.message);}
  }

  function renderWorkspaceFiles() {
    const root=el('agentStudioWorkspaceFiles'),scrollTop=root.scrollTop;
    const serverFilePaths=new Set(workFiles.map(file=>file.path));
    updateDownloadAllButton();
    const expanded=new Set([...root.querySelectorAll('details[data-workspace-directory]')].filter(folder=>folder.open).map(folder=>folder.dataset.workspaceDirectory));
    root.replaceChildren();
    const query=String(el('agentStudioWorkspaceSearch').value||'').trim().toLocaleLowerCase();
    const available=[...workFiles,...[...workSyncConflicts.keys()].filter(path=>!workFiles.some(file=>file.path===path)).map(path=>({path,status:'conflict'}))];
    const files=available.filter(file=>!query||file.path.toLocaleLowerCase().includes(query));
    const serverDirectories=new Set((workDirectoryState?.directories||[]).map(item=>item.path));
    if(workUploadDirectory&&!serverDirectories.has(workUploadDirectory))workUploadDirectory='';
    const explicitDirectories=[...serverDirectories].filter(path=>!query||path.toLocaleLowerCase().includes(query));
    const changed=workFiles.filter(file=>file.status==='new'||file.status==='modified').length;
    const directoryCount=(workDirectoryState?.directories||[]).length;
    setText('agentStudioWorkspaceFileCount',`${available.length}个文件 · ${directoryCount}个文件夹${changed?` · ${changed}项待同步`:''}${workSyncConflicts.size?` · ${workSyncConflicts.size}项冲突`:''}`);
    if(!files.length&&!explicitDirectories.length){root.innerHTML=`<p class="agent-studio-empty">${workFiles.length?'没有匹配的文件':'项目中暂无文件'}</p>`;return;}
    const directories=new Map([['',root]]);
    function directoryNode(path){
      if(directories.has(path))return directories.get(path);
      const parts=path.split('/'),name=parts.pop();
      const parent=directoryNode(parts.join('/'));
      const folder=document.createElement('details');folder.className='agent-studio-work-folder';folder.dataset.workspaceDirectory=path;folder.open=expanded.has(path)||(Boolean(query)&&(files.some(file=>file.path.startsWith(`${path}/`))||explicitDirectories.some(item=>item.startsWith(`${path}/`))));
      const title=document.createElement('summary');title.title=path;
      if(path===workUploadDirectory)title.classList.add('is-workspace-selected');
      const icon=document.createElement('span');icon.className='agent-studio-work-folder-icon';icon.setAttribute('aria-hidden','true');icon.textContent='📁';
      const label=document.createElement('span');label.textContent=name;title.append(icon,label);
      const children=document.createElement('div');children.className='agent-studio-work-folder-children';
      folder.append(title,children);parent.append(folder);directories.set(path,children);return children;
    }
    for(const path of explicitDirectories)directoryNode(path);
    for(const file of files){
      const parent=directoryNode(file.path.split('/').slice(0,-1).join('/'));
      const row=document.createElement('article'); row.className='agent-studio-work-file';
      if(file.status==='new'||file.status==='modified')row.classList.add('is-changed');
      const main=document.createElement('button'); main.type='button'; main.className='agent-studio-work-file-main'; main.dataset.workspaceRead=file.path;main.title=`双击在新页面预览：${file.path}`;main.setAttribute('aria-label',`预览项目文件：${file.path}`);
      if(file.status==='conflict'&&!workFiles.some(item=>item.path===file.path))main.disabled=true;
      const extension=file.path.split('/').pop().split('.').pop().toLowerCase();
      const icon=document.createElement('span');icon.className='agent-studio-work-file-icon';
      icon.dataset.type=['py','js','jsx','ts','tsx','java','go','rs','c','cpp','h','hpp','css','html','htm','sql','sh'].includes(extension)?'code':['csv','json','yaml','yml','xml'].includes(extension)?'data':['md','txt','pdf','docx','xlsx'].includes(extension)?'document':'other';
      icon.textContent=extension&&extension!==file.path.split('/').pop().toLowerCase()?extension.slice(0,3).toUpperCase():(extension||'FILE').slice(0,3).toUpperCase();
      const path=document.createElement('span'); path.textContent=file.path.split('/').pop(); path.title=file.path;
      if(serverFilePaths.has(file.path)&&!workSyncConflicts.has(file.path))main.dataset.workspaceMovable='';
      main.append(icon,path); row.append(main);
      const actions=document.createElement('div'); actions.className='agent-studio-work-file-actions';
      const status=document.createElement('span'); status.className=`agent-studio-work-file-status is-${file.status}`;
      status.textContent=file.status==='new'?'新增':file.status==='modified'?'已修改':'已同步'; actions.append(status);
      if(workSyncConflicts.has(file.path)){
        status.textContent='冲突';status.className='agent-studio-work-file-status is-conflict';
        for(const [choice,label] of [['local','用本地'],['server','用服务端']]){
          const resolve=document.createElement('button');resolve.type='button';resolve.className='agent-studio-work-file-keep';resolve.dataset.workspaceResolve=choice;resolve.dataset.workspacePath=file.path;resolve.textContent=label;
          resolve.setAttribute('aria-label',`${file.path} ${label}版本`);actions.append(resolve);
        }
      }
      row.append(actions); parent.append(row);
    }
    root.scrollTop=scrollTop;
  }

  function updateDownloadAllButton() {
    el('agentStudioDownloadAllButton').disabled=(!workFiles.length&&!workDirectoryState?.directories?.length)||Boolean(workDownloadAllPromise||workClosing||workIsSending||workManualUploadPromise);
  }

  function workspaceFileWasDownloaded(file) {
    return workDownloadedFiles.get(`${workAgent?.id}:${file.path}`)===file.content_sha256;
  }

  function rememberWorkspaceFileDownload(agentId,path,hash,button) {
    if(!hash)return;
    workDownloadedFiles.set(`${agentId}:${path}`,hash);
    button?.classList.add('is-downloaded');
  }

  function escapeWorkspacePreview(value) {
    return String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  }

  function workspacePreviewDocument(file) {
    const path=file.path||'',name=path.split('/').pop()||'项目文件',extension=name.split('.').pop().toLowerCase();
    const isHtml=['html','htm'].includes(extension);
    if(isHtml&&!file.truncated){
      const title=escapeWorkspacePreview(name);
      const source=escapeWorkspacePreview(file.content||'');
      return `<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; media-src data:; style-src 'unsafe-inline'; frame-src data:; object-src data:; img-src data:; base-uri 'none'; form-action 'none'">
<title>${title}</title>
<style>html,body{height:100%;margin:0}iframe{display:block;width:100%;height:100%;border:0}</style>
</head><body><iframe class="html-preview" title="${title}" allowfullscreen sandbox="allow-scripts" srcdoc="${source}"></iframe></body></html>`;
    }
    let content='';
    if(file.media_type==='application/pdf'&&file.content_base64){
      content=`<iframe class="pdf-preview" title="${escapeWorkspacePreview(name)}" src="data:application/pdf;base64,${file.content_base64}"></iframe>`;

    }else{
      const source=String(file.preview_text??file.content??''),lines=source.slice(0,200000).split(/\r\n|[\n\r\u0085\u2028\u2029]/);
      const text=lines.slice(0,2000).join('\n'),truncated=file.truncated||source.length>200000||lines.length>2000;
      if(file.is_binary&&!file.preview_text)content='<p class="preview-note">此文件格式暂时无法生成文字预览；项目文件仍会自动同步到本地目录。</p>';
      else if(extension==='md'||extension==='markdown'){
        const rendered=document.createElement('div');
        if(window.ManagerFileContent)window.ManagerFileContent.render(rendered,text,truncated?'plaintext':'markdown');
        else rendered.textContent=text;
        rendered.querySelectorAll('a[href]').forEach(link=>{link.target='_blank';link.rel='noopener noreferrer';});
        content=rendered.innerHTML;
      }else content=`<pre class="text-preview"><code>${escapeWorkspacePreview(text||'文件没有可预览的文字内容')}</code></pre>`;
      if(truncated){
        const note=isHtml?'HTML 超过在线预览上限，以下仅显示部分源码。请回到项目文件列表，右键下载完整文件后用浏览器打开。':'内容较多，预览已截取。可从项目文件列表下载完整文件。';
        content='<p class="preview-note">'+note+'</p>'+content;
      }
    }
    const shell=getComputedStyle(document.querySelector('#shell')||document.body);
    const theme=['--brand','--panel','--text','--muted','--line'].map(name=>`${name}:${shell.getPropertyValue(name).trim()||'initial'}`).join(';');
    const status=file.status==='new'?'新增':file.status==='modified'?'已修改':file.status==='conflict'?'冲突':'已同步';
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; frame-src data:; object-src data:; img-src data:; base-uri 'none'; form-action 'none'"><title>${escapeWorkspacePreview(name)}</title><style>:root{${theme}}*{box-sizing:border-box}body{margin:0;background:color-mix(in srgb,var(--panel) 90%,var(--brand));color:var(--text);font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}.head{position:sticky;top:0;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 22px;border-bottom:1px solid var(--line);background:var(--panel)}h1{margin:0;font-size:16px;overflow-wrap:anywhere}.path{margin:3px 0 0;color:var(--muted);font-size:12px;overflow-wrap:anywhere}.status{flex:none;padding:4px 9px;border-radius:999px;color:var(--brand);background:color-mix(in srgb,var(--brand) 10%,var(--panel));font-size:11px}.viewer{width:min(1000px,calc(100% - 32px));min-height:calc(100vh - 94px);margin:18px auto;padding:24px;border:1px solid var(--line);border-radius:14px;background:var(--panel);box-shadow:0 8px 24px color-mix(in srgb,var(--brand) 8%,transparent);overflow:auto}.text-preview{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.7 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}.markdown-preview{overflow-wrap:anywhere}.markdown-preview pre{max-width:100%;overflow:auto;padding:14px;border-radius:8px;background:color-mix(in srgb,var(--brand) 6%,var(--panel))}.markdown-preview table{display:block;max-width:100%;overflow:auto;border-collapse:collapse}.markdown-preview th,.markdown-preview td{padding:7px 10px;border:1px solid var(--line)}.markdown-preview img{max-width:100%;height:auto}.pdf-preview{display:block;width:100%;height:calc(100vh - 150px);border:0}.preview-note{margin:0;color:var(--muted)}@media(max-width:600px){.head{padding:12px}.viewer{width:calc(100% - 16px);margin:8px auto;padding:14px}}</style></head><body><header class="head"><div><h1>${escapeWorkspacePreview(name)}</h1><p class="path">${escapeWorkspacePreview(path)}</p></div><span class="status">${status}</span></header><main class="viewer">${content}</main></body></html>`;
  }

  async function openWorkspaceFilePreview(path,button) {
    const agent=workAgent;if(!agent)return;
    const previewWindow=window.open('about:blank','_blank');
    if(!previewWindow){await uiAlert('浏览器阻止了预览窗口，请允许弹出窗口后重试。');return;}
    previewWindow.opener=null;previewWindow.document.title='正在加载项目文件…';previewWindow.document.body.textContent='正在读取项目文件…';
    button.disabled=true;
    try {
      const result=await api(`${base}/agents/${agent.id}/workspace/files/read`,{method:'POST',body:JSON.stringify({path,preview:true})});
      if(String(workAgent?.id)!==String(agent.id)||previewWindow.closed)return;
      const url=URL.createObjectURL(new Blob([workspacePreviewDocument(result.file)],{type:'text/html;charset=utf-8'}));
      previewWindow.addEventListener('load',()=>URL.revokeObjectURL(url),{once:true});previewWindow.location.replace(url);
    } catch(error) {
      if(!previewWindow.closed){previewWindow.document.title='项目文件预览失败';previewWindow.document.body.textContent=`预览失败：${error.message}`;}
      setWorkspaceStatus(error.message);
    } finally {if(button.isConnected)button.disabled=false;}
  }

  function workspaceFileBytes(file) {
    return file.is_binary
      ? Uint8Array.from(atob(file.content_base64||''),character=>character.charCodeAt(0))
      : new TextEncoder().encode(file.content||'');
  }

  async function downloadWorkspaceFile(path,button) {
    const agent=workAgent;if(!agent)return;
    let handle=null;
    try {handle=await loadProjectHandle(agent.id);} catch(_) {}
    if(String(workAgent?.id)!==String(agent.id))return;
    if(handle){await keepWorkspaceFile(path,button);return;}
    button.disabled=true;setWorkspaceStatus(`正在下载${path}…`);
    try {
      const {file}=await api(`${base}/agents/${agent.id}/workspace/files/read`,{method:'POST',body:JSON.stringify({path})});
      if(String(workAgent?.id)!==String(agent.id))return;
      const url=URL.createObjectURL(new Blob([workspaceFileBytes(file)],{type:file.media_type||'application/octet-stream'}));
      const link=document.createElement('a');link.href=url;link.download=path.split('/').join('__');document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      rememberWorkspaceFileDownload(agent.id,path,file.content_sha256,button);
      setWorkspaceStatus(`已下载${path}到浏览器下载目录`);
    }catch(error){setWorkspaceStatus(error.message||'下载文件失败。');await uiAlert(error.message||'下载文件失败。');}
    finally {if(button.isConnected)button.disabled=false;}
  }

  async function downloadAllWorkspaceFiles(folder='',button=el('agentStudioDownloadAllButton')) {
    const agent=workAgent;
    if(!agent)return;
    if(!folder&&!workFiles.length&&!workDirectoryState?.directories?.length){setWorkspaceStatus('服务器工作区没有可下载的文件。');return;}
    if(workIsSending||workClosing||workManualUploadPromise||workDownloadAllPromise){setWorkspaceStatus('请等待当前工作完成后再下载全部文件。');return;}
    button.disabled=true;setWorkspaceStatus(folder?`正在打包文件夹 ${folder}…`:'正在准备完整项目 ZIP…');
    workDownloadAllPromise=(async()=>{
      try {
        if(!workServerOnly)await syncWorkProject(true);
        if(String(workAgent?.id)!==String(agent.id))return;
        const query=folder?`?folder=${encodeURIComponent(folder)}`:'';
        const response=await fetch(`${base}/agents/${agent.id}/workspace/download${query}`,{method:'GET',credentials:'same-origin'});
        if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(data.error||data.message||`下载失败（${response.status}）`);}
        const blob=await response.blob();
        if(String(workAgent?.id)!==String(agent.id))return;
        const disposition=response.headers.get('Content-Disposition')||'';
        const encodedName=disposition.match(/filename\*=UTF-8''([^;]+)/i);
        let filename=`${folder.split('/').pop()||agent.project_name||'project'}.zip`;
        if(encodedName){try{filename=decodeURIComponent(encodedName[1]);}catch(_) {}}
        const url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download=filename;document.body.append(link);link.click();link.remove();
        setTimeout(()=>URL.revokeObjectURL(url),60000);
        setWorkspaceStatus(folder?`已下载文件夹 ${folder}`:`已下载完整项目 ZIP（${workFiles.length}个文件）`);
      }catch(error){
        if(String(workAgent?.id)===String(agent.id)){setWorkspaceStatus(error.message||'下载全部文件失败。');await uiAlert(error.message||'下载全部文件失败。');}
      }finally{
        workDownloadAllPromise=null;
        if(button.isConnected)button.disabled=false;
        updateDownloadAllButton();
      }
    })();
    await workDownloadAllPromise;
  }

  function selectWorkspaceDirectory(path) {
    workUploadDirectory=path;
    renderWorkspaceFiles();
  }

  async function editWorkspaceTree(action,path,directory='') {
    const agent=workAgent,revision=workDirectoryState?.revision;
    if(!agent||!revision)return;
    if(workIsSending||workClosing||workSyncPromise||workManualUploadPromise||workDownloadAllPromise||workHistoryBusy){
      setWorkspaceStatus('请等待当前操作完成后再整理项目文件。');return;
    }
    if([...workSyncConflicts.keys()].some(item=>item===path||item.startsWith(path+'/'))){
      setWorkspaceStatus('请先处理该路径下的同步冲突。');return;
    }
    workManualUploadPromise=(async()=>{
      try {
        if(action.startsWith('create_')){
          const kind=action==='create_directory'?'文件夹':'文件';
          const value=await workHistoryDialog(uiPrompt,`在「${directory||'项目根目录'}」新建${kind}，请输入名称`,'');
          if(value===false||value==null)return;
          const name=String(value).trim();
          if(!name||/[\\/]/.test(name)||ignoredProjectPath(name)||name==='.'||name==='..'){
            throw new Error(`请输入有效的${kind}名称`);
          }
          path=directory?`${directory}/${name}`:name;
        }else if(action.startsWith('delete_')){
          const subject=action==='delete_directory'?'文件夹及其中的全部内容':'文件';
          if(!await workHistoryDialog(uiConfirm,`确定删除${subject}「${path}」？`,{danger:true,okLabel:'删除'}))return;
        }
        const result=await api(`${base}/agents/${agent.id}/workspace/sync`,{
          method:'POST',body:JSON.stringify({edit:{action,path,directory,revision}}),
        });
        workFiles=result.files;
        workDirectoryState=result;
        renderWorkspaceFiles();
        if(!workServerOnly)await syncWorkProject(true);
        if(action.startsWith('create_')&&directory){
          [...el('agentStudioWorkspaceFiles').querySelectorAll('details[data-workspace-directory]')]
            .find(item=>item.dataset.workspaceDirectory===directory)?.setAttribute('open','');
        }
        setWorkspaceStatus(action==='move_file'?`已移动到：${directory||'项目根目录'}`:
          action.startsWith('create_')?`已新建：${path}`:'已删除');
      }catch(error){
        await refreshWorkspaceFiles();
        setWorkspaceStatus(error.message);
        await workHistoryDialog(uiAlert,error.message);
      }finally{
        workManualUploadPromise=null;
        updateDownloadAllButton();
      }
    })();
    await workManualUploadPromise;
  }

  function showWorkspaceMenu(event,file,directory) {
    const menu=el('agentStudioWorkspaceMenu');
    if(menu.matches(':popover-open'))menu.hidePopover();
    const positionMenu=()=>{
      const bounds=menu.getBoundingClientRect();
      menu.style.left=`${Math.max(8,Math.min(event.clientX,window.innerWidth-bounds.width-8))}px`;
      menu.style.top=`${Math.max(8,Math.min(event.clientY,window.innerHeight-bounds.height-8))}px`;
      menu.querySelector('button:not(:disabled)')?.focus({preventScroll:true});
    };
    const addAction=(label,action,{danger=false,disabled=false}={})=>{
      const button=document.createElement('button');
      button.type='button';button.textContent=label;button.disabled=disabled;
      button.setAttribute('role','menuitem');
      if(danger)button.className='is-danger';
      button.addEventListener('click',action);
      menu.append(button);
      return button;
    };
    const edit=(action,path,target)=>{
      menu.hidePopover();
      editWorkspaceTree(action,path,target);
    };
    const renderActions=()=>{
      menu.replaceChildren();
      if(!file){
        const target=directory||workUploadDirectory;
        addAction('新建文件',()=>edit('create_file','',target));
        addAction('新建文件夹',()=>edit('create_directory','',target));
        if(!directory)return;
        if(workDirectoryState?.directories?.some(item=>item.path===directory)){
          addAction('下载文件夹',event=>{menu.hidePopover();downloadAllWorkspaceFiles(directory,event.currentTarget);});
        }
        addAction('删除文件夹',()=>edit('delete_directory',directory),{danger:true});
        return;
      }
      const path=file.dataset.workspaceRead;
      const entry=workFiles.find(item=>item.path===path);
      if(entry){
        const download=addAction('下载文件',event=>{menu.hidePopover();downloadWorkspaceFile(path,event.currentTarget);});
        if(workspaceFileWasDownloaded(entry))download.classList.add('is-downloaded');
      }
      const parent=path.split('/').slice(0,-1).join('/');
      const targets=['',...(workDirectoryState?.directories||[]).map(item=>item.path)].filter(target=>target!==parent);
      addAction('移动到文件夹…',()=>{
        menu.replaceChildren();
        addAction('返回',()=>{renderActions();positionMenu();});
        for(const target of targets)addAction(target||'项目根目录',()=>edit('move_file',path,target));
        positionMenu();
      },{disabled:!targets.length});
      addAction('删除文件',()=>edit('delete_file',path),{danger:true});
    };
    renderActions();
    menu.style.left=`${event.clientX}px`;
    menu.style.top=`${event.clientY}px`;
    menu.showPopover();
    positionMenu();
  }

  async function handleManualProjectUpload(input) {
    const agent=workAgent,directory=input.webkitdirectory?'':workUploadDirectory;
    if(!agent)return;
    if(!input.files?.length){setWorkspaceStatus('所选文件夹没有可读取的文件。');return;}
    if(workIsSending||workClosing||workSyncPromise||workManualUploadPromise||workDownloadAllPromise){setWorkspaceStatus('请等待当前工作完成后再上传本地文件。');input.value='';return;}
    const buttons=[el('agentStudioManualUploadButton'),el('agentStudioManualFileUploadButton')];
    buttons.forEach(button=>{button.disabled=true;});
    setWorkspaceStatus('正在检查本地新增文件…');
    workManualUploadPromise=(async()=>{
      try {
        const result=await uploadManualProjectFiles(agent,input.files,(uploaded,total)=>{
          if(total)setWorkspaceStatus(`正在上传项目文件 · 已保存 ${uploaded}/${total}`);
        },directory);
        if(String(workAgent?.id)!==String(agent.id))return;
        await refreshWorkspaceFiles();
        setWorkspaceStatus(`上传完成：新增${result.uploaded}个文件，跳过${result.skipped}个已有、冲突或过滤文件`);
      }catch(error){
        if(String(workAgent?.id)===String(agent.id)){setWorkspaceStatus(error.message||'上传本地文件失败。');await uiAlert(error.message||'上传本地文件失败。');await refreshWorkspaceFiles();}
      }finally {workManualUploadPromise=null;input.value='';buttons.forEach(button=>{button.disabled=false;});updateDownloadAllButton();}
    })();
    await workManualUploadPromise;
  }

  function renderWorkMessages(messages=[],append=false) {
    const root=el('agentStudioWorkMessages');
    if(!append)root.replaceChildren();
    else root.querySelector('.chat-empty')?.remove();
    if(!messages.length){
      root.innerHTML='<div class="chat-empty"><div class="chat-empty-mark">✦</div><h3>开始一个项目任务</h3><p>用自然语言描述任务，智能体会先阅读项目文件，再生成新文件、排查并修复代码问题，或修改现有功能。例如：“新增导出功能”或“修复登录页报错”。</p></div>';return;
    }
    for(const message of messages){
      const assistant=message.role!=='user';
      const article=document.createElement('article'); article.className=`chat-message${assistant?'':' user'}`;
      let avatar;
      if(assistant){avatar=document.createElement('span');avatar.className='chat-avatar';const image=document.createElement('img');image.src='/myai/manager/assets/manager/chat/avatar-assistant.png?v=20261008-images-01';image.alt='AI助手';image.loading='lazy';avatar.append(image);}
      else if(typeof managerChatUserAvatarMarkup==='function'){const wrapper=document.createElement('span');wrapper.innerHTML=managerChatUserAvatarMarkup();avatar=wrapper.firstElementChild;}
      else {avatar=document.createElement('span');avatar.className='chat-avatar';avatar.textContent='我';}
      if(assistant&&message.id!=null)article.dataset.workMessageId=String(message.id);
      const content=document.createElement('div'); content.className='chat-message-content';
      const bubble=document.createElement('div'); bubble.className=`chat-bubble${assistant?' chat-markdown':''}`;
      if(assistant&&typeof window.renderManagerMarkdown==='function')bubble.innerHTML=window.renderManagerMarkdown(message.content||'');
      else bubble.textContent=message.content||'';
      content.append(bubble);
      if(assistant&&message.metrics){
        const metrics=message.metrics,usage=metrics.token_usage;
        const pills=document.createElement('div');pills.className='chat-message-metrics';
        const addMetric=(className,text,title='')=>{const pill=document.createElement('span');pill.className=`chat-stat-pill ${className}`;pill.textContent=text;if(title)pill.title=title;pills.append(pill);};
        if(metrics.elapsed_seconds!=null)addMetric('chat-stat-elapsed',`耗时${Number(metrics.elapsed_seconds).toFixed(2)}秒`,'服务端耗时：从服务端开始处理（含工作区排队）到答复保存；不含页面前后的本地同步。');
        const fileOperationTools=new Set(['write_file','generate_document','generate_spreadsheet','create_directory','delete_directory','move_directory','rename_directory','delete_file','move_file','rename_file','copy_file','move_files','replace_text']);
        const fileOperationCount=(Array.isArray(message.trace)?message.trace:[]).filter(item=>{
          if(!item||!fileOperationTools.has(item.tool)||item.status==='failed'||item.status==='running')return false;
          try{return !JSON.parse(item.output||'null')?.error;}catch{return true;}
        }).length;
        if(usage){
          const input=usage.prompt_tokens??usage.input_tokens,output=usage.completion_tokens??usage.output_tokens;
          const total=usage.total_tokens??((Number(input)||0)+(Number(output)||0));
          const display=value=>Math.max(0,Number(value)||0).toLocaleString();
          addMetric('chat-stat-token',`Token${display(total)}`);
          const generationSeconds=Number(metrics.generation_seconds),outputTokens=Number(output);
          if(generationSeconds>0&&outputTokens>0)addMetric('chat-stat-speed',`请求速率${(outputTokens/generationSeconds).toFixed(1)}tokens/s`);
        }
        addMetric('chat-stat-file-operations',`文件操作${fileOperationCount}次`);
        if(pills.childElementCount)content.append(pills);
      }
      if(assistant&&message.id!=null)restoreWorkProgressArchive(workAgent?.id,activeWorkConversationId,message.id,content);
      article.append(avatar,content); root.append(article);
    }
    requestAnimationFrame(()=>{root.scrollTop=root.scrollHeight;});
  }

  async function loadWorkConversation(conversationId, {skipInitialRender=false}={}) {
    const agent=workAgent;if(!agent||!conversationId)return;
    activeWorkConversationId=String(conversationId);if(!skipInitialRender)renderWorkConversations();
      const result=await api(`${base}/agents/${agent.id}/conversations/${conversationId}`,{method:'POST',body:JSON.stringify({})});
    if(String(workAgent?.id)!==String(agent.id)||activeWorkConversationId!==String(conversationId))return;
    renderWorkConversations(); renderWorkMessages(result.messages||[]);
  }

  function renderWorkConversations() {
    const root=el('agentStudioConversationList'),selectAll=el('agentStudioConversationSelectAll'); root.replaceChildren();
    const historyLocked=workIsSending||workHistoryBusy;
    const disabled=historyLocked;
    el('agentStudioNewConversation').disabled=disabled;
    const batch=el('agentStudioConversationBatch');
    batch.textContent=workBatchMode?(workSelectedConversationIds.length?`删除选中（${workSelectedConversationIds.length}）`:'取消批量操作'):'批量操作';
    batch.classList.toggle('danger',workBatchMode&&workSelectedConversationIds.length>0);
    batch.disabled=disabled||!workConversations.length;
    selectAll.hidden=!workBatchMode||!workConversations.length;
    selectAll.disabled=disabled;
    const allSelected=workConversations.length>0&&workConversations.every(item=>workSelectedConversationIds.includes(String(item.id)));
    selectAll.textContent=allSelected?'取消全选':'全选';selectAll.setAttribute('aria-pressed',String(allSelected));
    if(!workConversations.length){root.innerHTML='<p class="agent-studio-empty">暂无对话</p>';root.append(selectAll);pendingWorkConversationReflow=null;return;}
    for(const conversation of workConversations.slice().sort((a,b)=>Number(Boolean(b.is_pinned))-Number(Boolean(a.is_pinned)))){
      const id=String(conversation.id),row=document.createElement('div');row.className='agent-studio-conversation-row';
      row.classList.toggle('active',id===activeWorkConversationId);
      if(workBatchMode){
        const select=document.createElement('button');select.type='button';select.className='chat-session-select';select.setAttribute('role','checkbox');select.dataset.workSelect=id;
        const selected=workSelectedConversationIds.includes(id);select.setAttribute('aria-checked',String(selected));select.textContent=selected?'✓':'';select.classList.toggle('selected',selected);select.disabled=disabled;select.setAttribute('aria-label',`选择对话：${conversation.title||'新对话'}`);row.append(select);
      }
      const button=document.createElement('button'); button.type='button'; button.className='agent-studio-conversation-item chat-session';
      button.classList.toggle('active',id===activeWorkConversationId);button.classList.toggle('batch',workBatchMode);
      const isRunning=String(workRunningConversationId)===id;
      button.classList.toggle('is-running',isRunning);
      button.dataset.workConversation=id;button.disabled=workHistoryBusy;button.setAttribute('aria-current',id===activeWorkConversationId?'true':'false');button.setAttribute('aria-haspopup','menu');button.setAttribute('aria-keyshortcuts','ContextMenu Shift+F10');
      if(conversation.is_pinned){const pin=document.createElement('span');pin.className='chat-session-pin';pin.setAttribute('role','img');pin.setAttribute('aria-label','已置顶');pin.title='已置顶';pin.textContent='📌';button.append(pin);}
      const title=document.createElement('span'); title.className='chat-session-name';title.textContent=conversation.title||'新对话'; title.title=title.textContent;
      button.append(title);
      if(isRunning){const running=document.createElement('span');running.className='agent-studio-conversation-status';running.setAttribute('role','status');running.textContent='执行中';button.append(running);}
      row.append(button);
      if(conversation.is_pinned){row.classList.add('is-pinned');button.title=`已置顶：${title.textContent}`;}
      root.append(row);
    }
    root.append(selectAll);
    const reflowTops=pendingWorkConversationReflow;pendingWorkConversationReflow=null;
    if(reflowTops)animateWorkConversationReflow(reflowTops);
  }

  function closeWorkConversationMenu(restoreFocus=false) {
    if(!workConversationMenuCleanup)return;
    workConversationMenuCleanup(restoreFocus);
    workConversationMenuCleanup=null;
  }

  function showWorkConversationMenu(event, conversationId) {
    closeWorkConversationMenu();
    const conversation=workConversations.find(item=>String(item.id)===String(conversationId));
    if(!conversation)return;
    const menu=document.createElement('div');menu.className='agent-studio-conversation-menu';menu.setAttribute('role','menu');menu.setAttribute('aria-label',`对话“${conversation.title||'新对话'}”操作`);menu.setAttribute('popover','manual');menu.setAttribute('data-manager-select-root','');menu.dataset.theme=document.querySelector('#shell')?.dataset.theme||'ocean';
    const titleButton=[...el('agentStudioConversationList').querySelectorAll('[data-work-conversation]')].find(item=>item.dataset.workConversation===String(conversationId));
    const entries=[
      [conversation.is_pinned?'取消置顶':'置顶',()=>setWorkConversationPinned(conversationId,!Boolean(conversation.is_pinned))],
      ['重命名',()=>renameWorkConversation(conversationId)],
      ['删除',()=>deleteWorkConversations([conversationId]),'is-danger'],
    ];
    for(const [label,action,className=''] of entries){
      const item=document.createElement('button');item.type='button';item.setAttribute('role','menuitem');item.textContent=label;item.className=className;
      item.disabled=workIsSending||workHistoryBusy;
      item.addEventListener('click',()=>{closeWorkConversationMenu();action();});menu.append(item);
    }
    el('agentStudioWorkbench').append(menu);menu.showPopover();
    const bounds=menu.getBoundingClientRect(),x=Number.isFinite(event.clientX)?event.clientX:titleButton?.getBoundingClientRect().left||0,y=Number.isFinite(event.clientY)?event.clientY:titleButton?.getBoundingClientRect().bottom||0;
    menu.style.left=`${Math.max(4,Math.min(x,window.innerWidth-bounds.width-4))}px`;
    menu.style.top=`${Math.max(4,Math.min(y,window.innerHeight-bounds.height-4))}px`;
    const items=[...menu.querySelectorAll('[role="menuitem"]')];items[0]?.focus();
    const dismiss=ev=>{
      if(ev.type==='pointerdown'&&menu.contains(ev.target))return;
      if(ev.type==='keydown'){
        if(['ArrowDown','ArrowUp','Home','End'].includes(ev.key)){
          ev.preventDefault();const index=items.indexOf(document.activeElement),step=ev.key==='ArrowDown'?1:-1;
          items[ev.key==='Home'?0:ev.key==='End'?items.length-1:(index+step+items.length)%items.length]?.focus();return;
        }
        if(ev.key!=='Escape'&&ev.key!=='Tab')return;
        ev.preventDefault();
        if(ev.key==='Tab'){menu.remove();document.removeEventListener('pointerdown',dismiss);document.removeEventListener('keydown',dismiss);workConversationMenuCleanup=null;titleButton?.focus();return;}
      }
      const restore=ev.type==='keydown';menu.remove();document.removeEventListener('pointerdown',dismiss);document.removeEventListener('keydown',dismiss);
      workConversationMenuCleanup=null;
      if(restore)titleButton?.focus();
    };
    workConversationMenuCleanup=restore=>{menu.remove();document.removeEventListener('pointerdown',dismiss);document.removeEventListener('keydown',dismiss);if(restore)titleButton?.focus();};
    document.addEventListener('pointerdown',dismiss);document.addEventListener('keydown',dismiss);
  }

  async function setWorkConversationPinned(conversationId, pinned) {
    if(!workAgent||workIsSending||workHistoryBusy)return;
    const agent=workAgent,conversation=workConversations.find(item=>String(item.id)===String(conversationId));
    if(!conversation)return;
    workHistoryBusy=true;renderWorkConversations();
    try {
      const result=await api(`${base}/agents/${agent.id}/conversations/${conversationId}/pin`,{method:'POST',body:JSON.stringify({is_pinned:pinned})});
      if(String(workAgent?.id)===String(agent.id))conversation.is_pinned=Boolean(result.is_pinned);
    } catch(error) {await workHistoryDialog(uiAlert,`更新置顶状态失败：${error.message}`);}
    finally {workHistoryBusy=false;renderWorkConversations();}
  }

  async function loadWorkConversations(selectId='', {skipInitialRender=false}={}) {
    const agent=workAgent;if(!agent)return;
      const result=await api(`${base}/agents/${agent.id}/conversations/query`,{method:'POST',body:JSON.stringify({})});
    if(String(workAgent?.id)!==String(agent.id))return;
    workConversations=result.conversations||[];
    workSelectedConversationIds=workSelectedConversationIds.filter(id=>workConversations.some(item=>String(item.id)===id));
    const conversationId=[selectId,activeWorkConversationId,workConversations[0]?.id].find(id=>id&&workConversations.some(item=>String(item.id)===String(id)));
    if(conversationId&&workConversations.some(item=>String(item.id)===String(conversationId)))await loadWorkConversation(conversationId,{skipInitialRender});
    else {activeWorkConversationId='';renderWorkConversations();renderWorkMessages([]);}
  }

  async function createWorkConversation() {
    if(!workAgent||workIsSending||workHistoryBusy)return;
    const agent=workAgent;
    workHistoryBusy=true;renderWorkConversations();
    try {
      const result=await api(`${base}/agents/${agent.id}/conversations`,{method:'POST',body:JSON.stringify({})});
      if(String(workAgent?.id)!==String(agent.id))return;
      await loadWorkConversations(result.conversation.id);
      el('agentStudioWorkInput').focus();
    } catch(error) {setWorkspaceStatus(error.message);await workHistoryDialog(uiAlert,error.message);}
    finally {workHistoryBusy=false;renderWorkConversations();}
  }

  function workHistoryDialog(show,...args) {
    return studioDialog(el('agentStudioWorkbench'),show,...args);
  }

  async function studioDialog(dialog,show,...args) {
    if(!el('modal')||!dialog?.open)return show(...args);
    const layer=document.createElement('dialog');
    layer.id='agentStudioConfirmLayer';
    layer.className='agent-studio-confirm-layer';
    layer.setAttribute('aria-label','确认操作');
    dialog.append(layer);
    dialog.classList.add('workbench-modal-open');
    try {return await showManagerModalInLayer(layer,show,...args);}
    finally {dialog.classList.remove('workbench-modal-open');layer.remove();}
  }

  async function renameWorkConversation(conversationId) {
    if(!workAgent||workIsSending||workHistoryBusy)return;
    const agent=workAgent,conversation=workConversations.find(item=>String(item.id)===conversationId);
    if(!conversation)return;
    const value=await workHistoryDialog(uiPrompt,'请输入新的对话名称',conversation.title||'新对话');
    if(value===false||value===null)return;
    const title=value.trim()||'未命名对话';
    if(title.length>160){await workHistoryDialog(uiAlert,'对话名称不能超过160个字符');return;}
    if(workIsSending||workHistoryBusy||String(workAgent?.id)!==String(agent.id))return;
    workHistoryBusy=true;renderWorkConversations();
    try {
      const result=await api(`${base}/agents/${agent.id}/conversations/${conversationId}/rename`,{method:'POST',body:JSON.stringify({title})});
      if(String(workAgent?.id)===String(agent.id))conversation.title=result.conversation.title;
    } catch(error) {await workHistoryDialog(uiAlert,error.message);}
    finally {workHistoryBusy=false;renderWorkConversations();}
  }

  let pendingWorkConversationReflow=null;

  function animateWorkConversationReflow(previousTops) {
    if (!previousTops?.size || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return;
    const root = el('agentStudioConversationList');
    for (const button of root.querySelectorAll('[data-work-conversation]')) {
      const id = String(button.dataset.workConversation), before = previousTops.get(id);
      if (before == null) continue;
      const row = button.parentElement || button.parentNode;
      if (!row?.animate) continue;
      const delta = before - row.getBoundingClientRect().top;
      if (Math.abs(delta) < 1) continue;
      row.animate([
        {transform: `translateY(${delta}px)`},
        {transform: 'translateY(0)'},
      ], {duration: 280, easing: 'cubic-bezier(.22,1,.36,1)'});
    }
  }

  async function deleteWorkConversations(ids) {
    if(!workAgent||workIsSending||workHistoryBusy)return;
    const agent=workAgent,selected=workConversations.filter(item=>ids.includes(String(item.id)));
    if(!selected.length)return;
    const target=selected.length===1?`对话“${selected[0].title||'新对话'}”`:`选中的${selected.length}个对话`;
    if(!await workHistoryDialog(uiConfirm,`确认删除${target}吗？对话消息将一并删除，项目文件保留。`))return;
    if(workIsSending||workHistoryBusy||String(workAgent?.id)!==String(agent.id))return;
    workHistoryBusy=true;renderWorkConversations();
    const root=el('agentStudioConversationList'),selectedIds=new Set(selected.map(item=>String(item.id)));
    const rows=[...root.querySelectorAll('[data-work-conversation]')]
      .filter(button=>selectedIds.has(String(button.dataset.workConversation)))
      .map(button=>button.parentElement||button.parentNode).filter(Boolean);
    const previousTops=new Map();
    for(const button of root.querySelectorAll('[data-work-conversation]')){
      if(selectedIds.has(String(button.dataset.workConversation)))continue;
      const row=button.parentElement||button.parentNode;
      if(row?.getBoundingClientRect)previousTops.set(String(button.dataset.workConversation),row.getBoundingClientRect().top);
    }
    /* Every selected row dissolves on its own; requests run alongside the particles. */
    const motions=rows.map(row=>animateManagerCardDelete(row,{collapse:false}));
    const request=(async()=>{
      for(const conversation of selected){
        const result=await api(`${base}/agents/${agent.id}/conversations/${conversation.id}/delete`,{method:'POST',body:JSON.stringify({})});
        if(result?.success===false)throw new Error(result.error||'删除失败');
      }
      return true;
    })().then(()=>({ok:true}),error=>({ok:false,error}));
    let succeeded=false;
    try {
      await Promise.all(motions);
      rows.forEach(row=>{row.style.visibility='hidden';});
      const outcome=await request;
      if(!outcome.ok)throw outcome.error;
      succeeded=true;
      if(String(workAgent?.id)===String(agent.id)){workBatchMode=false;workSelectedConversationIds=[];}
    } catch(error) {
      rows.forEach(row=>{row.style.visibility='';});
      await workHistoryDialog(uiAlert,`删除对话失败：${error.message}`);
    } finally {
      workHistoryBusy=false;
      if(String(workAgent?.id)===String(agent.id)){
        const reflowTops=succeeded?previousTops:null;
        if(reflowTops)pendingWorkConversationReflow=reflowTops;
        await loadWorkConversations('', {skipInitialRender:Boolean(reflowTops)}).catch(error=>workHistoryDialog(uiAlert,error.message));
        if(!workConversations.length)await createWorkConversation();
        if(pendingWorkConversationReflow)pendingWorkConversationReflow=null;
      }
    }
  }

  function raiseWorkbenchPopover(element, forceTop = false) {
    if(!element)return;
    element.setAttribute('popover','manual');
    element.dataset.agentStudioWorkbenchPopover='true';
    try{
      const open=element.matches(':popover-open');
      if(open && forceTop)element.hidePopover?.();
      if(!open || forceTop)element.showPopover?.();
    }catch(_) {}
  }
  function raiseWorkbenchOverlayControls() {
    if(!el('agentStudioWorkbench')?.open)return;
    const pet=el('wichat-pet');
    if(pet){try{if(pet.matches(':popover-open'))pet.hidePopover?.();pet.showPopover?.();}catch(_) {}}
    raiseWorkbenchPopover(el('openPersonalFavorites'));
    const favoritesPanel=el('personalFavoritesPanel');
    if(favoritesPanel&&!favoritesPanel.hidden)raiseWorkbenchPopover(favoritesPanel);
    const quickAccessBackdrop=el('quickAccessBackdrop');
    if(quickAccessBackdrop&&!quickAccessBackdrop.hidden)raiseWorkbenchPopover(quickAccessBackdrop);
    const quickAccessPanel=el('quickAccessPanel');
    if(quickAccessPanel&&!quickAccessPanel.hidden)raiseWorkbenchPopover(quickAccessPanel);
    const settingsPanel=el('settingsPanel');
    if(settingsPanel&&!settingsPanel.classList.contains('hidden'))raiseWorkbenchPopover(settingsPanel);
  }
  window.raiseAgentStudioWorkbenchOverlayControls=raiseWorkbenchOverlayControls;

  // 设置抽屉从侧边栏打开时也要进入 top layer，否则会被工作台盖住。
  function raiseWorkbenchSettings() {
    if(!el('agentStudioWorkbench')?.open)return;
    const settingsPanel=el('settingsPanel');
    if(settingsPanel&&!settingsPanel.classList.contains('hidden'))raiseWorkbenchPopover(settingsPanel,true);
  }
  window.raiseAgentStudioWorkbenchSettings=raiseWorkbenchSettings;

  // 快捷入口配置面板从收藏箱左侧展开，必须重新入层以保持在收藏箱之上。
  function raiseWorkbenchQuickAccessControls() {
    if(!el('agentStudioWorkbench')?.open)return;
    const favoritesPanel=el('personalFavoritesPanel');
    if(favoritesPanel&&!favoritesPanel.hidden)raiseWorkbenchPopover(favoritesPanel);
    const quickAccessBackdrop=el('quickAccessBackdrop');
    if(quickAccessBackdrop&&!quickAccessBackdrop.hidden)raiseWorkbenchPopover(quickAccessBackdrop,true);
    const quickAccessPanel=el('quickAccessPanel');
    if(quickAccessPanel&&!quickAccessPanel.hidden)raiseWorkbenchPopover(quickAccessPanel,true);
  }
  window.raiseAgentStudioWorkbenchQuickAccess=raiseWorkbenchQuickAccessControls;

  function restoreWorkbenchOverlayControls() {
    [
      el('openPersonalFavorites'),
      el('personalFavoritesPanel'),
      el('quickAccessBackdrop'),
      el('quickAccessPanel'),
      el('settingsPanel')
    ].forEach(element=>{
      if(element?.dataset.agentStudioWorkbenchPopover!=='true')return;
      try{element.hidePopover?.();}catch(_) {}
      element.removeAttribute('popover');
      delete element.dataset.agentStudioWorkbenchPopover;
    });
  }

  function showLocalBridgeInstallDialog() {
    const dialog=el('agentStudioBridgeInstallDialog');
    setText('agentStudioBridgeInstallDescription',window.AgentStudioLocalFileBridge?.getLastError?.()?.message||'安装并激活本地文件桥接扩展后，WorkAgent 才能读写你选择的项目文件夹。');
    if(!dialog.open)dialog.showModal();
    dialog.focus?.();
  }

  async function ensureLocalBridgeAvailableForWork() {
    try {if(window.AgentStudioLocalFileBridge&&await window.AgentStudioLocalFileBridge.available({force:true}))return true;} catch(_) {}
    showLocalBridgeInstallDialog();
    return false;
  }

  async function openWorkAgent(agent) {
    if(!agent.is_demo&&!canManageAgent(agent)){await uiAlert('仅创建者或管理员可进入该工作型智能体。');return;}
    if(!agent.is_demo&&!await ensureLocalBridgeAvailableForWork())return;
    if(workAgent){await closeWorkAgent();if(workAgent)return;}
    workUploadDirectory='';workspaceDrag=null;
    workAgent=agent; activeWorkConversationId=''; workConversations=[]; workFiles=[];workPendingFiles=[];
    renderWorkPendingFiles();
    workBatchMode=false;workSelectedConversationIds=[];
    workLocalCache.clear();workSyncBaseline.clear();workSyncConflicts.clear();workLastFullScan=0;workServerRevision='';
    workDirectoryState=null;
    const usesAgentEngine=(agent.runtime_engine||defaultEngine)==='agent';
    setText('agentStudioWorkbenchTitle',agent.name||'工作模式');
    const projectDirectory=agent.project_name?`${agent.project_name}/`:'项目目录未绑定';
    setText('agentStudioWorkbenchDirectory',projectDirectory);
    el('agentStudioWorkbenchDirectory').title=`项目工作区根目录：${projectDirectory}`;
    setText('agentStudioWorkbenchProject',`${agent.project_name||'本地项目'} · ${usesAgentEngine?'Agent工具引擎':'纯Chat引擎'}`);
    setText('agentStudioWorkModeHint',usesAgentEngine
      ?'Agent引擎操作临时项目目录；每轮完成后自动同步到本地目录'
      :'Chat引擎生成变更并校验；每轮完成后自动同步到本地目录');
    setWorkspaceStatus('正在读取工作区…');
    el('agentStudioWorkspaceSearch').value='';
    if(!el('agentStudioWorkbench').open){
      workbenchCloseButtonOpenPending=true;
      el('agentStudioWorkbenchClose').hidePopover();
      el('agentStudioWorkbench').show();
      requestAnimationFrame(()=>{workbenchCloseButtonOpenPending=false;syncAgentStudioWorkbenchCloseButton();});
    }
    raiseWorkbenchOverlayControls();
    syncAgentStudioWorkbenchCloseButton();
    renderAgents();
    let handle=null,permission='denied';
    try {
      if(!agent.is_demo)handle=await loadProjectHandle(agent.id);
      if(handle)permission=await handle.queryPermission({mode:'readwrite'});
      if(handle?.bridgeAgentId&&permission!=='granted')permission=await handle.requestPermission({mode:'readwrite'});
      if(String(workAgent?.id)!==String(agent.id))return;
    } catch(error) {
      if(error.code==='LOCAL_FILE_BRIDGE_UNAVAILABLE'){
        clearInterval(workSyncTimer);workSyncTimer=null;
        el('agentStudioWorkbench').close();workAgent=null;workServerOnly=false;
        workLocalCache.clear();workSyncBaseline.clear();workSyncConflicts.clear();
        showLocalBridgeInstallDialog();
        return;
      }
      handle=null;permission='denied';
    }
    workServerOnly=!handle||permission!=='granted';
    const boundDirectoryName=handle?.name||agent.project_name||'本地项目';
    setText('agentStudioWorkbenchDirectory',`${boundDirectoryName}/`);
    el('agentStudioWorkbenchDirectory').title=`本地绑定目录：${boundDirectoryName}`;
    setText('agentStudioWorkbenchProject',`${boundDirectoryName} · ${usesAgentEngine?'Agent工具引擎':'纯Chat引擎'}`);
    if(workServerOnly){
      setText('agentStudioWorkModeHint',agent.is_demo?'项目文件和对话仅当前账号可见。':'本地自动同步不可用：项目保存在服务器，修改文件请用右侧下载后保存到本地。');
      setWorkspaceStatus(agent.is_demo?'个人示例项目 · 文件保存在服务器':handle?.bridgeAgentId?'本地目录权限未授权；请在扩展页面恢复原目录权限':handle?'本地目录权限未授权；请恢复原目录授权；如需更换目录，请新建智能体':'HTTP兼容模式 · 服务器工作区；修改文件请下载保存');
    }else{
      setText('agentStudioWorkModeHint',usesAgentEngine
        ?'Agent引擎操作临时项目目录；每轮完成后自动同步到本地目录'
        :'Chat引擎生成变更并校验；每轮完成后自动同步到本地目录');
      setWorkspaceStatus(`本地文件夹“${handle.name}”已绑定`);
    }
    if(!workServerOnly)await restoreWorkFingerprintCache(agent,handle);
    startWorkSync();
    let conversationsLoaded=false;
    const conversationsPromise=loadWorkConversations().then(()=>{conversationsLoaded=true;});
    const progress=workServerOnly?null:beginWorkspaceProgress('正在检查本地项目文件…');
    const projectPromise=workServerOnly
      ?refreshWorkspaceFiles()
      :(async()=>{
        let bindingError='';
        try {await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({local_project_bound:true})});}
        catch(error) {bindingError=error.message;}
        await syncWorkProject(false);
        if(bindingError)setWorkspaceStatus(`本地目录绑定标记暂未保存：${bindingError}`);
      })().catch(error=>setWorkspaceStatus(error.message)).finally(()=>finishWorkspaceProgress(progress));
    await Promise.all([
      projectPromise,
      conversationsPromise,
    ]).catch(async error=>{setWorkspaceStatus(error.message);await uiAlert(error.message);});
    if(String(workAgent?.id)===String(agent.id)&&conversationsLoaded&&!workConversations.length&&!activeWorkConversationId)await createWorkConversation();
  }

  async function requestWorkProjectPermission(handle) {
    let permission=await handle.queryPermission({mode:'readwrite'});
    if(permission!=='granted')permission=await handle.requestPermission({mode:'readwrite'});
    if(permission!=='granted')throw new Error('没有获得原绑定目录的读写权限，请恢复该目录授权；如需更换目录，请新建工作型智能体。');
  }

  async function getLocalFileHandle(directoryHandle,path,createDirectories=false) {
    const parts=String(path||'').split('/');
    let directory=directoryHandle;
    for(const part of parts.slice(0,-1)){
      try {directory=await directory.getDirectoryHandle(part,{create:createDirectories});}
      catch(error) {if((error.name==='NotFoundError'||error.name==='TypeMismatchError')&&!createDirectories)return null;throw error;}
    }
    try {return await directory.getFileHandle(parts[parts.length-1],{create:createDirectories});}
    catch(error) {if((error.name==='NotFoundError'||error.name==='TypeMismatchError')&&!createDirectories)return null;throw error;}
  }

  async function hydrateProjectHandleFromWorkspace(agentId,handle) {
    const state=await api(`${base}/agents/${agentId}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
    for(const item of [...(state.directories||[])].sort((a,b)=>a.path.split('/').length-b.path.split('/').length)){
      let directory=handle;
      for(const part of item.path.split('/'))directory=await directory.getDirectoryHandle(part,{create:true});
    }
    for(const item of state.files||[]){
      if(await getLocalFileHandle(handle,item.path))continue;
      const {file}=await api(`${base}/agents/${agentId}/workspace/files/read`,{method:'POST',body:JSON.stringify({path:item.path})});
      if(file.content_sha256!==item.content_sha256)throw new Error(`服务器文件已变化，请重新保存目录绑定：${item.path}`);
      const target=await getLocalFileHandle(handle,item.path,true),writable=await target.createWritable({expectedHash:''});
      try {await writable.write(workspaceFileBytes(file));await writable.close();}
      catch(error){await writable.abort?.();throw error;}
    }
  }

  async function resumeWorkSyncForBoundHandle(agent,handle) {
    if(!workServerOnly||!agent||String(workAgent?.id)!==String(agent.id)||!handle)return false;
    await hydrateProjectHandleFromWorkspace(agent.id,handle);
    if(String(workAgent?.id)!==String(agent.id))return false;
    workLocalCache.clear();workSyncBaseline.clear();workSyncConflicts.clear();workLastFullScan=0;workServerRevision='';
    workServerOnly=false;
    setText('agentStudioWorkModeHint',(agent.runtime_engine||defaultEngine)==='agent'
      ?'Agent引擎操作临时项目目录；每轮完成后自动同步到本地目录'
      :'Chat引擎生成变更并校验；每轮完成后自动同步到本地目录');
    try {
      startWorkSync();
      await syncWorkProject(true);
      return true;
    } catch(error) {
      workServerOnly=true;clearInterval(workSyncTimer);workSyncTimer=null;
      setText('agentStudioWorkModeHint','本地自动同步尚未恢复；请检查插件权限并恢复原绑定目录，服务器工作区会保留。如需更换目录，请新建智能体。');
      throw error;
    }
  }

  async function restoreWorkFingerprintCache(agent,handle) {
    const bridge=window.AgentStudioLocalFileBridge;
    if(!handle?.bridgeAgentId||!bridge?.getFingerprintCache)return false;
    try {
      const result=await bridge.getFingerprintCache(agent.id,localFileBridgeUserKey());
      if(!result.cached||!Array.isArray(result.files))return false;
      const cache=new Map();
      for(const item of result.files){
        const path=String(item.path||'');
        if(!path||path.split('/').some(part=>!part||part==='.'||part==='..')||ignoredProjectPath(path)||
           !/^[a-f0-9]{64}$/.test(String(item.hash||''))||!Number.isSafeInteger(item.size)||item.size<0||
           item.size>64*1024*1024||!Number.isFinite(item.modified)||item.modified<0)continue;
        cache.set(path,{hash:item.hash,size:item.size,modified:item.modified});
      }
      workLocalCache=cache;
      workLastFullScan=Number.isSafeInteger(result.checkedAt)&&result.checkedAt>0&&result.checkedAt<=Date.now()+60000?result.checkedAt:0;
      return true;
    }catch(_){return false;}
  }

  async function hashLocalFile(file) {
    const buffer=await file.arrayBuffer();
    return hashFileBytes(buffer,file);
  }

  async function hashFileBytes(buffer,file=null) {
    if(file?.__localBridgeHash)return file.__localBridgeHash;
    if(!crypto?.subtle)throw new Error('当前页面无法计算文件哈希，请确认本地文件扩展已连接。');
    const digest=await crypto.subtle.digest('SHA-256',buffer);
    return [...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join('');
  }

  async function keepWorkspaceFile(path,button) {
    if(!workAgent)return;
    const agent=workAgent;
    let fileKept=false;
    button.disabled=true;setWorkspaceStatus(`正在写回${path}…`);
    try {
      const handle=await loadProjectHandle(agent.id);
      if(!handle)throw new Error('尚未连接原绑定的本地项目文件夹；如需更换目录，请新建工作型智能体。');
      await requestWorkProjectPermission(handle);
      const result=await api(`${base}/agents/${agent.id}/workspace/files/read`,{method:'POST',body:JSON.stringify({path})});
      const file=result.file, localHandle=await getLocalFileHandle(handle,path,false);
      let localHash='';
      if(localHandle)localHash=await hashLocalFile(await localHandle.getFile());
      const alreadyWritten=localHash===file.content_sha256;
      const unchanged=localHash===file.base_sha256;
      if(!alreadyWritten&&!unchanged)throw new Error('本地文件已被修改，系统没有覆盖它。请检查本地文件后再决定如何处理。');
      if(!alreadyWritten){
        const target=localHandle||await getLocalFileHandle(handle,path,true);
        const writable=await target.createWritable({expectedHash:localHash});
        try {await writable.write(workspaceFileBytes(file));await writable.close();}
        catch(error) {await writable.abort?.();throw error;}
      }
      await api(`${base}/agents/${agent.id}/workspace/files/keep`,{method:'POST',body:JSON.stringify({path,content_sha256:file.content_sha256})});
      fileKept=true;
      rememberWorkspaceFileDownload(agent.id,path,file.content_sha256,button);
      if(String(workAgent?.id)===String(agent.id)){
        setWorkspaceStatus(`已写回${path}`);await refreshWorkspaceFiles();
        if(workServerOnly&&await resumeWorkSyncForBoundHandle(agent,handle))setWorkspaceStatus(`已写回${path} · 本地自动同步已恢复`);
      }
    } catch(error) {if(String(workAgent?.id)===String(agent.id)){const message=fileKept?`文件已写回本地，但后续刷新或自动同步恢复失败：${error.message}`:error.message;setWorkspaceStatus(message);await uiAlert(message);}}
    finally {if(button.isConnected)button.disabled=false;}
  }

  async function readWorkProgress(response,onProgress,onAnswer,onTrace) {
    if(!response.ok){
      const error=await response.json().catch(()=>({}));
      throw new Error(error.error||error.message||`HTTP ${response.status}`);
    }
    if(!response.body)throw new Error('浏览器不支持任务进度流');
    const reader=response.body.getReader(),decoder=new TextDecoder();
    let buffer='',result=null;
    const consume=chunk=>{
      const data=chunk.split('\n').filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n');
      if(!data)return;
      const event=JSON.parse(data);
      if(event.type==='error')throw new Error(event.message||'项目任务失败');
      if(event.type==='complete')result=event;
      else if(event.type==='progress')onProgress?.(event);
      else if(event.type==='trace')onTrace?.(event.trace||[]);
      else if(event.type==='delta'||event.type==='replace')onAnswer?.(event);
    };
    try {
      while(true){
        const {value,done}=await reader.read();
        buffer+=decoder.decode(value||new Uint8Array(),{stream:!done});
        buffer=buffer.replace(/\r\n/g,'\n');
        let boundary;
        while((boundary=buffer.indexOf('\n\n'))>=0){consume(buffer.slice(0,boundary));buffer=buffer.slice(boundary+2);}
        if(done){if(buffer.trim())consume(buffer);break;}
      }
      if(!result)throw new Error('任务连接已中断，本轮可能已执行，请确认后再试，避免重复执行');
      return result;
    } finally {await reader.cancel().catch(()=>{});reader.releaseLock();}
  }

  function workProgressText(event) {
    const duration=event.elapsed_ms==null?'':` · ${(event.elapsed_ms/1000).toFixed(1)}秒`;
    if(event.stage==='queue')return event.status==='completed'?`已获得项目工作区${duration}`:`正在等待项目工作区`;
    if(event.stage==='tool'){
      const action=toolNames[event.tool]||'处理项目文件';
      const status=event.status==='completed'?(event.provisional?'已准备变更':'已完成'):event.status==='failed'?'失败':'正在执行';
      const details=[];
      if(event.file_count!=null)details.push(`${event.file_count}个文件`);
      else if(event.affected_files!=null)details.push(`影响${event.affected_files}个文件`);
      if(event.start_line!=null&&event.status==='running')details.push(`从第${event.start_line}行读取`);
      if(event.expected_count!=null)details.push(`预期匹配${event.expected_count}处原文`);
      if(event.bytes!=null)details.push(`${event.bytes}字节`);
      else if(event.content_chars!=null)details.push(`${event.content_chars}字符`);
      if(event.result_count!=null)details.push(`返回${event.result_count}${event.total!=null?`/${event.total}`:''}项`);
      if(event.read_chars!=null)details.push(`读取${event.read_chars}字符${event.total_lines!=null?`，文件共${event.total_lines}行`:''}`);
      if(event.reason)details.push(event.reason);
      return `${status} · ${action}${event.path?` · ${event.path}`:''}${event.destination?` → ${event.destination}`:''}${details.length?` · ${details.join(' · ')}`:''}${duration}${event.paths?.length?`\n文件：${event.paths.join('、')}${event.file_count>event.paths.length?' 等':''}`:''}`;
    }
    if(event.stage==='context')return `上下文已准备 · ${event.engine==='chat'?'Chat':'Agent'}${event.model?` · ${event.model}`:''} · 项目${event.workspace_files||0}个文件、${event.workspace_directories||0}个文件夹 · 历史${event.history_messages||0}条${event.context_mode==='paths'?' · 本轮仅发送路径':event.selected_files!=null?` · 本轮提供${event.selected_files}个文件正文（${event.context_chars||0}字符）`:' · 文件按需读取'}${event.file_paths?.length?`\n上下文文件：${event.file_paths.join('、')}`:''}${event.elapsed_ms!=null?` · 准备${Number(event.elapsed_ms/1000).toFixed(1)}秒`:''}`;
    if(event.stage==='model'){
      const tokens=[['input_tokens','入'],['output_tokens','出'],['total_tokens','总计']].filter(([key])=>event[key]!=null).map(([key,label])=>`${label}${Number(event[key]).toLocaleString()}`);
      const tokenSummary=tokens.length?` · Token${tokens.join(' / ')}`:'';
      if(event.status==='completed')return `第${event.call||1}轮响应返回${duration}${event.response_chars!=null?` · 响应文本${event.response_chars}字符`:''}${event.tool_calls?` · ${event.tool_calls}项工具调用`:''}${tokenSummary}`;
      if(event.status==='failed')return `第${event.call||1}轮请求失败${duration}`;
      return `正在请求模型 · 第${event.call||1}轮${event.input_chars!=null?` · 请求消息${event.input_chars}字符`:''}`;
    }
    if(event.stage==='review'){
      if(event.status==='failed')return '任务语义验收失败，本轮不能确认完成';
      if(event.status==='completed')return `任务语义验收 · ${{answer_complete:'问答已完成，无需变更',needs_input:'需要用户补充信息',incomplete:'尚未完成实际交付',blocked:'任务未通过验收'}[event.verdict]||'验收结束'}${duration}`;
      return '正在通过 Chat 验收零变更答复是否满足任务';
    }
    if(event.stage==='plan')return `模型拟执行${event.operations_count}项操作，正在校验${event.file_paths?.filter(Boolean).length?`\n涉及路径：${event.file_paths.filter(Boolean).join('、')}${event.operations_count>event.file_paths.length?' 等':''}`:''}`;
    if(event.stage==='retry')return `正在重新生成 · 第${event.next_call}/${event.max_calls}轮 · 原因：${event.reason}${event.discarded_operations?` · 已放弃${event.discarded_operations}项临时操作`:''}（尚未保存）`;
    if(event.stage==='validating'){
      if(event.status==='completed')return `校验通过 · ${event.operations_count}项操作待保存${duration}`;
      if(event.status==='failed')return `校验未通过 · ${event.reason}${event.discarded_operations?` · 已放弃${event.discarded_operations}项临时操作`:''}${duration}`;
      return '正在校验模型输出与文件变更';
    }
    if(event.stage==='saving'){
      const changes=[['created_files','新增文件'],['modified_files','修改文件'],['deleted_files','删除文件'],['created_directories','新增文件夹'],['deleted_directories','删除文件夹']].filter(([key])=>event[key]>0).map(([key,label])=>`${label}${event[key]}个`);
      return `${event.status==='completed'?'项目副本与答复已保存':'正在保存项目副本与最终结果'}${changes.length?` · ${changes.join('、')}`:''}${duration}`;
    }
    if(event.stage==='sync')return workServerOnly
      ?`${event.status==='completed'?'服务器工作区已就绪':event.status==='failed'?'读取服务器工作区失败':'正在读取服务器工作区'}${duration}`
      :`${event.status==='completed'?'同步完成':event.status==='failed'?'同步未完成':'正在同步'} · ${event.direction==='input'?'读取本地最新项目':'将任务结果写回本地项目'}${duration}`;
    return {preparing:'正在读取工作区并准备项目上下文'}[event.stage]||'正在处理项目任务';
  }

  function createWorkProgressLine(event,elapsedMs) {
    const line=document.createElement('div');line.className='agent-studio-work-progress-line';line.setAttribute('data-status',event.status||'running');line.setAttribute('data-stage',event.stage);
    const timestamp=document.createElement('time');timestamp.textContent=`${(elapsedMs/1000).toFixed(1)}s`;
    const text=document.createElement('span');text.textContent=typeof event.text==='string'?event.text:workProgressText(event);line.append(timestamp,text);
    return line;
  }

  function workProgressStorageKey(agentId) {
    return `jxai.agent-studio.work-progress.v1:${String(agentId)}`;
  }

  function readStoredWorkProgressArchive(agentId,conversationId,messageId) {
    if(agentId==null||conversationId==null||messageId==null)return null;
    try {
      const stored=JSON.parse(window.sessionStorage.getItem(workProgressStorageKey(agentId))||'[]');
      if(!Array.isArray(stored))return null;
      return stored.find(item=>item&&typeof item==='object'&&String(item.conversation_id)===String(conversationId)&&String(item.message_id)===String(messageId))||null;
    } catch(_) {return null;}
  }

  function storeWorkProgressArchive(entries,agentId,conversationId,messageId) {
    if(agentId==null||conversationId==null||messageId==null||!entries.length)return;
    try {
      const storage=window.sessionStorage,key=workProgressStorageKey(agentId);
      const stored=JSON.parse(storage.getItem(key)||'[]');
      const archives=Array.isArray(stored)?stored.filter(item=>item&&typeof item==='object'&&!(String(item.conversation_id)===String(conversationId)&&String(item.message_id)===String(messageId))):[];
      archives.push({
        conversation_id:String(conversationId),message_id:String(messageId),
        entries:entries.slice(-80).map(entry=>({
          elapsed_ms:Math.max(0,Number(entry.elapsed_ms)||0),
          stage:String(entry.event?.stage||''),status:String(entry.event?.status||''),
          text:workProgressText(entry.event).slice(0,1000),
        })),
      });
      const value=JSON.stringify(archives.slice(-20));
      try {storage.setItem(key,value);}
      catch(_) {storage.setItem(key,JSON.stringify(archives.slice(-8)));}
    } catch(_) {}
  }

  function restoreWorkProgressArchive(agentId,conversationId,messageId,content) {
    const stored=readStoredWorkProgressArchive(agentId,conversationId,messageId);
    const archive=stored&&Array.isArray(stored.entries)&&createWorkProgressArchive(stored.entries);
    if(archive)content.append(archive);
  }

  function createWorkProgressArchive(entries) {
    if(!entries.length)return null;
    const details=document.createElement('details');details.className='agent-studio-work-progress-archive';details.open=false;
    const summary=document.createElement('summary');summary.textContent=`查看执行过程 · ${entries.length}条 · 任务全程${(entries[entries.length-1].elapsed_ms/1000).toFixed(1)}秒（含本地同步）`;
    const list=document.createElement('div');list.className='agent-studio-work-progress-list';list.setAttribute('role','log');
    for(const entry of entries)list.append(createWorkProgressLine(entry.event||entry,entry.elapsed_ms));
    details.append(summary,list);
    return details;
  }

  function attachWorkProgressArchive(entries,previousAssistantCount=0,agentId=workAgent?.id,conversationId=activeWorkConversationId) {
    const messages=el('agentStudioWorkMessages').querySelectorAll('.chat-message:not(.user)');
    if(messages.length<=previousAssistantCount)return;
    const assistant=messages[messages.length-1];
    const content=assistant?.querySelector('.chat-message-content');
    const archive=createWorkProgressArchive(entries);
    if(content&&archive){
      content.append(archive);
      storeWorkProgressArchive(entries,agentId,conversationId,assistant?.dataset?.workMessageId);
    }
  }

  async function sendWorkMessage(event) {
    event.preventDefault();
    if(workIsSending){
      if(!workCanStop)return;
      workStopRequested=true;workIsStopping=true;workCanStop=false;
      const button=el('agentStudioWorkSend');button.textContent='正在停止…';button.disabled=true;button.classList.add('stop');
      button.setAttribute('aria-label','正在停止');
      setWorkspaceStatus('停止请求已发送，等待当前模型或工具调用结束；本轮未完成的文件修改不会保存。');
      workRunController?.abort();
      return;
    }
    const content=el('agentStudioWorkInput').value.trim(),pendingFiles=workPendingFiles;
    if(!workAgent||!activeWorkConversationId||(!content&&!pendingFiles.length)||workClosing||workHistoryBusy||workManualUploadPromise||workDownloadAllPromise)return;
    workComposerCompletion.close();
    const conversationId=activeWorkConversationId;
    const agent=workAgent;
    workIsSending=true;workIsStopping=false;workCanStop=true;workStopRequested=false;workRunController=new AbortController();
    const runController=workRunController;
    const sendButton=el('agentStudioWorkSend');sendButton.textContent='停止';sendButton.disabled=false;sendButton.classList.add('stop');
    sendButton.setAttribute('aria-label','停止');
    workRunningConversationId=conversationId;el('agentStudioWorkInput').disabled=true;
    if(pendingFiles.length)renderWorkPendingFiles();
    el('agentStudioWorkAttach').disabled=true;
    renderWorkConversations();
    setWorkspaceStatus('智能体正在查看并修改项目副本…');
    const messageRoot=el('agentStudioWorkMessages');
    const optimistic=[...messageRoot.querySelectorAll('.chat-message')];
    const previousAssistantCount=messageRoot.querySelectorAll('.chat-message:not(.user)').length;
    el('agentStudioWorkInput').value='';
    renderWorkMessages([{role:'user',content:content||'请根据附件内容提供帮助。'}],true);
    const pending=document.createElement('article');pending.className='chat-message thinking';
    const bubble=document.createElement('div');bubble.className='chat-bubble agent-studio-work-progress';
    const heading=document.createElement('div');heading.className='agent-studio-work-progress-heading';heading.setAttribute('role','status');
    const list=document.createElement('div');list.className='agent-studio-work-progress-list';list.setAttribute('role','log');
    bubble.append(heading,list);pending.append(bubble);el('agentStudioWorkMessages').append(pending);
    const startedAt=Date.now();
    let lastProgressAt=startedAt;
    const progressEntries=[];
    const updateElapsed=()=>{const idle=Math.floor((Date.now()-lastProgressAt)/1000);heading.textContent=`正在执行项目任务 · ${Math.floor((Date.now()-startedAt)/1000)}秒${idle>=3?` · 距上次更新${idle}秒`:''}`;};
    updateElapsed();const progressTimer=setInterval(updateElapsed,1000);
    const appendProgress=event=>{
      const now=Date.now(),entry={event:{...event},elapsed_ms:now-startedAt};
      progressEntries.push(entry);if(progressEntries.length>80)progressEntries.shift();
      if(event.stage==='queue'&&event.status==='completed'){
        workCanStop=true;sendButton.textContent='停止';sendButton.disabled=false;sendButton.classList.add('stop');
        sendButton.setAttribute('aria-label','停止');
      }else if(event.stage==='saving'&&event.status==='running'){
        workCanStop=false;sendButton.textContent='保存中…';sendButton.disabled=true;sendButton.classList.remove('stop');
        sendButton.setAttribute('aria-label','正在保存');
      }
      if(!pending.isConnected)return;
      lastProgressAt=now;updateElapsed();
      const root=el('agentStudioWorkMessages'),follow=root.scrollHeight-root.scrollTop-root.clientHeight<80;
      list.append(createWorkProgressLine(event,entry.elapsed_ms));
      if(list.childElementCount>80)list.firstElementChild.remove();
      if(follow)root.scrollTop=root.scrollHeight;
    };
    el('agentStudioWorkMessages').scrollTop=el('agentStudioWorkMessages').scrollHeight;
    let requestStarted=false;
    let requestRevision='';
    let syncDirection='input';
    try {
      let syncStarted=Date.now();appendProgress({stage:'sync',direction:'input',status:'running'});
      if(workServerOnly){
        const state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
        workFiles=state.files||workFiles;if(Array.isArray(state.directories))workDirectoryState=state;workServerRevision=state.revision||workServerRevision;renderWorkspaceFiles();
      }else await syncWorkProject();
      appendProgress({stage:'sync',direction:'input',status:'completed',elapsed_ms:Date.now()-syncStarted});
      const payload={content,stream:true};
      if(pendingFiles.length&&!workStopRequested){
        setWorkspaceStatus('正在上传对话附件…');
        const refs=await uploadChatAttachmentFiles(pendingFiles,el('agentStudioWorkInput').parentElement,runController.signal);
        payload.attachments=refs.map(file=>({file_id:file.file_id}));
      }
      if(workStopRequested)throw Object.assign(new Error('已取消发送'),{name:'AbortError'});
      requestRevision=workServerRevision;
      requestStarted=true;
      workCanStop=false;sendButton.textContent='连接中…';sendButton.disabled=true;sendButton.classList.remove('stop');
      sendButton.setAttribute('aria-label','正在连接');
      const response=await fetch(`${base}/agents/${agent.id}/conversations/${conversationId}/messages`,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:runController.signal});
      const result=await readWorkProgress(response,appendProgress);
      if(pendingFiles.length)workPendingFiles=[];
      workCanStop=false;sendButton.textContent='同步中…';sendButton.disabled=true;sendButton.classList.remove('stop');
      sendButton.setAttribute('aria-label','正在同步');
      if(String(workAgent?.id)===String(agent.id)){
        workFiles=result.files||workFiles;renderWorkspaceFiles();
        syncDirection='output';syncStarted=Date.now();appendProgress({stage:'sync',direction:'output',status:'running'});
        if(workServerOnly){
          const state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
          workFiles=state.files||workFiles;if(Array.isArray(state.directories))workDirectoryState=state;workServerRevision=state.revision||workServerRevision;renderWorkspaceFiles();
          setWorkspaceStatus('服务器工作区已更新 · 请下载修改文件保存到本地');
        }else await syncWorkProject();
        appendProgress({stage:'sync',direction:'output',status:'completed',elapsed_ms:Date.now()-syncStarted});
        const stillActive=String(activeWorkConversationId)===String(conversationId);
        await loadWorkConversations(stillActive?conversationId:'');
        if(stillActive)attachWorkProgressArchive(progressEntries,previousAssistantCount,agent.id,conversationId);
      }
    } catch(error) {
      if(workStopRequested){
        if(requestStarted){
          let idleState=null;
          while(!idleState){
            try {
              const state=await api(`${base}/agents/${agent.id}/workspace/wait-idle`,{method:'POST',body:JSON.stringify({timeout:5})});
              if(state.idle)idleState=state;
            } catch(_error) {}
            if(!idleState){setWorkspaceStatus('正在等待服务端确认任务已停止…');await new Promise(resolve=>setTimeout(resolve,1000));}
          }
          const completedBeforeStop=Boolean(requestRevision&&idleState.revision&&idleState.revision!==requestRevision);
          if(completedBeforeStop&&String(workAgent?.id)===String(agent.id)){
            if(workServerOnly){
              const state=await api(`${base}/agents/${agent.id}/workspace/files/query`,{method:'POST',body:JSON.stringify({})});
              workFiles=state.files||workFiles;if(Array.isArray(state.directories))workDirectoryState=state;workServerRevision=state.revision||workServerRevision;renderWorkspaceFiles();
            }else await syncWorkProject();
          }
          if(String(workAgent?.id)===String(agent.id)){
            const stillActive=String(activeWorkConversationId)===String(conversationId);
            if(stillActive){await loadWorkConversation(conversationId).catch(()=>{});attachWorkProgressArchive(progressEntries,previousAssistantCount,agent.id,conversationId);}
            else await loadWorkConversations().catch(()=>{});
            setWorkspaceStatus(completedBeforeStop?'停止请求到达前任务已完成，结果已保存并同步。':'任务已停止，本轮未完成的文件修改未保存。');
          }
        }else{
          if(String(activeWorkConversationId)===String(conversationId))el('agentStudioWorkInput').value=content;
          setWorkspaceStatus('已取消发送，任务尚未提交到服务器。');
        }
      }else{
        if(!requestStarted||syncDirection==='output')appendProgress({stage:'sync',direction:syncDirection,status:'failed'});
        if((!requestStarted||workPendingFiles.length)&&String(activeWorkConversationId)===String(conversationId))el('agentStudioWorkInput').value=content;
        if(String(workAgent?.id)===String(agent.id)){
          const stillActive=String(activeWorkConversationId)===String(conversationId);
          if(stillActive){await loadWorkConversation(conversationId).catch(()=>{});attachWorkProgressArchive(progressEntries,previousAssistantCount,agent.id,conversationId);}
          else await loadWorkConversations().catch(()=>{});
          setWorkspaceStatus(error.message);await uiAlert(error.message);
        }
      }
    } finally {
      clearInterval(progressTimer);pending.remove();workIsSending=false;workIsStopping=false;workCanStop=false;workStopRequested=false;workRunController=null;workRunningConversationId='';
      sendButton.textContent='发送';sendButton.disabled=false;sendButton.classList.remove('stop');sendButton.setAttribute('aria-label','发送');
      el('agentStudioWorkAttach').disabled=false;
      if(pendingFiles.length)renderWorkPendingFiles();
      el('agentStudioWorkInput').disabled=false;renderWorkConversations();
      if(!el('agentStudioWorkMessages').querySelector('.chat-message')&&optimistic.length===0)renderWorkMessages([]);
    }
  }

  function renderCollectionSummary() {
    const selected=[...document.querySelectorAll('[name="agentStudioCollection"]:checked')].length;
    setText('agentStudioCollectionSummary',selected?`已授权${selected}个集合`:'选择集合');
  }

  function filterCollections() {
    const search=el('agentStudioCollectionSearch');
    if(!search)return;
    const query=search.value.trim().toLowerCase();
    document.querySelectorAll('.agent-studio-collection-option').forEach(option=>{
      option.hidden=!option.dataset.name.includes(query);
    });
  }

  function renderCollections(selected=[]) {
    const root=el('agentStudioCollectionOptions');
    const picker=el('agentStudioCollections');
    if(!root||!picker)return;
    root.replaceChildren();
    picker.hidePopover();
    if(!collections.length){
      const empty=document.createElement('p'); empty.className='agent-studio-empty';
      empty.textContent='当前没有可用集合。'; root.append(empty);
    }
    for(const name of collections){
      const label=document.createElement('label'); label.className='agent-studio-collection-option';
      label.dataset.name=name.toLowerCase();
      const checkbox=document.createElement('input'); checkbox.type='checkbox'; checkbox.name='agentStudioCollection'; checkbox.value=name; checkbox.checked=selected.includes(name);
      const title=document.createElement('span'); title.textContent=name;
      label.append(checkbox,title); root.append(label);
    }
    const search=el('agentStudioCollectionSearch');
    search.value='';
    search.disabled=false;
    filterCollections();
    renderCollectionSummary();
  }

  function renderTools(selected=[], selectedCollections=[], catalog=tools) {
    const root=el('agentStudioTools'); root.replaceChildren();
    const missing=selected.filter(id=>isCustomTool(id)&&!catalog.some(item=>item.id===id));
    catalog=[
      ...catalog.filter(item=>isCustomTool(item.id)),
      ...missing.map(id=>({id,name:'自定义工具不可用',description:'工具已删除或当前账号无权访问。'})),
      ...catalog.filter(item=>!isCustomTool(item.id)),
    ];
    if(!catalog.length){
      const empty=document.createElement('p'); empty.className='agent-studio-empty';
      empty.textContent='当前没有可用工具。'; root.append(empty); renderCollections(selectedCollections); return;
    }
    for(const [index,item] of catalog.entries()){
      const card=document.createElement('article'); card.className=`agent-studio-tool-card agent-studio-tool-card-tone-${index%6}`;card.dataset.toolId=String(item.id);
      const cardHeight=chatAgentOpen() && chatAgentToolRectsBeforeOpen.get(card.dataset.toolId)?.height;
      if(cardHeight>0)card.style.height=`${cardHeight}px`;
      const label=document.createElement('label'); label.className='agent-studio-tool-choice'; label.title=item.description||item.name;
      const checkbox=document.createElement('input'); checkbox.type='checkbox'; checkbox.name='agentStudioTool'; checkbox.value=item.id; checkbox.id=`agentStudioTool${index}`; checkbox.checked=selected.includes(item.id);
      const icon=document.createElement('span'); icon.className='agent-studio-tool-icon'; icon.setAttribute('aria-hidden','true');
      const artwork=document.createElement('img'); artwork.alt=''; artwork.loading='lazy';
      const artworkPath=({knowledge_search:'shared/icons/knowledge-search',read_only_sql:'shared/icons/sql-database',format_sql:'shared/icons/sql-format',inspect_json:'shared/icons/json-inspect',calculate:'shared/icons/calculator',current_datetime:'shared/icons/scheduler-executions',generate_document:'shared/icons/documents',generate_spreadsheet:'shared/icons/spreadsheet',transform_json:'shared/icons/json-transform',process_text:'shared/icons/templates',calculate_date:'shared/icons/scheduler-executions',search_my_files:'shared/icons/file-search',read_my_file:'shared/icons/documents',ocr_my_files:'shared/icons/ocr-scan',list_my_workflows:'shared/icons/workflow',inspect_my_workflow:'shared/icons/workflow',list_my_scheduled_tasks:'shared/icons/scheduler-executions',list_my_data_strategies:'shared/icons/data-strategy',search_my_templates:'shared/icons/templates'})[item.id]||'shared/icons/collections';
      artwork.src=`/myai/manager/assets/manager/${artworkPath}.png?v=20261029-icons-01`; icon.append(artwork);
      const copy=document.createElement('span'); copy.className='agent-studio-tool-copy';
      const title=document.createElement('strong'); title.textContent=item.name;
      title.dataset.managerTooltipText=item.name;
      title.dataset.managerTooltipFit='true';
      const description=document.createElement('small');
      const kind=item.kind==='python'?'Python · ':item.kind==='http'?'HTTP · ':'';
      description.textContent=kind+(item.description||'');
      copy.append(title,description); label.append(checkbox,icon,copy); card.append(label);
      if(item.id==='knowledge_search'){
        const button=document.createElement('button');
        button.type='button';
        button.className='agent-studio-collection-configure';
        button.dataset.studioCollectionConfigure='';
        button.dataset.managerIcon='none';
        button.setAttribute('aria-controls','agentStudioCollections');
        button.setAttribute('aria-haspopup','dialog');
        button.textContent='配置知识库';
        card.append(button);
      }
      if(item.kind&&isCustomTool(item.id)){
        const badge=document.createElement('button');
        badge.type='button'; badge.className='agent-studio-custom-tool-badge';
        badge.dataset.studioToolEdit=item.id;
        badge.dataset.managerIcon='none';
        badge.setAttribute('aria-haspopup','dialog');
        badge.setAttribute('aria-label',`编辑自定义工具：${item.name}`);
        badge.title='编辑自定义工具';
        badge.textContent='自定义';
        card.append(badge);
      }
      root.append(card);
    }
    renderCollections(selectedCollections);
  }

  function initCustomToolEditor() {
    const dialog=el('agentStudioCustomToolDialog');
    if(!dialog)return;
    const form=el('agentStudioCustomToolForm'), fields=el('agentStudioCustomToolFields');
    const save=el('agentStudioCustomToolSave'), remove=el('agentStudioCustomToolDelete');
    const close=el('agentStudioCustomToolClose'), create=el('agentStudioCustomTools');
    const status=el('agentStudioCustomToolStatus');
    const field=name=>form.elements.namedItem(name);
    const code=field('code'), parameters=field('parameters');
    const renderCode=bindCodeEditor(code,'python'), renderParameters=bindCodeEditor(parameters,'json');
    const endpoint=`${base}/custom-tools`;
    const initialPython='def run(input_data):\n    return input_data';
    let definitions=[], toolId='', busy=false, dirty=false, ready=false, loader=null, openerId='';

    function message(text,error=false) {
      status.textContent=text;
      status.classList.toggle('is-error',error);
    }
    function setBusy(value) {
      busy=value;
      fields.disabled=save.disabled=remove.disabled=value||!ready;
      close.disabled=value&&ready;
    }
    function bindCodeEditor(input,language) {
      const editor=input.parentElement, mirror=editor.querySelector('pre'), tokens=mirror.querySelector('code');
      function syncScroll() {
        mirror.scrollTop=input.scrollTop;
        mirror.scrollLeft=input.scrollLeft;
      }
      function render() {
        const highlight=window.managerSyntaxHighlight;
        editor.classList.toggle('is-highlighted',typeof highlight==='function');
        if(typeof highlight==='function')tokens.innerHTML=highlight(input.value+'\n',language);
        syncScroll();
      }
      input.addEventListener('input',render);
      input.addEventListener('scroll',syncScroll);
      return render;
    }
    function renderKind() {
      const http=field('kind').value==='http';
      el('agentStudioCustomToolHttp').hidden=el('agentStudioCustomToolHttp').disabled=!http;
      el('agentStudioCustomToolPython').hidden=code.disabled=http;
      if(!http)renderCode();
    }
    function renderEditor(id) {
      const item=definitions.find(definition=>definition.id===id);
      toolId=item?.id||'';
      const selector=field('tool');
      selector.replaceChildren(new Option('新建工具',''),...definitions.map(tool=>new Option(tool.name,tool.id)));
      selector.value=toolId;
      el('agentStudioCustomToolPicker').hidden=!definitions.length;
      for(const key of ['name','description','returns','url'])field(key).value=item?.[key]||'';
      code.value=item?.code||initialPython;
      field('kind').value=item?.kind||'python';
      field('method').value=item?.method||'GET';
      parameters.value=JSON.stringify(item?.parameters||{type:'object',properties:{},required:[]},null,2);
      renderParameters();
      remove.hidden=!toolId;
      dirty=false;
      fields.scrollTop=0;
      setText('agentStudioCustomToolTitle',toolId?'编辑自定义工具':'新建自定义工具');
      setText('agentStudioCustomToolHint',toolId?'保存后的配置在下一次调用时生效。':'保存后，可在对话型智能体中勾选此工具。');
      renderKind();
    }
    function refreshToolCatalog() {
      const current=formData();
      tools=[...tools.filter(item=>!isCustomTool(item.id)),...definitions.map(({id,name,description,kind})=>({id,name,description,kind}))];
      chatAgentTools=chatAgentTools.filter(id=>!isCustomTool(id)||definitions.some(item=>item.id===id));
      if(chatAgentOpen()){
        if(chatAgentTargetId==='system:chat-agent')renderTools(chatAgentTools,chatAgentCollections,chatAgentToolCatalog());
        else {
          renderTools(chatAgentTarget.tools||[],chatAgentTarget.collections||[]);
          el('agentStudioToolSection').querySelectorAll('input,select,button:not(#agentStudioCustomTools,[data-studio-tool-edit])').forEach(control=>{control.disabled=true;});
        }
      }else{
        renderTools(current.tools,current.collections);
        updateAgentEngineUi();
      }
    }
    async function openEditor(id='') {
      if(dialog.open)return;
      openerId=id;
      ready=false; definitions=[]; renderEditor('');
      if(id)setText('agentStudioCustomToolTitle','编辑自定义工具');
      dialog.showModal();
      setBusy(true); message('正在读取工具…');
      const request=new AbortController();
      loader=request;
      try {
        const result=await api(`${endpoint}/query`,{method:'POST',body:'{}',signal:request.signal});
        if(request.signal.aborted||!dialog.open)return;
        definitions=result.tools||[]; ready=true;
        refreshToolCatalog();
        renderEditor(id);
        message(id&&!toolId?'该工具已不可用，可新建工具。':'',Boolean(id&&!toolId));
      }catch(error){if(!request.signal.aborted&&dialog.open)message(error.message,true);}
      finally{
        if(loader===request){loader=null;setBusy(false);}
      }
    }
    create.addEventListener('click',()=>void openEditor());
    el('agentStudioTools').addEventListener('click',event=>{
      const badge=event.target.closest('[data-studio-tool-edit]');
      if(badge)void openEditor(badge.dataset.studioToolEdit);
    });
    function discardChanges() {
      return !dirty||studioDialog(dialog,uiConfirm,'放弃尚未保存的工具修改？',{okLabel:'放弃修改'});
    }
    async function requestClose() {
      if(!(busy&&ready)&&await discardChanges())dialog.close();
    }
    close.addEventListener('click',requestClose);
    dialog.addEventListener('cancel',event=>{event.preventDefault();void requestClose();});
    dialog.addEventListener('close',()=>{
      loader?.abort(); loader=null;
      const badge=openerId?el('agentStudioTools').querySelector(`[data-studio-tool-edit="${CSS.escape(openerId)}"]`):null;
      (badge||create).focus();
    });
    field('tool').addEventListener('change',async event=>{
      const selector=event.target,nextId=selector.value;
      selector.value=toolId;
      if(!await discardChanges())return;
      renderEditor(nextId);message('');
    });
    field('kind').addEventListener('change',renderKind);
    code.addEventListener('keydown',event=>{
      if(event.key!=='Enter'||event.isComposing||event.metaKey||event.ctrlKey||event.altKey)return;
      const before=code.value.slice(0,code.selectionStart).split('\n').at(-1);
      const indent=before.match(/^[\t ]*/)[0]+(before.trimEnd().endsWith(':')?'    ':'');
      if(!indent||code.value.length-code.selectionEnd+code.selectionStart+indent.length+1>code.maxLength)return;
      event.preventDefault();
      code.setRangeText('\n'+indent,code.selectionStart,code.selectionEnd,'end');
      dirty=true;
      renderCode();
    });
    form.addEventListener('input',event=>{if(event.target!==field('tool'))dirty=true;});
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      if(busy||!ready)return;
      let schema;
      try{schema=JSON.parse(parameters.value);}
      catch(_){message('输入参数必须是有效的JSON。',true);parameters.focus();return;}
      const data=Object.fromEntries(['name','description','returns','kind'].map(key=>[key,field(key).value]));
      data.parameters=schema;
      for(const key of data.kind==='http'?['method','url']:['code'])data[key]=field(key).value;
      setBusy(true); message('正在保存…');
      try{
        const {tool}=await api(toolId?`${endpoint}/${toolId}`:endpoint,{method:toolId?'PUT':'POST',body:JSON.stringify(data)});
        definitions=[...definitions.filter(item=>item.id!==tool.id),tool];
        renderEditor(tool.id);refreshToolCatalog();message('工具已保存');
      }catch(error){message(error.message,true);}
      finally{setBusy(false);}
    });
    remove.addEventListener('click',async()=>{
      if(busy||!toolId||!await studioDialog(dialog,uiConfirm,'删除此工具？已绑定的智能体需移除该工具后才能继续运行。'))return;
      setBusy(true); message('正在删除…');
      try{
        await api(`${endpoint}/${toolId}`,{method:'DELETE'});
        definitions=definitions.filter(item=>item.id!==toolId);
        renderEditor('');refreshToolCatalog();message('工具已删除');
      }catch(error){message(error.message,true);}
      finally{setBusy(false);}
    });
  }

  function renderAgents() {
    const root=el('agentStudioList');
    const previous=root.querySelector('.agent-studio-agent-card.active');
    const sameTab=previous && previous.classList.contains('agent-studio-agent-card-system')===(activeAgentTab==='system');
    const moving=sameTab && root.querySelector('.agent-studio-selection-motion');
    const previousId=previous?.querySelector('[data-agent-select]').dataset.agentSelect;
    const from=sameTab && (moving||previous).getBoundingClientRect();
    root.replaceChildren();
    updateAgentTabs();
    const visibleAgents=activeAgentTab==='system'?systemAgents:sortAgentsByPin(agents);
    if(!visibleAgents.length){
      const empty=document.createElement('div'); empty.className='agent-studio-list-empty';
      empty.innerHTML='<span aria-hidden="true">＋</span><strong>还没有我的Agent</strong><small>创建一个专用智能体，配置指令和工具后即可试运行。</small>';
      root.append(empty); return;
    }
    const openWorkbenchAgent=el('agentStudioWorkbench')?.open ? workAgent : null;
    const currentAgentId=openWorkbenchAgent
      ? (openWorkbenchAgent.is_demo ? 'system:work-agent' : String(openWorkbenchAgent.id))
      : (chatAgentOpen() ? chatAgentTargetId : String(activeAgentId));
    let workIconIndex=0,dialogueIconIndex=0;
    for(const [index,agent] of visibleAgents.entries()){
      const isSystem=Boolean(agent.is_system);
      const canManage=!isSystem&&Boolean(managerCurrentUser?.is_admin||agent.created_by===managerCurrentUser?.username);
      const isWork=!isSystem&&agent.agent_type==='work';
      const card=document.createElement('article'); card.className=`agent-studio-agent-card${isSystem?` agent-studio-agent-card-system agent-studio-agent-card-system-${index}`:''}${isWork?` agent-studio-agent-card-work`:''}`;
      card.classList.toggle('is-pinned', !isSystem && Boolean(agent.is_pinned));
      const isCurrent=String(agent.id)===currentAgentId;
      card.classList.toggle('active',isCurrent);
      const button=document.createElement('button'); button.type='button'; button.className='agent-studio-list-item';
      button.dataset.agentSelect=String(agent.id);
      button.setAttribute('aria-current',String(isCurrent));
      const icon=document.createElement(isWork?'button':'span'); icon.className='agent-studio-list-icon';
      if(isWork){icon.type='button';icon.dataset.agentSelect=String(agent.id);icon.setAttribute('aria-label',`选择智能体：${agent.name}`);}
      else icon.setAttribute('aria-hidden','true');
      if(isSystem){
        const artwork=document.createElement('img'); artwork.alt=''; artwork.src=`/myai/manager/assets/manager/${systemAgentIconPaths[agent.id]||'shared/icons/documents'}.png?v=20261029-icons-01`; icon.append(artwork);
      }else{
        const seed=Array.from(String(agent.id||agent.name)).reduce((value,char)=>(value*31+char.codePointAt(0))>>>0,0);
        const variant=agent.agent_type==='work'?3+(workIconIndex++%3):agent.agent_type==='dialogue'?dialogueIconIndex++%3:seed%3;
        card.classList.add(`agent-studio-agent-card-personal-${variant}`);
        icon.classList.add('agent-studio-personal-icon');
        icon.style.backgroundPosition=`${(variant%3)*50}% ${Math.floor(variant/3)*100}%`;
      }
      const content=document.createElement('span'); content.className='agent-studio-list-copy';
      const title=document.createElement('strong'); title.textContent=agent.name;
      const type=document.createElement('span'); type.className='agent-studio-agent-type'; type.textContent=agent.agent_type==='scenario'?'场景型':agent.agent_type==='work'?'工作型':'对话型';
      const engine=document.createElement('span'); engine.className='agent-studio-agent-engine'; engine.textContent=agent.agent_type==='scenario'?'预测':isSystem?(agent.id==='system:chat-agent'?'纯Chat / 工具':'系统内置'):(agent.runtime_engine||defaultEngine)==='chat'?'纯Chat':'Agent';
      const meta=document.createElement('span'); meta.className='agent-studio-list-meta'; meta.append(type,engine);
      const description=document.createElement('small'); description.textContent=agent.description||'未填写简介';
      content.append(title,meta,description);
      if(!isSystem){const owner=document.createElement('small'); owner.className='agent-studio-owner'; owner.textContent=`创建：${managerUserDisplayName(agent.created_by||'__system__')}`;content.append(owner);}
      if(isSystem)button.append(icon,content);else {button.append(content);button.setAttribute('aria-haspopup','menu');}
      if(isSystem){const badge=document.createElement('span');badge.className='agent-studio-system-badge';badge.textContent='内置';card.append(button,badge);root.append(card);continue;}
      const actions=document.createElement('details'); actions.className='agent-studio-agent-menu';
      const summary=document.createElement('summary'); summary.hidden=true;
      const menu=document.createElement('div'); menu.className='agent-studio-agent-menu-items'; menu.setAttribute('role','menu');
      const published=Boolean(Number(agent.api_enabled));
      const actionsToRender=[['pin',agent.is_pinned?'取消置顶':'置顶'],['config','配置'],...(agent.agent_type==='work'?[['workbench','打开工作模式']]:[]),['rename','重命名'],...(agent.agent_type==='work'?[]:[['publish',published?'撤销API发布':'发布为API']]),['delete','删除']];
      for(const [action,label] of actionsToRender){
        const item=document.createElement('button'); item.type='button'; item.setAttribute('role','menuitem');
        setManagerPermission(item,canManage,'无权操作该智能体，仅创建者或管理员可操作');
        item.dataset.agentAction=action; item.dataset.agentId=String(agent.id); item.textContent=label;
        if(action==='delete')item.className='is-danger';
        menu.append(item);
      }
      actions.append(summary,menu); card.append(button);
      if(isWork||agent.agent_type==='dialogue'||agent.agent_type==='scenario'){
        const open=document.createElement('button'); open.type='button'; open.className='agent-studio-workbench-open';
        open.dataset.agentAction=isWork?'workbench':'dialogue-chat';
        if(agent.agent_type==='scenario')open.dataset.agentAction='scenario'; open.dataset.agentId=String(agent.id);
        open.textContent=isWork?'工作模式':'对话模式';
        if(agent.agent_type==='scenario')open.textContent='场景模式';
        open.setAttribute('aria-label',`${open.textContent}：${agent.name}`);
        setManagerPermission(open,canManage,'无权操作该智能体，仅创建者或管理员可操作');
        card.append(open);
      }
      card.append(icon,actions);
      if(agent.is_pinned){
        const pin=document.createElement('span');
        pin.className='agent-studio-pin'; pin.title='已置顶'; pin.setAttribute('role','img'); pin.setAttribute('aria-label','已置顶');
        pin.textContent='📌';
        card.append(pin);
      }
      root.append(card);
    }
    if(!from?.height||(previousId===currentAgentId&&!moving)||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
    const selected=root.querySelector('.agent-studio-agent-card.active');
    if(!selected?.animate)return;
    const to=selected.getBoundingClientRect();
    if(!to.width||!to.height)return;
    const origin=root.getBoundingClientRect();
    const style=getComputedStyle(selected);
    const indicator=document.createElement('span');
    indicator.className='agent-studio-selection-motion';
    indicator.setAttribute('aria-hidden','true');
    Object.assign(indicator.style,{
      left:`${to.left-origin.left-root.clientLeft+root.scrollLeft}px`,
      top:`${to.top-origin.top-root.clientTop+root.scrollTop}px`,
      width:`${to.width}px`,height:`${to.height}px`,
      background:style.background,border:style.border,borderRadius:style.borderRadius,
      boxShadow:style.boxShadow,
    });
    root.append(indicator);
    selected.classList.add('agent-studio-selection-moving');
    const x=from.left-to.left+(from.width-to.width)/2;
    const y=from.top-to.top+(from.height-to.height)/2;
    const animation=indicator.animate([
      {transform:`translate(${x}px, ${y}px) scale(${from.width/to.width}, ${from.height/to.height})`,easing:'cubic-bezier(.2,.7,.3,1)'},
      {offset:.76,transform:`translateY(${-Math.sign(y)*Math.min(4,Math.abs(y)*.08)}px)`,easing:'ease-out'},
      {transform:'none'},
    ],{duration:450});
    animation.onfinish=()=>{
      indicator.remove();
      selected.classList.remove('agent-studio-selection-moving');
    };
  }

  function renderPublishedAgentApis() {
    const root=el('agentStudioApiList');
    if(!root)return;
    const published=agents.filter(agent=>Boolean(Number(agent.api_enabled)));
    root.replaceChildren();
    if(!published.length){
      const empty=document.createElement('div'); empty.className='agent-studio-api-empty';
      empty.textContent='暂无已发布API。发布智能体后会显示在这里。'; root.append(empty); return;
    }
    const query=String(el('agentStudioApiSearch')?.value||'').trim().toLocaleLowerCase();
    const matches=published.filter(agent=>{
      const url=`${window.location.origin}/myai/apijson/agents/${agent.id}/run`;
      return `${agent.name||''} ${url}`.toLocaleLowerCase().includes(query);
    });
    if(!matches.length){
      const empty=document.createElement('div'); empty.className='agent-studio-api-empty';
      empty.textContent='没有匹配的已发布API。'; root.append(empty); return;
    }
    for(const agent of matches){
      const scenario=agent.agent_type==='scenario';
      const card=document.createElement('article'); card.className='agent-studio-api-card';
      const head=document.createElement('div'); head.className='agent-studio-api-card-head';
      const copy=document.createElement('div');
      const name=document.createElement('h3'); name.textContent=agent.name||'未命名智能体';
      const description=document.createElement('p'); description.textContent=agent.description||'暂无描述';
      copy.append(name,description);
      const actions=document.createElement('div'); actions.className='agent-studio-api-actions';
      const unpublish=document.createElement('button'); unpublish.type='button'; unpublish.className='agent-studio-api-unpublish';
      setManagerPermission(unpublish,canManageAgent(agent),'无权撤销该智能体API，仅创建者或管理员可操作');
      unpublish.dataset.agentUnpublish=String(agent.id); unpublish.textContent='撤销发布';
      actions.append(unpublish); head.append(copy,actions);

      const urlRow=document.createElement('div'); urlRow.className='agent-studio-api-url';
      const method=document.createElement('b'); method.textContent='POST';
      const url=document.createElement('code'); url.textContent=`${window.location.origin}/myai/apijson/agents/${agent.id}/run`;
      const copyButton=document.createElement('button'); copyButton.type='button'; copyButton.className='agent-studio-api-copy';
      copyButton.textContent='复制';
      urlRow.append(method,url,copyButton);
      const auth=document.createElement('p'); auth.className='agent-studio-api-auth';
      auth.textContent='鉴权：MyAIAgent 管理台会话';
      const paramsTitle=document.createElement('h4'); paramsTitle.textContent='请求参数（JSON body）';
      const param=document.createElement('div'); param.className='agent-studio-api-param';
      const paramName=document.createElement('strong'); paramName.textContent=scenario?'features':'question';
      const paramType=document.createElement('span'); paramType.textContent=scenario?'object · 必填':'string · 必填';
      const paramDescription=document.createElement('small');
      paramDescription.textContent=scenario?'按场景模式的预测表单提交全部指标名称和数值。可选 target_time、expected_model_id、request_id。':'发送给智能体的问题内容';
      param.append(paramName,paramType,paramDescription);
      const example=document.createElement('pre'); example.className='agent-studio-api-example';
      example.textContent=JSON.stringify(scenario?{features:{最高温度:30}}:{question:'你的问题'},null,2);
      card.append(head,urlRow,auth,paramsTitle,param,example); root.append(card);
    }
  }

  function openPublishedAgentApis() {
    el('agentStudioApiPanel').classList.remove('hidden');
    el('view-agent-studio').setAttribute('data-api-panel','open');
    if(agentsLoaded)renderPublishedAgentApis();
    else {
      const loading=document.createElement('div'); loading.className='agent-studio-api-empty';
      loading.textContent='正在读取已发布API…'; el('agentStudioApiList').replaceChildren(loading);
    }
  }

  function togglePublishedAgentApis() {
    if (el('view-agent-studio').dataset.apiPanel === 'open') closePublishedAgentApis();
    else openPublishedAgentApis();
  }

  function closePublishedAgentApis() {
    el('agentStudioApiPanel').classList.add('hidden');
    el('view-agent-studio').removeAttribute('data-api-panel');
    el('agentStudioMore').focus();
  }

  function closeAgentMenu(details) {
    const menu=details?.querySelector('.agent-studio-agent-menu-items');
    if(!details?.open||!menu||menu.classList.contains('manager-dropdown-closing'))return;
    const finish=()=>{details.open=false;menu.removeAttribute('aria-hidden');};
    if(window.closeManagerDropdown)window.closeManagerDropdown(menu,finish);
    else details.open=false;
  }

  function openAgentMenu(event,details,focus=true) {
    const root=el('agentStudioList'),menu=details?.querySelector('.agent-studio-agent-menu-items');
    if(!root||!details||!menu)return;
    root.querySelectorAll('.agent-studio-agent-menu[open]').forEach(item=>{if(item!==details)closeAgentMenu(item);});
    if(window.cancelManagerDropdownClose)window.cancelManagerDropdownClose(menu);
    details.open=true;
    menu.style.position='fixed';
    menu.style.left=`${event.clientX}px`;
    menu.style.top=`${event.clientY}px`;
    requestAnimationFrame(()=>{
      if(!details.open)return;
      const bounds=menu.getBoundingClientRect();
      menu.style.left=`${Math.max(8,Math.min(event.clientX,window.innerWidth-bounds.width-8))}px`;
      menu.style.top=`${Math.max(8,Math.min(event.clientY,window.innerHeight-bounds.height-8))}px`;
      if(focus)menu.querySelector('[role="menuitem"]:not(:disabled)')?.focus();
    });
  }

  async function renameAgent(agent) {
    if(String(agent.id)===String(activeAgentId)&&activeAgentDirty){setText('agentStudioRunStatus','请先保存修改，再重命名。');return;}
    const value=await uiPrompt('请输入新的智能体名称',agent.name||'');
    if(value===false||value===null)return;
    const name=String(value).trim();
    if(!name){await uiAlert('智能体名称不能为空。');return;}
    if(name.length>120){await uiAlert('智能体名称不能超过120个字符。');return;}
    if(name===agent.name)return;
    try {
      const result=await api(`${base}/agents/${agent.id}`,{method:'PUT',body:JSON.stringify({...agent,name})});
      agents=agents.map(item=>String(item.id)===String(agent.id)?result.agent:item);
      if(String(activeAgentId)===String(agent.id))selectAgent(agent.id);
      else renderAgents();
      setText('agentStudioRunStatus','智能体已重命名');
    } catch(error) {setText('agentStudioRunStatus',error.message);await uiAlert(error.message);}
  }

  async function toggleAgentPublish(agent) {
    const published=Boolean(Number(agent.api_enabled));
    if(!published&&String(activeAgentId)===String(agent.id)&&activeAgentDirty){await uiAlert('请先保存修改，再发布API。');return;}
    try {
      const result=await api(`${base}/agents/${agent.id}/publish`,{method:published?'DELETE':'POST'});
      agents=agents.map(item=>String(item.id)===String(agent.id)?result.agent:item);
      renderAgents();
      if(!published&&agent.agent_type==='scenario')openPublishedAgentApis();
      else if(el('view-agent-studio').dataset.apiPanel==='open')renderPublishedAgentApis();
      setText('agentStudioRunStatus',published?'已撤销API发布':'API已发布');
    } catch(error) {setText('agentStudioRunStatus',error.message);await uiAlert(error.message);}
  }

  async function toggleAgentPin(agent) {
    const pinned=!Boolean(agent.is_pinned);
    try {
      const result=await api(`${base}/agents/${agent.id}/pin`,{method:'POST',body:JSON.stringify({is_pinned:pinned})});
      const updated=result.agent||{...agent,is_pinned:pinned};
      agents=agents.map(item=>String(item.id)===String(agent.id)?{...item,...updated}:item);
      renderAgents();
      setText('agentStudioRunStatus',pinned?'已置顶':'已取消置顶');
    } catch(error) {setText('agentStudioRunStatus',error.message);await uiAlert(error.message);}
  }

  function animateAgentCardReflow(previousTops) {
    if (!previousTops?.size || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return;
    const root = el('agentStudioList');
    for (const card of root.querySelectorAll('.agent-studio-agent-card')) {
      const button = card.querySelector('[data-agent-select]');
      const before = button ? previousTops.get(String(button.dataset.agentSelect)) : null;
      if (before == null) continue;
      const delta = before - card.getBoundingClientRect().top;
      if (Math.abs(delta) < 1) continue;
      card.animate([
        {transform: `translateY(${delta}px)`},
        {transform: 'translateY(0)'},
      ], {duration: 280, easing: 'cubic-bezier(.22,1,.36,1)'});
    }
  }

  async function deleteAgent(agent) {
    if(!await uiConfirm(`确定删除“${agent.name}”及其运行记录、工作对话和服务器项目副本？此操作不可撤销。`))return;
    let card=null;
    try {
      if(String(workAgent?.id)===String(agent.id)){await closeWorkAgent();if(workAgent)return;}
      const list=el('agentStudioList');
      card=[...list.querySelectorAll('[data-agent-select]')].find(item=>item.dataset.agentSelect===String(agent.id))?.closest('.agent-studio-agent-card')||null;
      const previousTops=new Map();
      for(const item of list.querySelectorAll('.agent-studio-agent-card')){
        if(item===card)continue;
        const select=item.querySelector('[data-agent-select]');
        if(select)previousTops.set(String(select.dataset.agentSelect),item.getBoundingClientRect().top);
      }
      /* Start the particle dissolve as soon as the confirmation closes; the delete request runs alongside it. */
      const motion=card?animateManagerCardDelete(card,{collapse:false}):Promise.resolve();
      const request=api(`${base}/agents/${agent.id}`,{method:'DELETE'});
      await motion;
      if(card)card.style.visibility='hidden';
      await request;
      await removeProjectHandle(agent.id);
      agents=agents.filter(item=>String(item.id)!==String(agent.id));
      if(String(workAgent?.id)===String(agent.id)){el('agentStudioWorkbench').close();workAgent=null;}
      if(String(activeAgentId)===String(agent.id))resetEditor();
      else renderAgents();
      animateAgentCardReflow(previousTops);
    } catch(error) {
      if(card)card.style.visibility='';
      renderAgents();
      setText('agentStudioRunStatus',error.message);await uiAlert(error.message);
    } finally {
      if(card)card.style.visibility='';
    }
  }

  function resetEditor() {
    trialRunSequence++;
    closeChatAgent();
    activeAgentId=''; el('agentStudioForm').reset();
    el('agentStudioType').value='dialogue';
    el('agentStudioEngine').value='chat';
    discardSelectedProjectBinding();
    selectedProjectHandle=null; selectedProjectFiles=null; selectedProjectName='';
    activeAgentDirty=false;
    el('agentStudioId').value=''; el('agentStudioName').value='';
    renderAgentScenarioIntroduction(null);
    setText('agentStudioFormTitle','新建智能体');
    el('agentStudioForm').querySelector('.agent-studio-panel-head p').textContent='设置目标、模型和系统指令，再选择右侧工具。';
    el('agentStudioDescription').value=''; el('agentStudioModel').value='';
    el('agentStudioInstructions').value='先理解用户目标；需要工具时仅使用已授权工具，并依据证据回答。不确定时说明，不要编造。';
    updateAgentTypeUi();
    resizeAgentInstructions();
    renderTools();
    setAgentEditorAccess(null);
    updateAgentEngineUi();
    el('agentStudioRun').disabled=true;
    el('agentStudioQuestion').value=''; setText('agentStudioRunStatus','尚未保存'); setText('agentStudioRunMeta','');
    renderAgentAnswer('保存一个智能体后即可试运行。');
    setText('agentStudioTraceCount','0次工具调用');
    el('agentStudioTrace').innerHTML='<p class="agent-studio-empty">调用过的工具及其执行结果会显示在这里。</p>';
    el('agentStudioTraceSection').hidden=true;
    renderAgents();
  }

  function chatAgentBubbleMarkup(message) {
    if (message.role === 'assistant' && !message.error && typeof window.renderManagerMarkdown === 'function') {
      return window.renderManagerMarkdown(String(message.content || ''));
    }
    return escapeHtml(message.content || '');
  }

  function renderPendingAttachmentFiles(root,files,busy) {
    if(!root)return;
    root.hidden=!files.length;
    root.replaceChildren();
    files.forEach((file,index)=>{
      const chip=document.createElement('span');chip.className='agent-studio-chat-agent-file';
      const name=document.createElement('span');name.textContent=`📎 ${file.name}`;name.title=file.name;
      const remove=document.createElement('button');remove.type='button';remove.dataset.chatAgentFileIndex=String(index);remove.setAttribute('aria-label',`移除附件${file.name}`);remove.title='移除附件';remove.textContent='×';remove.disabled=busy;
      chip.append(name,remove);root.append(chip);
    });
  }

  function renderChatAgentPendingFiles() {
    renderPendingAttachmentFiles(el('agentStudioChatAgentFiles'),chatAgentPendingFilesByTarget.get(chatAgentTargetId)||[],chatAgentSending);
  }

  function renderWorkPendingFiles() {
    renderPendingAttachmentFiles(el('agentStudioWorkAttachments'),workPendingFiles,workIsSending);
  }

  function renderChatAgentMessageFiles(row,attachments=[]) {
    if(!Array.isArray(attachments)||!attachments.length)return;
    const list=document.createElement('div');list.className='agent-studio-chat-agent-message-files';
    for(const file of attachments){
      const name=file.filename||file.original_name||'附件';
      const chip=document.createElement(file.file_id?'a':'span');
      if(file.file_id){chip.href=`/myai/manager/files/${encodeURIComponent(file.file_id)}/preview`;chip.dataset.filename=name;}
      chip.title=`预览${name}`;
      chip.textContent=`📎 ${file.filename||file.original_name||'附件'}`;list.append(chip);
    }
    row.append(list);
  }

  async function uploadChatAgentFiles(files) {
    for(const item of files){
      if(item.reference)continue;
      if(!item.file)throw new Error(`附件${item.name}已失效，请重新选择`);
      const form=new FormData();form.append('file',item.file);form.append('source','chat_upload');
      const result=await api('/myai/apijson/manager/files',{method:'POST',body:form,
        uploadProgress:{anchor:el('agentStudioChatAgentInput')?.parentElement,label:item.name}});
      if(!result.file?.file_id)throw new Error(`附件${item.name}上传失败`);
      item.reference=result.file;
      window.notifyManagerFilesChanged?.('chat_upload');
    }
    return files.map(item=>item.reference);
  }

  function renderChatAgentMessages() {
    const root = el('agentStudioChatAgentMessages');
    if (!root) return;
    if (!chatAgentMessages.length) {
      const isSystem=chatAgentTargetId==='system:chat-agent';
      root.innerHTML = `<div class="agent-studio-chat-empty"><span class="agent-studio-chat-empty-mark" aria-hidden="true">✦</span><strong>开始和 ${escapeHtml(chatAgentTarget?.name||'ChatAgent')} 对话</strong><p>${isSystem?'默认使用纯 Chat；需要查询数据、检索知识库或使用工具时，切换到 Agent+工具。':'对话使用该智能体已保存的模型、系统指令和授权工具。'}</p></div>`;
      return;
    }
    root.replaceChildren();
    for (const message of chatAgentMessages) {
      if (message.pending && !message.content && !message.status) continue;
      const isUser = message.role === 'user';
      const row = document.createElement('article');
      row.className = `agent-studio-chat-message${isUser ? ' is-user' : ''}${message.error ? ' is-error' : ''}`;
      row.innerHTML = isUser
        ? managerChatUserAvatarMarkup()
        : '<span class="chat-avatar"><img src="/myai/manager/assets/manager/chat/avatar-assistant.png?v=20261008-images-01" alt="AI助手" loading="lazy"></span>';
      const content = document.createElement('div');
      content.className = 'agent-studio-chat-message-content';
      if (message.status) {
        const progress = document.createElement('span');
        progress.className = 'agent-studio-chat-progress';
        progress.textContent = message.status;
        content.append(progress);
      }
      if (message.content || !message.pending) {
        const bubble = document.createElement('div');
        bubble.className = `agent-studio-chat-bubble${message.role === 'assistant' && !message.error ? ' chat-markdown' : ''}`;
        if (message.role === 'assistant') bubble.innerHTML = chatAgentBubbleMarkup(message);
        else bubble.textContent = message.content || '';
        content.append(bubble);
      }
      if(isUser)renderChatAgentMessageFiles(content,message.attachments);
      if (message.meta) {
        const meta = document.createElement('small'); meta.className = 'agent-studio-chat-meta'; meta.textContent = message.meta;
        content.append(meta);
      }
      row.append(content);
      root.append(row);
    }
    root.scrollTop = root.scrollHeight;
  }

  function updateChatAgentMode() {
    void updateChatAgentSources();
    el('agentStudioChatAgentMode')?.querySelectorAll('[data-chat-agent-engine]').forEach(button => {
      const active = button.dataset.chatAgentEngine === chatAgentEngine;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }

  function setChatAgentBusy(busy) {
    chatAgentSending = busy;
    el('agentStudioChatAgentSend').disabled = busy;
    el('agentStudioChatAgentUpload').disabled = busy;
    el('agentStudioChatAgentUploadInput').disabled = busy;
    el('agentStudioChatAgentClear').disabled = busy;
    el('agentStudioChatAgentMode')?.querySelectorAll('button').forEach(button => { button.disabled = busy; });
    const status = el('agentStudioChatAgentStatus');
    status.classList.remove('is-error');
    if(busy)setText('agentStudioChatAgentStatus','');
    renderChatAgentPendingFiles();
  }

  function chatAgentOpen() { return el('view-agent-studio')?.dataset.chatAgent === 'open'; }
  function chatAgentToolCatalog() { return tools.filter(item => !chatAgentFileToolIds.has(item.id)); }
  function updateAgentToolPanelCopy(mode='default') {
    setText('agentStudioToolsTitle', mode==='system'?'ChatAgent 工具':'可用工具');
    setText('agentStudioToolsDescription', mode==='system'?'勾选工具，下一条消息生效。':mode==='personal'?'当前对话按此智能体已保存的工具和知识库范围执行。':'按需为我的Agent启用工具。');
  }

  function pinChatAgentLayout(layout, previousRects) {
    chatAgentToolRectsBeforeOpen=previousRects;
    const [left,,right]=getComputedStyle(layout).gridTemplateColumns.split(/\s+/).map(Number.parseFloat);
    if(left>0)layout.style.setProperty('--agent-left-panel-width',`${left}px`);
    const toolsStyle=getComputedStyle(el('agentStudioTools'));
    const cardWidth=Number.parseFloat(toolsStyle.gridTemplateColumns);
    if(!(cardWidth>0))return;
    layout.style.setProperty('--agent-tool-card-width',`${cardWidth}px`);
    // The single-column panel removes one card and the gap between the two cards.
    if(right>0){
      const gap=Number.parseFloat(toolsStyle.columnGap)||0;
      layout.style.setProperty('--agent-chat-tool-panel-width',`${right-cardWidth-gap}px`);
    }
  }

  function chatAgentToolCardRects() {
    const root = el('agentStudioTools');
    const rects = new Map();
    for (const card of root?.querySelectorAll('.agent-studio-tool-card[data-tool-id]') || []) {
      rects.set(card.dataset.toolId, card.getBoundingClientRect());
    }
    return rects;
  }

  function animateChatAgentToolCards(previousRects) {
    if (!previousRects?.size || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const root = el('agentStudioTools');
    const cards = [...root?.querySelectorAll('.agent-studio-tool-card[data-tool-id]') || []];
    cards.forEach((card, index) => {
      const before = previousRects.get(card.dataset.toolId);
      if (!before) return;
      const after = card.getBoundingClientRect();
      const dx = before.left - after.left, dy = before.top - after.top;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
      card.animate([
        {transform: `translate(${dx}px,${dy}px)`, opacity: .55},
        {transform: 'translate(0,0)', opacity: 1},
      ], {duration: 540, delay: Math.min(index * 30, 180), easing: 'cubic-bezier(.16,1,.3,1)', fill: 'both'});
    });
  }

  let chatAgentSourceLoad = 0;
  async function updateChatAgentSources() {
    const select = el('agentStudioChatSource');
    if (!select) return;
    const stamp = ++chatAgentSourceLoad;
    const isSystem = chatAgentTargetId === 'system:chat-agent';
    const profile = isSystem ? null : getStudioAgent(chatAgentTargetId);
    select.hidden = isSystem ? chatAgentEngine !== 'agent' : !profile?.tools?.includes('read_only_sql');
    if (select.hidden) return;
    const previous = select.value;
    select.replaceChildren(new Option('选择业务数据源', ''));
    try {
      const result = await api('/myai/apijson/manager/connections/data-source/options', {method:'POST', body:JSON.stringify({purpose:'agent'})});
      if(stamp !== chatAgentSourceLoad) return;
      select.append(...result.items.map(item => new Option(item.name, item.id)));
      select.value = previous;
    } catch (error) {
      if(stamp === chatAgentSourceLoad) select.options[0].textContent = '数据源加载失败';
    }
  }

  function openChatAgent(agent=null) {
    const previousRects = chatAgentToolCardRects();
    const view=el('view-agent-studio'),layout=view?.querySelector('.agent-studio-layout');
    if(view&&layout&&!chatAgentOpen()){
      clearTimeout(chatAgentLayoutTimer);
      layout.classList.remove('agent-tool-layout-restoring');
      const pinned=Number.parseFloat(layout.style.getPropertyValue('--agent-left-panel-width'));
      if(!(pinned>0))pinChatAgentLayout(layout, previousRects);
    }
    applyChatAgentOpen(agent);
    animateChatAgentToolCards(previousRects);
  }

  function closeChatAgent() {
    const previousRects = chatAgentToolCardRects();
    const view=el('view-agent-studio'),layout=view?.querySelector('.agent-studio-layout'),wasOpen=chatAgentOpen();
    if(view&&layout&&wasOpen)layout.classList.add('agent-tool-layout-restoring');
    applyChatAgentClose();
    animateChatAgentToolCards(previousRects);
    if(layout&&wasOpen){
      clearTimeout(chatAgentLayoutTimer);
      chatAgentLayoutTimer=setTimeout(()=>{
        layout.classList.remove('agent-tool-layout-restoring');
        layout.style.removeProperty('--agent-left-panel-width');
        layout.style.removeProperty('--agent-tool-card-width');
        layout.style.removeProperty('--agent-chat-tool-panel-width');
        chatAgentToolRectsBeforeOpen=new Map();
      },700);
    }
  }
  function applyChatAgentOpen(agent=null) {
    const view = el('view-agent-studio'); if (!view) return;
    const isSystem= !agent || String(agent.id)==='system:chat-agent';
    const target=isSystem?(systemAgents.find(item=>item.id==='system:chat-agent')||systemAgents[3]):agent;
    const targetId=String(target?.id||'system:chat-agent');
    if(chatAgentOpen()&&chatAgentTargetId===targetId){el('agentStudioChatAgentInput')?.focus();return;}
    if(chatAgentOpen())applyChatAgentClose();
    chatAgentPreviousState={
      tab:activeAgentTab,
      tools:[...el('agentStudioTools').querySelectorAll('input[name="agentStudioTool"]:checked')].map(input=>input.value),
      collections:[...(el('agentStudioCollectionOptions')?.querySelectorAll('input[name="agentStudioCollection"]:checked')||[])].map(input=>input.value),
    };
    chatAgentTargetId=targetId;
    chatAgentTarget=target;
    chatAgentMessages=chatAgentMessagesByTarget.get(targetId)||[];
    view.dataset.chatAgent = 'open';
    el('agentStudioChatAgentPanel').hidden = false;
    activeAgentTab = isSystem?'system':'mine';
    setText('agentStudioChatAgentTitle',target?.name||'ChatAgent');
    setText('agentStudioChatAgentSubtitle',isSystem?'默认纯 Chat 对话；需要工具时在输入框左下角切换为 Agent+工具。':'使用此智能体已保存的模型、指令与工具配置。');
    el('agentStudioChatAgentClear').setAttribute('aria-label',`清空${target?.name||'智能体'}对话`);
    el('agentStudioChatAgentMode').hidden=!isSystem;
    updateAgentTabs();
    if(!chatAgentToolsInitialized && tools.length){chatAgentTools=chatAgentToolCatalog().filter(item=>!isCustomTool(item.id)).map(item=>item.id);chatAgentToolsInitialized=true;}
    if(isSystem){
      updateAgentToolPanelCopy('system');
      renderTools(chatAgentTools, chatAgentCollections, chatAgentToolCatalog());
    }else{
      updateAgentToolPanelCopy('personal');
      renderTools(target.tools||[],target.collections||[]);
      el('agentStudioTools').querySelectorAll('input,[data-studio-collection-configure]').forEach(control=>{control.disabled=true;});
      el('agentStudioCollections').querySelectorAll('input').forEach(control=>{control.disabled=true;});
    }
    renderAgents();
    updateChatAgentMode();
    renderChatAgentMessages();
    renderChatAgentPendingFiles();
    setChatAgentBusy(chatAgentSending);
    requestAnimationFrame(() => el('agentStudioChatAgentInput')?.focus());
  }

  function applyChatAgentClose() {
    const view = el('view-agent-studio'); if (!view) return;
    if(!view.dataset.chatAgent)return;
    const previous=chatAgentPreviousState;
    delete view.dataset.chatAgent;
    const panel=el('agentStudioChatAgentPanel');if(panel)panel.hidden=true;
    el('agentStudioChatAgentMode').hidden=false;
    chatAgentTargetId='';chatAgentTarget=null;chatAgentPreviousState=null;
    updateAgentToolPanelCopy('default');
    if(previous){
      activeAgentTab=previous.tab;
      renderTools(previous.tools,previous.collections);
      setAgentEditorAccess(getStudioAgent(activeAgentId)||null);
      updateAgentTabs();
    }
    renderAgents();
  }

  async function sendChatAgentMessage() {
    const input = el('agentStudioChatAgentInput'), question = String(input?.value || '').trim();
    if (!question || chatAgentSending) return;
    const targetId=chatAgentTargetId,isSystem=targetId==='system:chat-agent',messages=chatAgentMessages;
    const pendingFiles=chatAgentPendingFilesByTarget.get(targetId)||[];
    setChatAgentBusy(true);
    let attachments=[];
    try{
      if(pendingFiles.length){
        setText('agentStudioChatAgentStatus','正在上传附件…');
        attachments=await uploadChatAgentFiles(pendingFiles);
      }
    }catch(error){
      setChatAgentBusy(false);
      el('agentStudioChatAgentStatus').classList.add('is-error');
      setText('agentStudioChatAgentStatus',`上传失败：${error.message}`);
      input.focus();
      return;
    }
    const history = messages.filter(message => !message.pending && !message.error).slice(-20).map(message => ({role: message.role, content: String(message.content || ''), ...(message.attachments?.length?{attachments:message.attachments.map(file=>({file_id:file.file_id}))}:{})}));
    messages.push({role: 'user', content: question, ...(attachments.length?{attachments}: {})});
    const assistant={role:'assistant',content:'',pending:true,status:'思考中'};
    messages.push(assistant);
    chatAgentMessagesByTarget.set(targetId,messages);
    if(input.value===question)input.value='';
    if(attachments.length){chatAgentPendingFilesByTarget.set(targetId,[]);renderChatAgentPendingFiles();}
    renderChatAgentMessages();
    let failure = '', streamRenderTimer = null;
    const flushStream = () => {
      streamRenderTimer = null;
      if (chatAgentTargetId === targetId) renderChatAgentMessages();
    };
    try {
      const path=isSystem?`${base}/chat-agent/run`:`${base}/agents/${targetId}/run`;
      const payload=isSystem?{question,runtime_engine:chatAgentEngine,history,tools:chatAgentTools,collections:chatAgentCollections}:{question,history};
      const source = el('agentStudioChatSource');
      if (source && !source.hidden && source.value) payload.data_source_id = source.value;
      if (isSystem && chatAgentEngine === 'chat') payload.tools = [];
      if(attachments.length)payload.attachments=attachments.map(file=>({file_id:file.file_id}));
      const response=await fetch(path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,stream:true})});
      const result=await readWorkProgress(response,null,event=>{
        assistant.content = event.type === 'replace' ? String(event.content || '') : assistant.content + String(event.content || '');
        if (assistant.content && assistant.status !== '正在回答') {
          assistant.status = '正在回答';
          clearTimeout(streamRenderTimer);
          flushStream();
        } else if (streamRenderTimer === null) streamRenderTimer = setTimeout(flushStream, 50);
      },trace=>{
        if (!trace.length) return;
        const running = trace.filter(item=>item.status==='running');
        const relevant = running.length ? running : trace.slice(-1);
        const names = [...new Set(relevant.map(item=>tools.find(tool=>tool.id===item.tool)?.name||toolNames[item.tool]||'已授权工具'))];
        assistant.status = `${running.length ? '调用工具中' : '正在整理工具结果'} · ${names.join('、')}`;
        if (running.length) assistant.content = '';
        clearTimeout(streamRenderTimer);
        flushStream();
      });
      const engine = result.runtime_engine === 'agent' ? 'Agent+工具' : '纯Chat';
      messages[messages.length - 1] = {role: 'assistant', content: String(result.answer ?? assistant.content) || '（无回答）', meta: `${engine} · ${Number(result.duration_ms) || 0} ms`};
    } catch (error) {
      failure = `请求失败：${error.message}`;
      messages[messages.length - 1] = {role: 'assistant', content: failure, error: true};
    } finally {
      clearTimeout(streamRenderTimer);
      chatAgentMessagesByTarget.set(targetId,messages);
      setChatAgentBusy(false);
      if(chatAgentTargetId===targetId){
        if (failure) {
          setText('agentStudioChatAgentStatus', failure);
          el('agentStudioChatAgentStatus').classList.add('is-error');
        }
        renderChatAgentMessages();
        input.focus();
      }
    }
  }

  function selectAgent(id) {
    const agent=getStudioAgent(id); if(!agent)return;
    if(String(agent.id)==='system:chat-agent'){openChatAgent();return;}
    closeChatAgent();
    trialRunSequence++;
    activeAgentTab=agent.is_system?'system':'mine';
    discardSelectedProjectBinding();
    selectedProjectHandle=null; selectedProjectFiles=null; selectedProjectName=agent.project_name||'';
    activeAgentId=String(agent.id); el('agentStudioId').value=activeAgentId;
    renderAgentScenarioIntroduction(agent);
    activeAgentDirty=false;
    setText('agentStudioFormTitle',agent.is_system?'系统Agent详情':'智能体详情');
    el('agentStudioForm').querySelector('.agent-studio-panel-head p').textContent=agent.is_system?'系统配置由平台内置能力维护，当前显示只读说明。':'可在此编辑智能体设置，并在下方试运行。';
    el('agentStudioName').value=agent.name||''; el('agentStudioDescription').value=agent.description||'';
    el('agentStudioType').value=agent.agent_type||'dialogue'; el('agentStudioEngine').value=agent.runtime_engine||defaultEngine; updateAgentTypeUi(agent);
    el('agentStudioModel').value=agent.model||''; el('agentStudioInstructions').value=agent.instructions||''; resizeAgentInstructions();
    renderTools(agent.tools||[],agent.collections||[]);
    setAgentEditorAccess(agent);
    updateAgentEngineUi();
    if(agent.is_system) setText('agentStudioRunStatus',agentScenarioDescriptions[agent.id]?'请查看场景介绍。':'系统 Agent 由平台统一维护。');
    else if(agent.agent_type==='scenario')el('agentStudioForm').querySelector('.agent-studio-panel-head p').textContent='编辑名称和简介，在下方训练和预测。';
    else if(canManageAgent(agent)&&!el('agentStudioRun').disabled) setText('agentStudioRunStatus','已加载');
    setText('agentStudioRunMeta','');
    renderAgentAnswer(agent.is_system?(agentScenarioDescriptions[agent.id]?'请查看场景介绍。':'系统 Agent 由平台统一维护。'):'输入测试问题，运行后在这里查看回答。');
    el('agentStudioTrace').innerHTML='<p class="agent-studio-empty">本轮调用轨迹将在这里显示。</p>';
    el('agentStudioTraceSection').hidden=true;
    renderAgents();
  }

  function renderTrace(events=[]) {
    const root=el('agentStudioTrace'); root.replaceChildren();
    el('agentStudioTraceSection').hidden=!events.length;
    setText('agentStudioTraceCount',`${events.length}次工具调用`);
    if(!events.length){root.innerHTML='<p class="agent-studio-empty">本轮没有调用工具。</p>';return;}
    for(const event of events){
      const card=document.createElement('article'); card.className='agent-studio-trace-card';
      const head=document.createElement('div'); head.className='agent-studio-trace-head';
      const name=document.createElement('strong'); name.textContent=toolNames[event.tool]||tools.find(item=>item.id===event.tool)?.name||event.tool||'工具';
      const state=document.createElement('span'); state.className=`agent-studio-trace-status is-${event.status||'running'}`;
      state.textContent=event.status==='completed'?'已完成':event.status==='failed'?'失败':'执行中';
      const elapsed=document.createElement('small'); elapsed.textContent=`${Number(event.elapsed_ms)||0} ms`;
      head.append(name,state,elapsed); card.append(head);
      for(const [label,value] of [['输入',event.input],['结果',event.output]]){
        if(!value)continue;
        const detail=document.createElement('details'); detail.className='agent-studio-trace-detail';
        const summary=document.createElement('summary'); summary.textContent=label;
        const content=document.createElement('pre'); content.textContent=value;
        detail.append(summary,content); card.append(detail);
      }
      root.append(card);
    }
  }

  async function loadAgentStudio() {
    resetEditor();
    setText('agentStudioRunStatus','正在加载…');
    try {
      const agentResult=await api(`${base}/agents`);
      agents=agentResult.agents||[];
      agentsLoaded=true;
      updateLocalBridgeInstallLink();
      if(el('view-agent-studio').dataset.apiPanel==='open')renderPublishedAgentApis();
      if(activeAgentTab==='system')selectAgent(systemAgents[0].id);
      else if(agents.length)selectAgent(agents[0].id);
      else resetEditor();
      await loadStudioCatalogs();
    } catch(error) {
      setText('agentStudioRunStatus',error.message);
      if(el('view-agent-studio').dataset.apiPanel==='open'){
        const failure=document.createElement('div'); failure.className='agent-studio-api-empty is-error';
        failure.textContent=`读取失败：${error.message}`; el('agentStudioApiList').replaceChildren(failure);
      }
    }
  }

  async function loadStudioCatalogs() {
    const errors=el('agentStudioCatalogErrors');
    if (!errors) return;
    const username=managerCurrentUser?.username;
    const results=await Promise.allSettled([api(`${base}/collections`),api(`${base}/tools`)]);
    if (username!==managerCurrentUser?.username) return;
    const [collectionResult,toolResult]=results;
    collections=collectionResult.value?.collections||[];
    tools=toolResult.value?.tools||[];
    workToolCatalog=toolResult.value?.work_tools||[];
    defaultEngine=toolResult.value?.default_engine==='chat'?'chat':'agent';
    const failing=results.map((result,index)=>result.status==='rejected'?['知识库列表','工具目录'][index]:null).filter(Boolean);
    errors.hidden=!failing.length;
    el('agentStudioCatalogErrorText').textContent=failing.length?`${failing.join('、')}加载失败，可重试。`:'';
    const current=getStudioAgent(activeAgentId);
    if (current?.agent_type!=='scenario'&&!activeAgentDirty&&!chatAgentOpen()) {
      renderTools(current?.tools||[],current?.collections||[]);
      setAgentEditorAccess(current);
      updateAgentEngineUi();
    }
  }

  function selectAgentTab(tab) {
    activeAgentTab=tab==='mine'?'mine':'system';
    updateAgentTabs();
    const visibleAgents=activeAgentTab==='system'?systemAgents:sortAgentsByPin(agents);
    if(visibleAgents.length)selectAgent(visibleAgents[0].id);
    else resetEditor();
  }

  initCustomToolEditor();
  el('agentStudioCreate').addEventListener('click',()=>{activeAgentTab='mine';updateAgentTabs();resetEditor();});
  el('agentStudioChatAgentForm').addEventListener('submit',event=>{event.preventDefault();void sendChatAgentMessage();});
  el('agentStudioChatAgentInput').addEventListener('keydown',event=>{
    if(event.isComposing||event.keyCode===229)return;
    if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();void sendChatAgentMessage();}
  });
  el('agentStudioChatAgentUpload').addEventListener('click',()=>el('agentStudioChatAgentUploadInput').click());
  el('agentStudioChatAgentUploadInput').addEventListener('change',event=>{
    const files=Array.from(event.target.files||[]);event.target.value='';
    const pending=chatAgentPendingFilesByTarget.get(chatAgentTargetId)||[];
    let notice='';
    for(const file of files){
      if(pending.length>=10){notice='一次最多添加10个附件';break;}
      const extension=file.name.split('.').pop().toLowerCase();
      if(!chatAgentSupportedFileTypes.has(extension)){notice=`暂不支持${file.name}；请选择常见文本、DOCX、PPTX、XLSX/XLSM、PDF或图片文件`;continue;}
      pending.push({name:file.name,file});
    }
    chatAgentPendingFilesByTarget.set(chatAgentTargetId,pending);
    renderChatAgentPendingFiles();
    el('agentStudioChatAgentStatus').classList.toggle('is-error',Boolean(notice));
    setText('agentStudioChatAgentStatus',notice);
    el('agentStudioChatAgentInput').focus();
  });
  el('agentStudioChatAgentFiles').addEventListener('click',event=>{
    const button=event.target.closest('[data-chat-agent-file-index]');
    if(!button||chatAgentSending)return;
    const pending=chatAgentPendingFilesByTarget.get(chatAgentTargetId)||[];
    pending.splice(Number(button.dataset.chatAgentFileIndex),1);
    chatAgentPendingFilesByTarget.set(chatAgentTargetId,pending);
    renderChatAgentPendingFiles();
  });
  el('agentStudioChatAgentMode').addEventListener('click',event=>{
    const button=event.target.closest('[data-chat-agent-engine]');
    if(!button||chatAgentSending)return;
    chatAgentEngine=button.dataset.chatAgentEngine==='agent'?'agent':'chat';
    updateChatAgentMode();
  });
  el('agentStudioChatAgentClear').addEventListener('click',()=>{
    if(chatAgentSending)return;
    chatAgentMessages=[];chatAgentMessagesByTarget.set(chatAgentTargetId,chatAgentMessages);renderChatAgentMessages();setText('agentStudioChatAgentStatus','');el('agentStudioChatAgentInput').focus();
  });
  el('agentStudioChatAgentClose').addEventListener('click',closeChatAgent);
  el('agentStudioTabs').addEventListener('click',event=>{
    const tab=event.target.closest('[data-agent-tab]');
    if(tab&&tab.dataset.agentTab!==activeAgentTab)selectAgentTab(tab.dataset.agentTab);
  });
  el('agentStudioTabs').addEventListener('keydown',event=>{
    if(event.key!=='ArrowRight'&&event.key!=='ArrowLeft')return;
    const tabs=[...el('agentStudioTabs').querySelectorAll('[role="tab"]')],index=tabs.indexOf(event.target);
    if(index<0)return;
    event.preventDefault();
    const next=tabs[(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];
    next.focus(); next.click();
  });
  el('agentStudioMore').addEventListener('click',togglePublishedAgentApis);
  el('agentStudioApiClose').addEventListener('click',closePublishedAgentApis);
  el('agentStudioApiSearch').addEventListener('input',renderPublishedAgentApis);
  el('agentStudioApiSearchButton').addEventListener('click',renderPublishedAgentApis);
  el('agentStudioApiList').addEventListener('click',async event=>{
    const copyButton=event.target.closest('.agent-studio-api-copy');
    if(copyButton){
      const url=copyButton.closest('.agent-studio-api-card')?.querySelector('.agent-studio-api-url code')?.textContent||'';
      try { await copyManagerText(url); copyButton.textContent='已复制'; }
      catch(error) { await uiAlert(`复制失败：${error.message}`); }
      finally { setTimeout(()=>{if(copyButton.isConnected)copyButton.textContent='复制';},1200); }
      return;
    }
    const unpublish=event.target.closest('[data-agent-unpublish]');
    if(!unpublish)return;
    const agent=agents.find(item=>String(item.id)===String(unpublish.dataset.agentUnpublish));
    if(!agent||!await uiConfirm(`确认撤销“${agent.name}”的API发布吗？`,{okLabel:'确认撤销'}))return;
    unpublish.disabled=true;
    try { await toggleAgentPublish(agent); }
    finally { if(unpublish.isConnected)unpublish.disabled=false; }
  });
  el('agentStudioList').addEventListener('click',async event=>{
    const actionButton=event.target.closest('[data-agent-action]');
    if(actionButton){
      const agent=agents.find(item=>String(item.id)===String(actionButton.dataset.agentId));
      if(!agent)return;
      const actionMenu=actionButton.closest('details'); if(actionMenu)closeAgentMenu(actionMenu); actionButton.disabled=true;
      try {
        if(actionButton.dataset.agentAction==='pin')await toggleAgentPin(agent);
        else if(actionButton.dataset.agentAction==='config')selectAgent(agent.id);
        else if(actionButton.dataset.agentAction==='workbench')await openWorkAgent(agent);
        else if(actionButton.dataset.agentAction==='scenario'){
          selectAgent(agent.id);
          el('agentStudioScenarioTitle').focus();
        }
        else if(actionButton.dataset.agentAction==='dialogue-chat'){selectAgent(agent.id);openChatAgent(agent);}
        else if(actionButton.dataset.agentAction==='rename')await renameAgent(agent);
        else if(actionButton.dataset.agentAction==='publish')await toggleAgentPublish(agent);
        else if(actionButton.dataset.agentAction==='delete')await deleteAgent(agent);
      } finally {if(actionButton.isConnected)actionButton.disabled=false;}
      return;
    }
    const selectButton=event.target.closest('[data-agent-select]');
    if(selectButton){
      el('agentStudioList').querySelectorAll('.agent-studio-agent-menu[open]').forEach(menu=>{closeAgentMenu(menu);});
      if(selectButton.dataset.agentSelect==='system:work-agent'){
        const agent=systemAgents.find(item=>item.id===selectButton.dataset.agentSelect);
        await openWorkAgent({ ...agent, id:0, is_demo:true, runtime_engine:defaultEngine, project_name:'个人示例项目' });
      }else selectAgent(selectButton.dataset.agentSelect);
      return;
    }
  });
  el('agentStudioList').addEventListener('keydown',event=>{
    const details=event.target.closest('.agent-studio-agent-menu');
    if(event.key==='ContextMenu'||(event.shiftKey&&event.key==='F10')){
      const card=event.target.closest('.agent-studio-agent-card'),menu=card?.querySelector('.agent-studio-agent-menu');
      if(menu){event.preventDefault();const bounds=card.getBoundingClientRect();openAgentMenu({clientX:bounds.right-8,clientY:bounds.bottom-8},menu);return;}
    }
    if(event.key==='Escape'&&details?.open){event.preventDefault();closeAgentMenu(details);details.closest('.agent-studio-agent-card')?.querySelector('.agent-studio-list-item')?.focus();return;}
    const items=details?[...details.querySelectorAll('[role="menuitem"]:not(:disabled)')]:[];
    if(!items.length)return;
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      const index=items.indexOf(event.target),step=event.key==='ArrowDown'?1:-1;
      items[(index+step+items.length)%items.length].focus(); event.preventDefault();
    } else if(event.key==='Home'||event.key==='End'){
      items[event.key==='Home'?0:items.length-1].focus(); event.preventDefault();
    }
  });
  el('agentStudioList').addEventListener('contextmenu',event=>{
    const card=event.target.closest('.agent-studio-agent-card'),menu=card?.querySelector('.agent-studio-agent-menu');
    if(!menu)return;
    event.preventDefault();openAgentMenu(event,menu);
  });
  document.addEventListener('pointerdown',event=>{
    if(event.target.closest('#agentStudioList .agent-studio-agent-menu'))return;
    el('agentStudioList').querySelectorAll('.agent-studio-agent-menu[open]').forEach(menu=>{closeAgentMenu(menu);});
  });
  el('agentStudioTools').addEventListener('change',event=>{
    if(event.target.name==='agentStudioTool'){
      if(event.target.value==='knowledge_search'&&!event.target.checked)el('agentStudioCollections').hidePopover();
      if(chatAgentOpen()){chatAgentTools=[...el('agentStudioTools').querySelectorAll('input[name="agentStudioTool"]:checked')].map(input=>input.value);activeAgentDirty=false;setText('agentStudioChatAgentStatus','工具已更新，将在下一条消息生效');}else activeAgentDirty=Boolean(activeAgentId);
    }
  });
  el('agentStudioType').addEventListener('change',()=>updateAgentTypeUi());
  el('agentStudioCatalogRetry')?.addEventListener('click',loadStudioCatalogs);
  el('agentStudioScenarioPanel')?.addEventListener('scenario:active',event=>{
    const {id, modelId}=event.detail;
    agents=agents.map(agent=>String(agent.id)===String(id)?{...agent,scenario_active_model_id:modelId}:agent);
    renderAgents();
  });
  el('agentStudioEngine').addEventListener('change',()=>updateAgentEngineUi());
  el('agentStudioChooseProject').addEventListener('click',selectProjectFolder);
  el('agentStudioProjectInput').addEventListener('change',handleProjectFileInput);
  el('agentStudioCollections').addEventListener('change',event=>{
    if(event.target.name==='agentStudioCollection'){renderCollectionSummary();if(chatAgentOpen()){chatAgentCollections=[...el('agentStudioCollectionOptions').querySelectorAll('input[name="agentStudioCollection"]:checked')].map(input=>input.value);activeAgentDirty=false;setText('agentStudioChatAgentStatus','知识库范围已更新，将在下一条消息生效');}else activeAgentDirty=Boolean(activeAgentId);}
  });
  el('agentStudioCollections').addEventListener('input',event=>{
    if(event.target.id==='agentStudioCollectionSearch')filterCollections();
  });
  el('agentStudioTools').addEventListener('click',event=>{
    const picker=el('agentStudioCollections');
    const button=event.target.closest('[data-studio-collection-configure]');
    if(!button||button.disabled)return;
    const checkbox=document.querySelector('[name="agentStudioTool"][value="knowledge_search"]');
    if(checkbox.disabled)return;
    if(!checkbox.checked)checkbox.click();
    const anchor=button.getBoundingClientRect();
    picker.showPopover({source:button});
    const left=Math.max(8,anchor.right-picker.offsetWidth);
    const below=anchor.bottom+6;
    const top=below+picker.offsetHeight<=window.innerHeight-8 ? below : Math.max(8,anchor.top-picker.offsetHeight-6);
    picker.style.left=`${left}px`;
    picker.style.top=`${top}px`;
    el('agentStudioCollectionSearch').focus({preventScroll:true});
  });
  el('agentStudioForm').addEventListener('submit',async event=>{
    event.preventDefault();
    const existing=getStudioAgent(activeAgentId);
    if(existing?.is_system){setText('agentStudioRunStatus','系统Agent由平台统一维护，不能编辑或保存。');return;}
    if(existing&&!canManageAgent(existing)){showManagerPermissionToast('无权编辑该智能体，仅创建者或管理员可操作', event);return;}
    const payload=formData();
    if(payload.agent_type==='work'&&!activeAgentId&&!selectedProjectFiles){setText('agentStudioRunStatus','请先选择本地项目文件夹。');await uiAlert('创建工作型智能体前需要先选择项目文件夹。');return;}
    const projectFiles=selectedProjectFiles,projectHandle=selectedProjectHandle;
    if(existing?.agent_type==='work'&&(projectHandle||projectFiles)){
      setText('agentStudioRunStatus','工作型智能体创建后不能更换项目文件夹；请新建智能体绑定其他文件夹。');
      await uiAlert('工作型智能体创建后不能更换项目文件夹；请新建智能体绑定其他文件夹。');
      return;
    }
    const button=el('agentStudioSave'); button.disabled=true; setText('agentStudioRunStatus','正在保存…');
    try {
      const id=activeAgentId;
      const result=await api(id?`${base}/agents/${id}`:`${base}/agents`,{method:id?'PUT':'POST',body:JSON.stringify(payload)});
      if(!id&&payload.agent_type==='work'){
        try {await uploadSelectedProject(result.agent.id,projectFiles,projectHandle);}
        catch(error){
          try {
            await api(`${base}/agents/${result.agent.id}`,{method:'DELETE'});
            await removeProjectHandle(result.agent.id);
            selectedProjectHandle=null;selectedProjectFiles=null;selectedProjectName='';
            setText('agentStudioProjectName','项目绑定失败，请重新选择文件夹');
            setText('agentStudioRunStatus',`项目绑定失败，智能体创建已撤销：${error.message}`);
            await uiAlert(`项目文件夹未能绑定，已撤销本次智能体创建。请检查目录权限后重新创建。\n${error.message}`);
          } catch(cleanupError) {
            agents=await api(`${base}/agents`).then(value=>value.agents||[]);selectAgent(result.agent.id);
            setText('agentStudioRunStatus',`项目绑定失败，且无法撤销智能体：${cleanupError.message}`);
            await uiAlert(`项目文件夹未能绑定。请删除未完成的智能体后重新创建。\n${error.message}\n${cleanupError.message}`);
          }
          return;
        }
      }
      agents=await api(`${base}/agents`).then(value=>value.agents||[]);
      selectAgent(result.agent.id);
      if(result.agent.agent_type==='work'&&String(workAgent?.id)===String(result.agent.id)&&el('agentStudioWorkbench').open)await openWorkAgent(result.agent);
      setText('agentStudioRunStatus','已保存');
    } catch(error) { setText('agentStudioRunStatus',error.message); await uiAlert(error.message); }
    finally { button.disabled=false; }
  });

  const markAgentDirty=event=>{
    if(event.target.id==='agentStudioCollectionSearch')return;
    if(event.target.id==='agentStudioInstructions')resizeAgentInstructions();
    activeAgentDirty=Boolean(activeAgentId);
  };
  el('agentStudioForm').addEventListener('input',markAgentDirty);
  el('agentStudioForm').addEventListener('change',markAgentDirty);

  el('agentStudioRun').addEventListener('click',async()=>{
    if(getStudioAgent(activeAgentId)?.agent_type==='scenario')return;
    if(getStudioAgent(activeAgentId)?.is_system){const agent=getStudioAgent(activeAgentId);setText('agentStudioRunStatus',agentScenarioDescriptions[agent.id]?'该系统 Agent 仅提供场景介绍。':'系统 Agent 由平台统一维护。');return;}
    const agent=getStudioAgent(activeAgentId);
    if(agent?.agent_type==='work'){
      const button=el('agentStudioRun'); button.disabled=true; setText('agentStudioRunStatus','正在打开工作模式…');
      try {
        await openWorkAgent(agent);
        setText('agentStudioRunStatus','已打开工作模式。');
      } catch(error) {setText('agentStudioRunStatus',error.message);}
      finally {button.disabled=false;}
      return;
    }
    const question=el('agentStudioQuestion').value.trim();
    if(!activeAgentId||!question){setText('agentStudioRunStatus','请先选择或保存智能体并填写测试问题。');return;}
    const request=++trialRunSequence,agentId=activeAgentId,isCurrent=()=>request===trialRunSequence&&agentId===activeAgentId;
    let answer='',renderTimer=null;
    const flushAnswer=()=>{
      renderTimer=null;
      if(!isCurrent())return;
      const root=el('agentStudioAnswer'),scrollTop=root.scrollTop,follow=root.scrollHeight-scrollTop-root.clientHeight<40;
      renderAgentAnswer(answer);
      root.scrollTop=follow?root.scrollHeight:scrollTop;
    };
    const button=el('agentStudioRun'); button.disabled=true; setText('agentStudioRunStatus','智能体正在执行…');
    renderAgentAnswer('运行中…'); setText('agentStudioRunMeta',''); renderTrace([]);
    try {
      const response=await fetch(`${base}/agents/${agentId}/run`,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({question,stream:true})});
      const result=await readWorkProgress(response,null,event=>{
        if(!isCurrent())return;
        answer=event.type==='replace'?event.content:answer+event.content;
        if(renderTimer===null)renderTimer=setTimeout(flushAnswer,50);
      },events=>{if(isCurrent())renderTrace(events);});
      clearTimeout(renderTimer);renderTimer=null;
      if(!isCurrent())return;
      answer=String(result.answer??answer);flushAnswer(); setText('agentStudioRunMeta',`${result.runtime_engine==='chat'?'纯Chat':'Agent'} · ${(Number(result.duration_ms)||0).toLocaleString()} ms · ${result.run_id}`);
      if(result.files?.length){
        const files=document.createElement('div'); files.className='agent-studio-generated-files';
        for(const file of result.files){
          const link=document.createElement('a'); link.textContent=`下载${file.filename}`;
          const bytes=Uint8Array.from(atob(file.content_base64||''),character=>character.charCodeAt(0));
          link.href=URL.createObjectURL(new Blob([bytes],{type:file.media_type||'application/octet-stream'})); link.dataset.generatedUrl=link.href; link.setAttribute('download',file.filename||'download');
          files.append(link);
        }
        el('agentStudioAnswer').append(files);
      }
      renderTrace(result.trace||[]); setText('agentStudioRunStatus','运行完成');
    } catch(error) { if(isCurrent()){renderAgentAnswer(answer||error.message);setText('agentStudioRunStatus',`运行失败：${error.message}`);} }
    finally { clearTimeout(renderTimer);if(isCurrent())button.disabled=false; }
  });

  el('agentStudioAnswer').addEventListener('click',async event=>{
    const button=event.target.closest('.chat-code-copy');
    if(!button)return;
    try {
      const code=button.closest('.chat-code-block')?.querySelector('code');
      await copyManagerText(extractManagerCodeText(code)); button.textContent='已复制';
    } catch(error) { await uiAlert(`复制失败：${error.message}`); }
    finally { setTimeout(()=>{button.textContent='复制';},1200); }
  });

  el('agentStudioNewConversation').addEventListener('click',createWorkConversation);
  el('agentStudioConversationBatch').addEventListener('click',()=>{
    if(workIsSending||workHistoryBusy)return;
    if(workBatchMode&&workSelectedConversationIds.length){deleteWorkConversations(workSelectedConversationIds.slice());return;}
    workBatchMode=!workBatchMode;workSelectedConversationIds=[];renderWorkConversations();
  });
  el('agentStudioConversationSelectAll').addEventListener('click',()=>{
    if(workIsSending||workHistoryBusy)return;
    const ids=workConversations.map(item=>String(item.id));
    workSelectedConversationIds=ids.every(id=>workSelectedConversationIds.includes(id))?[]:ids;renderWorkConversations();
  });
  el('agentStudioDownloadAllButton').addEventListener('click',()=>downloadAllWorkspaceFiles());
  for(const prefix of ['agentStudioManualUpload','agentStudioManualFileUpload']){
    const input=el(`${prefix}Input`);
    el(`${prefix}Button`).addEventListener('click',()=>input.click());
    input.addEventListener('change',()=>handleManualProjectUpload(input));
  }
  el('agentStudioWorkbenchClose').addEventListener('click',confirmCloseWorkAgent);
  el('agentStudioWorkbench').addEventListener('close',()=>{workbenchCloseButtonOpenPending=false;syncAgentStudioWorkbenchCloseButton();workbenchPageEnterAnimation?.cancel();workbenchPageEnterAnimation=null;restoreWorkbenchOverlayControls();});
  el('agentStudioWorkbench').addEventListener('transitionend',syncAgentStudioWorkbenchCloseButton);
  {
    const studioView = el('view-agent-studio');
    if (studioView && typeof MutationObserver === 'function') {
      let wasActive = studioView.classList.contains('active');
      new MutationObserver(() => {
        const isActive = studioView.classList.contains('active');
        if (isActive && !wasActive) animateWorkbenchPageEnter();
        wasActive = isActive;
      }).observe(studioView, {attributes: true, attributeFilter: ['class']});
    }
  }
  document.addEventListener('keydown',event=>{
    if(event.key!=='Escape'||!el('agentStudioWorkbench').open)return;
    if(!el('view-agent-studio')?.classList.contains('active'))return;
    if(document.getElementById('agentStudioConfirmLayer')?.open)return;
    event.preventDefault();
    confirmCloseWorkAgent();
  });
  el('agentStudioWorkbench').addEventListener('cancel',event=>{if(event.target!==event.currentTarget)return;event.preventDefault();confirmCloseWorkAgent();});
  el('agentStudioBridgeInstallClose').addEventListener('click',()=>el('agentStudioBridgeInstallDialog').close());
  window.addEventListener('beforeunload',event=>{
    if(workAgent&&!workServerOnly&&workServerRevision){
      try {
        const blob=new Blob([JSON.stringify({revision:workServerRevision})],{type:'application/json'});
        navigator.sendBeacon(`${base}/agents/${workAgent.id}/workspace/close`,blob);
      } catch(_) {}
    }
    if(workAgent){event.preventDefault();event.returnValue='';}
  });
  document.addEventListener('visibilitychange',()=>{if(document.hidden)return;updateLocalBridgeInstallLink();if(workAgent&&!workServerOnly&&!workIsSending&&!workClosing&&!workManualUploadPromise)syncWorkProject().catch(error=>setWorkspaceStatus(error.message));});
  el('agentStudioWorkbench').addEventListener('close',renderAgents);
  const workbenchDialog=el('agentStudioWorkbench'),workbenchContent=document.querySelector('#shell > .content');
  if(workbenchDialog&&workbenchContent){
    workbenchContent.classList.add('agent-studio-workbench-content');
    const workbenchHost=document.createElement('div');
    workbenchHost.id='agentStudioWorkbenchHost';
    workbenchHost.className='agent-studio-workbench-host';
    const syncWorkbenchBounds=()=>{
      const style=getComputedStyle(workbenchContent),pixels=value=>Number.parseFloat(value)||0;
      const top=pixels(style.paddingTop),right=pixels(style.paddingRight),bottom=Math.max(0,pixels(style.paddingBottom)-top),left=pixels(style.paddingLeft);
      const hasFloatingBase=pixels(style.getPropertyValue('--floating-base-padding'))>0;
      workbenchHost.style.setProperty('padding',hasFloatingBase?'0px 0px 0px 0px':`${top}px ${right}px ${bottom}px ${left}px`,'important');
      syncAgentStudioWorkbenchCloseButton();
    };
    workbenchContent.append(workbenchHost);
    workbenchHost.append(workbenchDialog);
    workbenchContent.addEventListener('scroll',syncAgentStudioWorkbenchCloseButton,{passive:true});
    syncWorkbenchBounds();
    if(typeof ResizeObserver==='function'){
      const workbenchBoundsObserver=new ResizeObserver(syncWorkbenchBounds);
      workbenchBoundsObserver.observe(workbenchContent);
      workbenchBoundsObserver.observe(workbenchDialog);
    }
    const shell=document.getElementById('shell');
    if(shell&&typeof MutationObserver==='function')new MutationObserver(syncWorkbenchBounds).observe(shell,{attributes:true,attributeFilter:['class','data-layout','data-theme']});
    addEventListener('resize',syncWorkbenchBounds);
    addEventListener('scroll',syncAgentStudioWorkbenchCloseButton,{passive:true});
  }
  const conversationList=el('agentStudioConversationList');
  conversationList.addEventListener('contextmenu',event=>{
    const button=event.target.closest('[data-work-conversation]');
    if(!button)return;
    event.preventDefault();showWorkConversationMenu(event,button.dataset.workConversation);
  });
  conversationList.addEventListener('keydown',event=>{
    if((event.key==='ContextMenu'||(event.shiftKey&&event.key==='F10'))&&event.target.closest('[data-work-conversation]')){
      event.preventDefault();const bounds=event.target.closest('[data-work-conversation]').getBoundingClientRect();
      showWorkConversationMenu({clientX:bounds.left,clientY:bounds.bottom},event.target.closest('[data-work-conversation]').dataset.workConversation);
    }
  });
  conversationList.addEventListener('click',event=>{
    const select=event.target.closest('[data-work-select]');
    if(select){
      if(workIsSending||workHistoryBusy)return;
      const id=select.dataset.workSelect;workSelectedConversationIds=select.getAttribute('aria-checked')!=='true'?[...workSelectedConversationIds.filter(item=>item!==id),id]:workSelectedConversationIds.filter(item=>item!==id);renderWorkConversations();return;
    }
    const button=event.target.closest('[data-work-conversation]');
    if(button&&!workHistoryBusy)loadWorkConversation(button.dataset.workConversation).catch(error=>{setWorkspaceStatus(error.message);workHistoryDialog(uiAlert,error.message);});
  });
  const workspaceTree=el('agentStudioWorkspaceFiles');
  const workspaceFolder=target=>target?.closest('summary')?.parentElement?.dataset.workspaceDirectory;
  el('agentStudioWorkspaceMenu').addEventListener('keydown',event=>{
    const items=[...event.currentTarget.querySelectorAll('button:not(:disabled)')];
    if(!items.length||!['ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
    event.preventDefault();
    const index=items.indexOf(document.activeElement);
    const next=event.key==='Home'?0:event.key==='End'?items.length-1:
      (index+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;
    items[next].focus();
  });
  workspaceTree.addEventListener('contextmenu',event=>{
    const file=event.target.closest('.agent-studio-work-file')?.querySelector('[data-workspace-read]');
    const directory=workspaceFolder(event.target);
    if(file?.disabled||!workDirectoryState?.revision)return;
    event.preventDefault();
    showWorkspaceMenu(event,file,directory);
  });
  workspaceTree.addEventListener('pointerdown',event=>{
    if(event.pointerType!=='mouse'||event.button!==0)return;
    workspaceDrag=null;
    const file=event.target.closest('[data-workspace-movable]');
    if(file)workspaceDrag={file,id:event.pointerId,x:event.clientX,y:event.clientY,started:false,title:null};
  });
  workspaceTree.addEventListener('pointermove',event=>{
    const drag=workspaceDrag;
    if(!drag||drag.id!==event.pointerId||!(event.buttons&1))return;
    if(!drag.started){
      if(Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<5)return;
      drag.started=true;
      drag.file.setPointerCapture(event.pointerId);
    }
    const title=document.elementFromPoint(event.clientX,event.clientY)?.closest('summary');
    if(drag.title!==title){
      drag.title?.classList.remove('is-workspace-drop-target');
      drag.title=title?.parentElement?.dataset.workspaceDirectory?title:null;
      drag.title?.classList.add('is-workspace-drop-target');
    }
  });
  workspaceTree.addEventListener('lostpointercapture',()=>{
    workspaceDrag?.title?.classList.remove('is-workspace-drop-target');
  });
  workspaceTree.addEventListener('pointerup',event=>{
    const drag=workspaceDrag;
    if(!drag||drag.id!==event.pointerId||!drag.started)return;
    const directory=workspaceFolder(document.elementFromPoint(event.clientX,event.clientY));
    drag.title?.classList.remove('is-workspace-drop-target');
    if(directory)editWorkspaceTree('move_file',drag.file.dataset.workspaceRead,directory);
  });
  workspaceTree.addEventListener('click',event=>{
    if(workspaceDrag?.started&&event.detail){workspaceDrag=null;event.preventDefault();return;}
    workspaceDrag=null;
    const resolve=event.target.closest('[data-workspace-resolve]');
    if(resolve){resolveWorkspaceConflict(resolve.dataset.workspacePath,resolve.dataset.workspaceResolve);return;}
    const keep=event.target.closest('[data-workspace-keep]');
    if(keep){keepWorkspaceFile(keep.dataset.workspaceKeep,keep);return;}
    const file=event.target.closest('[data-workspace-read]');
    if(file){
      if(!file.disabled&&(event.detail===0||event.detail===2))openWorkspaceFilePreview(file.dataset.workspaceRead,file);
      return;
    }
    const directory=workspaceFolder(event.target);
    if(directory){
      event.preventDefault();
      const title=event.target.closest('summary');
      title.parentElement.open=!title.parentElement.open;
      selectWorkspaceDirectory(directory);
      [...workspaceTree.querySelectorAll('details[data-workspace-directory]')]
        .find(item=>item.dataset.workspaceDirectory===directory)?.querySelector('summary')?.focus();
    }else if(workUploadDirectory&&!event.target.closest('.agent-studio-work-file')){
      selectWorkspaceDirectory('');
    }
  });
  el('agentStudioWorkspaceSearch').addEventListener('input',renderWorkspaceFiles);
  const workAttachmentInput=el('agentStudioWorkAttachmentInput');
  el('agentStudioWorkAttach').addEventListener('click',()=>workAttachmentInput.click());
  bindChatFileSelection(el('agentStudioWorkInput'),workAttachmentInput,files=>{
    if(!workAgent||workIsSending)return;
    const notice=addChatAttachmentFiles(workPendingFiles,files);
    renderWorkPendingFiles();
    if(notice)setWorkspaceStatus(notice);
    el('agentStudioWorkInput').focus();
  });
  el('agentStudioWorkAttachments').addEventListener('click',event=>{
    const button=event.target.closest('[data-chat-agent-file-index]');
    if(!button||workIsSending)return;
    workPendingFiles.splice(Number(button.dataset.chatAgentFileIndex),1);
    renderWorkPendingFiles();
  });
  el('agentStudioWorkComposer').addEventListener('submit',sendWorkMessage);
  const workComposerCompletion=window.AgentWorkComposer.attach(el('agentStudioWorkInput'),el('agentStudioWorkCompletion'),()=>({files:workFiles,directories:workDirectoryState?.directories||[],tools:workToolCatalog}));
  el('agentStudioWorkInput').addEventListener('keydown',event=>{
    if(event.defaultPrevented)return;
    if(event.key==='Enter'&&(event.isComposing||event.keyCode===229))return;
    if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();el('agentStudioWorkComposer').requestSubmit();}
  });

  window.loadAgentStudio=loadAgentStudio;
  document.addEventListener('DOMContentLoaded',()=>{
    if(!agentsLoaded&&el('view-agent-studio')?.classList.contains('active'))loadAgentStudio();
  });
})();
