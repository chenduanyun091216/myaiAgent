const fs = require('fs');
const path = require('path');
const assert = require('assert');
const root = path.resolve(__dirname, '../..');
const template = fs.readFileSync(path.join(root, 'templates/manager/agent-studio.html'), 'utf8');
const sidebar = fs.readFileSync(path.join(root, 'templates/manager/sidebar.html'), 'utf8');
const script = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.css'), 'utf8');
const index = fs.readFileSync(path.join(root, 'templates/manager/index.html'), 'utf8');

for (const id of [
  'view-agent-studio', 'agentStudioList', 'agentStudioForm', 'agentStudioInstructions',
  'agentStudioCollections', 'agentStudioQuestion', 'agentStudioAnswer',
  'agentStudioTrace', 'agentStudioTraceSection', 'agentStudioEngine',
]) assert(template.includes(`id="${id}"`), `missing ${id}`);

assert(sidebar.includes('data-view="agent-studio"'));
assert(script.includes('checkbox.value=item.id'));
assert.match(script, /ocr_my_files:'shared\/icons\/ocr-scan'/);
assert(script.includes("el('agentStudioCollections').addEventListener('change'"));
assert(script.includes('api(`${base}/tools`)'));
assert(script.includes('/jxai/apijson/manager/agent-studio'));
assert.match(script, /const canRun = Boolean\(agent && !isSystem && typeof managerCurrentUser !== 'undefined' && managerCurrentUser\s*&& \(!onlyOwner \|\| agent.created_by===managerCurrentUser.username\)\)/);
assert.match(script, /el\('agentStudioRun'\),canRun,isScenario\?'系统 Agent 请查看场景介绍。':'请先选择智能体并登录后试运行'/);
assert(script.includes("agentScenarioDescriptions[agent.id]?'该系统 Agent 仅提供场景介绍。':'系统 Agent 由平台统一维护。'"));
assert.doesNotMatch(script, /无权试运行该智能体，仅创建者或管理员可操作/);
assert.match(script, /setManagerPermission\(control,allowed,'无权编辑该智能体，仅创建者或管理员可操作'\)/);
assert(template.includes('id="agentStudioCollections"'));
assert.doesNotMatch(template, /<summary[^>]*aria-label="选择知识库集合"/);
assert.match(template, /id="agentStudioCollections"[^>]*popover="auto"/);
assert.match(template, /id="agentStudioCreate"[^>]*data-manager-icon="none"[^>]*><svg/);
assert(!template.includes('id="agentStudioCollectionPickerHost"'));
assert(template.includes('id="agentStudioMore"'));
assert(template.includes('id="agentStudioApiPanel"'));
assert(template.includes('id="agentStudioApiList"'));
assert(template.includes('id="agentStudioApiClose"'));
assert(template.includes('id="agentStudioApiSearch"'));
assert(template.includes('id="agentStudioApiSearchButton"'));
assert(!template.includes('agentStudioApiInfo'));
assert(script.includes("content.textContent=value"));
assert.match(css, /\.agent-studio-list-icon\s*\{/);
assert.match(css, /\.agent-studio-agent-menu-items\s*\{[^}]*width:max-content;[^}]*max-width:calc\(100vw - 24px\)/);
assert.match(css, /#view-agent-studio \.agent-studio-agent-card:has\(\.agent-studio-agent-menu\[open\]\)\s*\{\s*transform:none;\s*transition:none;\s*\}/);
assert.match(css, /#view-agent-studio \.agent-studio-list\s*\{[^}]*padding:4px 1px;[^}]*margin-right:0;[^}]*scrollbar-gutter:auto;/);
assert.match(index, /agent-studio\.css\?v=[^"\s]+/);
assert.match(index, /agent-studio\.js\?v=[^"\s]+/);
assert.match(script, /showDirectoryPicker/, 'the workbench supports selecting a local project folder');
assert(script.includes("window.loadAgentStudio=loadAgentStudio"));
assert(script.includes('JSON.parse(text)'));
assert(script.includes('JSON.stringify(parsed,null,2)'));
assert(script.includes('window.renderManagerMarkdown(text)'));
assert(script.includes("/agents/${agent.id}/publish"));
assert(script.includes("/jxai/apijson/agents/${agent.id}/run"));
assert(script.includes('function renderPublishedAgentApis()'));
assert.match(script, /published\.filter\(agent=>[\s\S]*?agent\.name[\s\S]*?\/jxai\/apijson\/agents/);
assert(script.includes("el('agentStudioApiSearch').addEventListener('input',renderPublishedAgentApis)"));
assert(css.includes('.agent-studio-api-panel-head .agent-studio-more { width:28px; height:28px;'));
assert(script.includes("dataset.agentUnpublish=String(agent.id)"));
assert(script.includes("agentStudioApiClose').addEventListener('click',closePublishedAgentApis"));
assert(!template.includes('id="agentStudioPublish"'));
assert(!template.includes('id="agentStudioDelete"'));
assert(script.includes("item.dataset.agentAction=action"));
assert(script.includes("uiPrompt('请输入新的智能体名称'"));
assert(script.includes("['rename','重命名']"));
assert(script.includes("['delete','删除']"));
assert(script.includes("published?'撤销API发布':'发布为API'"));
assert(script.includes("role','menuitem"));
assert(script.includes("event.key==='ArrowDown'||event.key==='ArrowUp'"));
assert(script.includes("event.key==='Escape'&&details?.open"));
assert(!/\beval\s*\(|new\s+Function\s*\(/.test(script));
assert(template.includes('id="agentStudioType"'));
assert.match(template, /id="agentStudioType"[^>]*><option value="dialogue" selected>对话型/);
assert.match(template, /id="agentStudioEngine"[\s\S]*?value="agent"[\s\S]*?value="chat" selected/);
assert.match(script, /function resetEditor\(\) \{[\s\S]*?el\('agentStudioType'\)\.value='dialogue';[\s\S]*?el\('agentStudioEngine'\)\.value='chat';/);
assert(script.includes("runtime_engine: el('agentStudioEngine').value"));
assert(!template.includes('id="agentStudioEngineHint"'));
assert(!script.includes('agentStudioEngineHint'));
assert(script.includes('Chat引擎生成变更并校验'));
assert(!css.includes('.agent-studio-workbench-layout.is-chat .agent-studio-workbench-files { display:none; }'));
assert(script.includes('defaultEngine=toolResult.value?.default_engine===\'chat\'?\'chat\':\'agent\''));
assert(template.includes('id="agentStudioProjectPicker"'));
assert(template.includes('id="agentStudioChooseProject"'));
assert.match(template, /id="agentStudioProjectInput"[^>]*webkitdirectory/);
assert(template.includes('id="agentStudioWorkbench"'));
assert(template.includes('id="agentStudioWorkspaceFiles"'));
assert(script.includes('/workspace/upload'));
const workspaceFiles=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/workspace-files.js'),'utf8');
assert(workspaceFiles.includes('webkitRelativePath'));
assert(script.includes('workServerOnly'));
assert(template.includes('id="agentStudioManualUploadButton"'));
assert(template.includes('id="agentStudioManualUploadInput"'));
assert(script.includes('uploadManualProjectFiles'));
assert(script.includes("addAction('下载文件',"));
assert(script.includes('downloadWorkspaceFile'));
assert(script.includes('data-workspace-keep'));
assert(script.includes('hydrateProjectHandleFromWorkspace'));
assert(script.includes("selectedProjectName=handle.name"));
assert(!script.includes('不能更换工作区目录名'));
assert.match(script, /workspace\/files\/query`,\{method:'POST',body:JSON\.stringify\(\{\}\)\}\)/);
assert.match(script, /conversations\/query`,\{method:'POST',body:JSON\.stringify\(\{\}\)\}\)/);
assert.match(script, /conversations\/\$\{conversationId\}`,\{method:'POST',body:JSON\.stringify\(\{\}\)\}\)/);
assert.equal((script.match(/showDirectoryPicker\(\{id:'jxai-agent-studio-project',mode:'readwrite'\}\)/g)||[]).length,1);
assert(script.includes("handle.requestPermission({mode:'readwrite'})"));
assert(script.includes('const unchanged=localHash===file.base_sha256;'));
assert(css.includes('prefers-reduced-motion:reduce'));
assert(template.includes('class="agent-studio-work-composer chat-composer"'));
assert(css.includes('.agent-studio-conversation-item:focus-visible'));
assert(script.includes("ocr_my_files:'OCR识别我的图片和文档'"));
assert(template.includes('class="agent-studio-list-description"'));
for (const title of ['输入名称', '选择类型', '执行引擎', '选择模型']) assert(template.includes(`<span>${title}</span>`));
assert.equal((template.match(/class="agent-studio-field agent-studio-field-inline"/g)||[]).length,4);
assert(/<header class="agent-studio-panel-head">\s*<h3 id="agentStudioFormTitle">智能体详情<\/h3>/.test(template));
assert(/<header class="agent-studio-panel-head agent-studio-test-head">\s*<h3 id="agentStudioTestTitle">试运行<\/h3>/.test(template));
assert(!template.includes('AGENT DIRECTORY'));
assert(!template.includes('TEST AREA'));
assert(script.includes("className='agent-studio-list-meta'"));
assert(css.includes('.agent-studio-list-head,.agent-studio-panel-head { display:grid;'));
assert(css.includes('.agent-studio-list-head .small-btn,.agent-studio-actions { grid-column:2; grid-row:2; align-self:center; }'));
assert(css.includes('.agent-studio-answer { min-height:0; max-height:210px; overflow:auto; padding:9px 10px;'));
assert(css.includes('font-size:11px; line-height:1.45; white-space:normal; overflow-wrap:anywhere;'));
assert(css.includes('.agent-studio-answer p,.agent-studio-answer ul,.agent-studio-answer ol,.agent-studio-answer blockquote { margin:3px 0; }'));
assert(css.includes('.agent-studio-answer li { margin:1px 0; }'));
assert(css.includes('.agent-studio-view.active > .view-title { margin-bottom:4px; padding-bottom:6px; }'));
assert(css.includes('#shell[data-theme="midnight"]'));
assert(css.includes('background:linear-gradient(180deg,rgba(220,239,235,.08),rgba(230,244,242,.08))'));
assert(css.includes('.agent-studio-agent-menu-items'));
assert(css.includes('@media(max-width:900px)'));
assert(css.includes('.agent-studio-view.active > .view-scroll'));
assert(css.includes('.agent-studio-collection-menu'));
assert(css.includes('.agent-studio-collection-options { display:grid; min-height:0; max-height:200px; gap:3px; overflow-y:auto; overscroll-behavior:contain; }'));
assert(css.includes('.agent-studio-collection-option { display:flex; min-width:0; align-items:center; gap:6px; padding:4px 6px;'));
assert(css.includes('.agent-studio-collection-options { max-height:150px; }'));
assert(css.includes('overflow:hidden; overscroll-behavior:contain;'));
assert(css.includes('.agent-studio-tools { display:grid; min-height:0; flex:1 1 0; align-content:start; gap:7px; overflow-y:auto; overscroll-behavior:contain; }'));
assert(css.includes('.agent-studio-history-section { min-height:0; flex:1 1 120px; grid-template-rows:auto minmax(0,1fr); overflow:hidden;'));
assert(css.includes('.agent-studio-trace,.agent-studio-runs { display:grid; min-height:0; align-content:start; gap:5px; overflow-y:auto; overscroll-behavior:contain; }'));
assert(css.includes('.agent-studio-trace { max-height:215px; }'));
assert(css.includes('#agentStudioInstructions { height:54px; min-height:54px; overflow-y:hidden; resize:none; }'));
assert(template.includes('id="agentStudioAnswer" class="agent-studio-answer chat-markdown"'));
const managerScripts = fs.readFileSync(path.join(root, 'static/manager/navigation-controller.js'), 'utf8');
const switchStart = managerScripts.indexOf('function switchView(');
const switchEnd = managerScripts.length;
let studioLoads = 0;
require('node:vm').runInNewContext(
  managerScripts.slice(switchStart, switchEnd)
    .replace(/\{%[\s\S]*?%\}/g, '')
    .replace(/\{\{[\s\S]*?\}\}/g, 'false') + "\nswitchView('agent-studio', false);",
  {
    selectManagerNavItem() {},
    api: () => Promise.resolve({}),
    URL, managerViewFromUrl: () => "dashboard", managerDatabaseWorkbenchOpen: false,
    managerCurrentUser: { is_admin: false },
    managerResolveRoleView: name => ({view:name}),
    managerViewNames: new Set(['agent-studio']), managerVisitedViews: new Set(),
    window: { location: {href:"https://example.test/jxai/manager"}, addEventListener() {} },
    document: { querySelectorAll: () => [], querySelector: () => null, addEventListener() {} },
    $: () => ({textContent: ''}), loadAgentStudio: () => { studioLoads += 1; },
  },
);
assert.equal(studioLoads, 1, 'directly opening the studio initializes it without a menu click');


assert.match(css, /#shell \.agent-studio-agent-card:not\(\.active\):hover\s*\{[^}]*background:/);
assert.doesNotMatch(css, /\.agent-studio-list-item:hover/);

assert.match(script, /selectAgent\(selectButton\.dataset\.agentSelect\)/);
assert.match(script, /actionButton\.dataset\.agentAction==='workbench'\)await openWorkAgent\(agent\)/);
assert(script.includes("el('agentStudioWorkbench').show()"));
assert(script.includes("if(!agent.is_demo&&!canManageAgent(agent)){await uiAlert('仅创建者或管理员可进入该工作型智能体。');return;}"));
assert(script.includes("selectButton.dataset.agentSelect==='system:work-agent'"));
assert(script.includes("el('agentStudioWorkbenchClose').addEventListener('click',confirmCloseWorkAgent)"));
assert.doesNotMatch(script, /work_agent|openWorkAgentTab/);
assert.match(script, /workbenchHost\.className='agent-studio-workbench-host';[\s\S]*?workbenchContent\.append\(workbenchHost\);\s*workbenchHost\.append\(workbenchDialog\)/);
assert.doesNotMatch(script, /fitWorkAgentDialog|el\('agentStudioWorkbench'\)\.showModal\(/);
assert.match(css, /\.agent-studio-workbench-host\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0;/);
assert.match(css, /\.agent-studio-workbench \{[^}]*position:relative;[^}]*flex:1 1 auto;[^}]*width:100%;[^}]*height:auto;[^}]*border-radius:14px;/);
assert.match(css, /\.agent-studio-workbench::backdrop \{ background:transparent; \}/);


const fileBytesSource=script.match(/function workspaceFileBytes\(file\) \{[\s\S]*?\n  \}/)[0];
const decodeWorkspaceFile=require('node:vm').runInNewContext(`${fileBytesSource}; workspaceFileBytes`,{
  Uint8Array,TextEncoder,atob:value=>Buffer.from(value,'base64').toString('binary'),
});
const binary=Buffer.from([0,255,80,75,13,10,128]);
assert.deepEqual(Buffer.from(decodeWorkspaceFile({is_binary:true,content_base64:binary.toString('base64')})),binary);
assert.equal(Buffer.from(decodeWorkspaceFile({content:'中文正文\n'})).toString('utf8'),'中文正文\n');
assert(script.includes('await writable.write(workspaceFileBytes(file))'));
assert(script.includes('link.download=path.split(\'/\').join(\'__\')'));

assert(index.indexOf('workspace-sync.js?')<index.indexOf('agent-studio.js?'));
assert.match(script, /agent-studio-workbench-open[\s\S]*?open\.dataset\.agentAction=isWork\?'workbench':'dialogue-chat'/);
assert.match(script, /const actionMenu=actionButton\.closest\('details'\);\s*if\(actionMenu\)closeAgentMenu\(actionMenu\)/);

assert.doesNotMatch(css, /bottom:calc\(100% \+ 7px\)/);
assert(css.includes('transform:translateY(-3px) rotate(-3deg)'));

assert.match(template, /id="agentStudioCustomTools"[\s\S]*?<span>新增工具<\/span>/);
assert.match(template, /id="agentStudioCustomToolDialog"[^>]*data-manager-select-dialog/);
assert.match(template, /id="agentStudioCustomToolPicker"[^>]*hidden/);
assert.match(script, /agentStudioCustomToolPicker'\)\.hidden=!definitions\.length/);
assert.doesNotMatch(script, /window\.confirm\('放弃尚未保存的工具修改/);
assert.match(script, /studioDialog\(dialog,uiConfirm,'放弃尚未保存的工具修改/);
assert.match(template, /<pre aria-hidden="true"><code><\/code><\/pre>\s*<textarea[^>]*name="parameters"[^>]*wrap="off"/);
assert.match(script, /bindCodeEditor\(parameters,'json'\)/);
assert.match(css, /textarea:is\(\[name="description"\],\[name="returns"\]\) \{ font-weight:400; \}/);
assert.match(template, /input_data\["city_name"\]/);
assert.match(template, /id="agentStudioCustomToolParameterHint" class="agent-studio-tool-help"/);
assert.match(css, /\.agent-studio-tool-help code \{[^}]*color:var\(--text\);[^}]*background:transparent;/);
for (const [kind, color] of [['property', 'identifier'], ['keyword', 'keyword'], ['string', 'string'], ['literal', 'value']]) {
  assert.match(css, new RegExp(`\\.agent-studio-tool-code-editor pre [^{]*\\.syntax-token-${kind}[^{]*\\{ color:var\\(--tool-code-${color}\\); \\}`));
}
const picker = {
  style: {}, offsetWidth: 280, offsetHeight: 180,
  showPopover({source}) { this.source = source; },
};
const knowledgeTool = {
  checked: false,
  click() { this.checked = !this.checked; },
};
let handlePickerClick;
let searchFocused = false;
const collectionClickBinding = script.slice(
  script.indexOf("  el('agentStudioTools').addEventListener('click',event=>{\n    const picker=el('agentStudioCollections');"),
  script.indexOf("  el('agentStudioForm').addEventListener('submit'"),
);
require('node:vm').runInNewContext(collectionClickBinding, {
  document: { querySelector: selector => selector === '[name="agentStudioTool"][value="knowledge_search"]' ? knowledgeTool : null },
  el: id => ({
    agentStudioTools: { addEventListener: (_type, listener) => { handlePickerClick = listener; } },
    agentStudioCollections: picker,
    agentStudioCollectionSearch: { focus: () => { searchFocused = true; } },
  })[id],
  window: { innerHeight: 600 },
});
let anchor = { right: 410, top: 100, bottom: 122 };
const configureButton = {
  closest: selector => selector === '[data-studio-collection-configure]' ? configureButton : null,
  getBoundingClientRect: () => anchor,
};
handlePickerClick({ target: configureButton });
assert(knowledgeTool.checked, 'configuring an unchecked knowledge tool enables it');
assert(picker.source === configureButton && searchFocused, 'the knowledge tool button opens and focuses the picker');
assert.deepEqual(picker.style, { left: '130px', top: '128px' });
anchor = { right: 190, top: 490, bottom: 512 };
handlePickerClick({ target: configureButton });
assert(knowledgeTool.checked, 'configuring an enabled knowledge tool leaves it enabled');
assert.deepEqual(picker.style, { left: '8px', top: '304px' }, 'the picker fits near the left and bottom viewport edges');
knowledgeTool.checked = false;
picker.source = null;
for (const control of [knowledgeTool, configureButton]) {
  control.disabled = true;
  handlePickerClick({ target: configureButton });
  assert(!knowledgeTool.checked && !picker.source, 'disabled controls cannot enable the tool or open the picker');
  control.disabled = false;
}
assert.match(script, /if\(item\.id==='knowledge_search'\)\{[\s\S]*?createElement\('button'\)[\s\S]*?\.dataset\.studioCollectionConfigure[\s\S]*?card\.append\(button\)/);
assert.match(css, /^\.agent-studio-collection-configure \{ display:inline-flex;/m, 'the configuration button is visible before checking the tool');
assert.match(css, /\.agent-studio-collection-configure \{[^}]*height:22px;/, 'the configuration button is compact');

console.log('PASS agent_studio_editor_test');
