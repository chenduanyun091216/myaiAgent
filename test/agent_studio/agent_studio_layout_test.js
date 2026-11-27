const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../..');
const html = fs.readFileSync(path.join(root, 'templates/manager/agent-studio.html'), 'utf8');
const script = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.css'), 'utf8');

assert.match(html, /id="agentStudioWorkspaceSearch"[\s\S]*?class="[^"]*agent-studio-workspace-uploads"([\s\S]*?)id="agentStudioWorkspaceFiles"/);
for (const id of ['agentStudioManualFileUploadButton', 'agentStudioManualUploadButton']) {
  assert.match(html, new RegExp(`id="${id}"[^>]*><svg[^>]*aria-hidden="true"[^>]*>.*?</svg><span>上传文件(?:夹)?</span></button>`));
}

assert.match(html, /data-agent-tab="system"[^>]*>(?:<(?!\/button>)[^>]+>)*系统Agent/);
assert.match(html, /data-agent-tab="mine"[^>]*>(?:<(?!\/button>)[^>]+>)*我的Agent/);
assert.match(html, /<div class="agent-studio-center-column">[\s\S]*?agentStudioForm[\s\S]*?agentStudioTestTitle/);
assert.match(html, /id="agentStudioTestPanel"[^>]*aria-labelledby="agentStudioTestTitle"/);
assert.match(html, /id="agentStudioScenarioIntro"[^>]*hidden/);
for(const id of ['agentStudioScenarioSummary','agentStudioScenarioSubject','agentStudioScenarioBasis','agentStudioScenarioResult','agentStudioScenarioEndpoint']) assert(html.includes(`id="${id}"`),`missing ${id}`);
assert.match(html, /<aside class="agent-studio-panel agent-studio-tools-panel"[\s\S]*?agentStudioToolSection/);
assert.ok(html.indexOf('agentStudioToolSection') > html.indexOf('</form>'), 'tool catalog should sit outside the details form');
assert.match(html, /value="builtin" disabled/);

const systemAgentPositions=['智能报告','鹰眼速查','劳务驻点评价OCR','ChatAgent','WorkAgent'].map(name=>script.indexOf(`name:'${name}'`));
assert.ok(systemAgentPositions.every(position=>position>=0));
assert.ok(systemAgentPositions.every((position,index)=>index===0||systemAgentPositions[index-1]<position),'system agents should appear in requested order');
for(const [id,path] of [['system:smart-report','shared/icons/documents'],['system:eagle-eye','shared/icons/eye-inspection'],['system:labor-site-ocr','shared/icons/ocr-scan'],['system:work-agent','chat/avatar-assistant']]) assert(script.includes(`'${id}':'${path}'`));
const toolIcons=[['knowledge_search','knowledge-search'],['read_only_sql','sql-database'],['format_sql','sql-format'],['inspect_json','json-inspect'],['calculate','calculator'],['generate_spreadsheet','spreadsheet'],['transform_json','json-transform'],['search_my_files','file-search'],['ocr_my_files','ocr-scan'],['list_my_workflows','workflow'],['inspect_my_workflow','workflow'],['list_my_data_strategies','data-strategy']];
for(const [id,name] of toolIcons) assert(script.includes(`${id}:'shared/icons/${name}'`));
for(const name of new Set([...toolIcons.map(([,name])=>name),'documents','eye-inspection','task-overview','chat-assistant','personal-agents-sprite','agent-avatar-types'])) assert(fs.existsSync(path.join(root,'static/manager/shared/icons',`${name}.png`)),`missing shared icon ${name}.png`);
assert.match(css, /shared\/icons\/agent-avatar-types\.png/);
assert.match(script, /let workIconIndex=0,dialogueIconIndex=0;\s*for\(const \[index,agent\] of visibleAgents\.entries\(\)\)/);
assert.match(script, /const variant=agent\.agent_type==='work'\?3\+\(workIconIndex\+\+%3\):agent\.agent_type==='dialogue'\?dialogueIconIndex\+\+%3:seed%3;/);
assert.match(script, /is_system:true/);
assert.match(script, /agent\?\.is_system/);
for(const [id,detail] of [
  ['system:smart-report',['模板管理中的提示词','各组织的报告数据','优势、劣势']],
  ['system:eagle-eye',['/jxai/apijson/scene/objs/search_cj','时间、区域和指标','查询条件']],
  ['system:labor-site-ocr',['/jxai/apijson/scene/ocr_evaluation/parse','劳务驻点评价表','结构化评价明细']],
]) {
  assert(script.includes(`'${id}':{`),`missing scenario description for ${id}`);
  for(const text of detail) assert(script.includes(text),`missing ${text} for ${id}`);
}
assert.match(script, /function renderAgentScenarioIntroduction\(agent\)/);
assert.match(script, /data-agent-tab/);
assert.match(script, /event\.key==='ArrowRight'\?1:-1/);
assert.match(script, /className='agent-studio-list-meta'/);
assert.match(css, /\.agent-studio-tool-card-tone-1\s*\{\s*--tool-accent:\s*color-mix\(in srgb,var\(--brand\)/);
assert.match(css, /\.agent-studio-tool-copy strong\s*\{[^}]*overflow:\s*hidden;[^}]*white-space:\s*nowrap;[^}]*text-overflow:\s*ellipsis/);
assert.match(script, /title\.dataset\.managerTooltipText\s*=\s*item\.name/);
assert.match(script, /title\.dataset\.managerTooltipFit\s*=/);
assert.doesNotMatch(css, /\.agent-studio-agent-card-system-0\s*\{\s*--system-agent-accent:#/);
assert.doesNotMatch(css, /#shell\[data-theme="midnight"\]\s+\.agent-studio-tool-card-tone-/);
assert.match(css, /\.agent-studio-center-column\s*\{[^}]*overflow-y:auto/s);
assert.match(css, /\.agent-studio-center-column\s*\{[^}]*grid-template-rows:max-content minmax\(300px,1fr\)/s);
assert.match(css, /#view-agent-studio \.agent-studio-test-panel\s*\{[^}]*height:auto;[^}]*max-height:none;[^}]*overflow-y:auto/s);

assert.doesNotMatch(html, /不要在指令中粘贴密码/);
assert.doesNotMatch(html, /agentStudioEngineHint|纯Chat基于相关项目文件上下文生成变更/);
assert.doesNotMatch(script, /agentStudioEngineHint/);

const studioCss=fs.readFileSync('static/manager/agent-studio/agent-studio.css','utf8');
assert.match(studioCss,/\.agent-studio-agent-card:not\(\.agent-studio-agent-card-system\) \{[^}]*border-color:color-mix\(in srgb,var\(--system-agent-accent\) 12%,var\(--line\)\)/,'unselected personal agent cards use a lighter outline');
assert.match(studioCss,/\.agent-studio-agent-card\.active \{[^}]*border-color:color-mix\(in srgb,var\(--system-agent-accent\) 80%,var\(--line\)\)/,'selected agent cards use a deeper outline');
assert.match(studioCss,/#shell\[data-theme="midnight"\] \.agent-studio-agent-card\.active \{[^}]*border-color:color-mix\(in srgb,var\(--system-agent-accent\) 80%,var\(--line\)\)/,'the selected dark-theme outline is also deeper');

const modeRedCss=fs.readFileSync('static/manager/agent-studio/agent-studio.css','utf8');
assert.match(modeRedCss,/\.agent-studio-agent-card\.active \.agent-studio-workbench-open \{[^}]*color:var\(--design-danger,var\(--danger,#b42332\)\)/, 'the selected agent work/dialogue mode button turns red');
console.log('PASS agent_studio_layout_test');
