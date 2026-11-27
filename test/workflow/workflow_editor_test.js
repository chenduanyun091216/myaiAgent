const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/workflow/workflow.js', 'utf8').replace('  bindEvents(); window.loadWorkflows = loadWorkflows;', '  globalThis.editor = { state, fitCanvas, nodeIconMarkup, nodeFields, bindEvents, normalizeDefinition, upstreamNodes, referenceOptions, referenceType, syncReferenceType, parseTypedValue, parseConditionRight, readRunInput, openRunPanel, openPublishedApis, updatePublishedApiSearch, handlePublishedApiAction, handleWorkflowCanvasClick, startPan, movePan, finishPan, handleNodeAction, selectNode, closeInspector, submitPublishWorkflow, defaultDefinition, applyNodeInspector, flushInspector, showWorkflowValidationError, paramReferenceIssues, declaredParamNames, paramIssueMarkup, autoBindNewNode, ensureParamBindings, nodeDefaultName, nextSchemaParamName, prefixedNodeOutputParams, addNode, startMove, moveNode, finishMove, addEdge, deleteSelection, removeNodeReferences, undo, redo, highlightSql, multiSelectField, multiSelectValues, saveWorkflow, selectWorkflow, duplicateWorkflow, renderWorkflowSelect, handleWorkflowAction, hasUnsavedChanges, applyPromptTemplate, workflowFileLinks, workflowResultMarkup, workflowTraceValueMarkup, runDuration, nodeRuntime, statusLabel, updateRunButtons };');
const workflowTemplate = fs.readFileSync('templates/manager/workflow.html', 'utf8');
const workflowCss = fs.readFileSync('static/manager/workflow/workflow.css', 'utf8');
assert.match(source, /if \(data\.run\) \{ renderRun\(data\.run\); return; \}/);
assert.match(source, /await new Promise\(resolve => setTimeout\(resolve, 1000\)\);/);
assert.match(source, /function runDuration\(elapsedMs\)/);
assert.match(source, /\$\('workflowRunStop'\)\?\.addEventListener\('click', cancelRun\)/);
assert.match(source, /停止信号已发出，正在结束当前节点并阻止后续节点/);
assert.match(workflowTemplate, /id="workflowRunStop"/);
assert.match(workflowTemplate, /id="workflowRunSubmit"[^>]*><svg/);
assert.match(workflowTemplate, /id="workflowRunStop"[^>]*><svg/);
assert.match(workflowTemplate, /id="workflowRunSubmit"[^>]*><svg[\s\S]*?<span>运行<\/span>/);
assert.doesNotMatch(workflowTemplate.match(/<button id="workflowRunStop"[^>]*>/)?.[0] || '', /hidden/);
assert.match(workflowCss, /\.workflow-run-actions button \{ flex:1; \}/);
assert.match(workflowCss, /#workflowRunClose \{[^}]*width:40px; height:40px/);
assert.match(source, /function canRunCurrentWorkflow\(\) \{ return Boolean\(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && state\.current\); \}/);
assert.match(source, /region\.inert = !editable; region\.removeAttribute\('data-manager-permission'\)/);
assert.match(source, /if \(canEditCurrentWorkflow\(\) && !\(await saveWorkflow\(\)\)\) return;/);
assert.match(source, /names\.length >= 8/);
assert.match(workflowTemplate, /id="workflowApiSearch"/);
assert.match(workflowTemplate, /id="workflowApiSearchButton"/);
assert.match(source, /allApis\.filter\(item => \`\$\{item\.name \|\| ''\} \$\{location\.origin\}\$\{item\.url \|\| ''\}\`\.toLocaleLowerCase\(\)\.includes\(query\)\)/);
assert(workflowCss.includes('.workflow-api-search input'));
assert(workflowCss.includes('.workflow-api-search button'));
assert.match(source, /workflow-multi-search/);
assert.match(source, /没有匹配项/);
const elements = new Map();
const listeners = {};
const documentListeners = [];
const copied = [];
elements.set('workflowRunResult', { addEventListener: (name, callback) => { listeners.workflowRunResult = callback; } });
const sandbox = { managerUserDisplayName: value => value, copyManagerText: async value => copied.push(value), console, window: {addEventListener() {}, copyManagerText: async value => copied.push(value), renderManagerCodeBlock: (code, language) => `<code data-language="${language}">${code}</code>`, renderManagerMarkdown: content => `<article>${content}</article>`}, extractManagerCodeText: codeNode => Array.from(codeNode.querySelectorAll('.manager-code-line'), line => line.querySelector('.manager-code-text').textContent).join('\n'), setTimeout() {}, location: {origin: 'http://localhost'}, managerCurrentUser: {username: 'owner', is_admin: false}, $, escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;'), document: { addEventListener(name, callback) { documentListeners.push({name, callback}); }, querySelectorAll: () => [], querySelector: () => null } };
function $(id) { return elements.get(id); }
const syntaxSandbox = {window: {}};
vm.createContext(syntaxSandbox);
vm.runInContext(fs.readFileSync('static/manager/shared/syntax-highlight.js', 'utf8'), syntaxSandbox);
sandbox.window.managerSyntaxHighlight = syntaxSandbox.window.managerSyntaxHighlight;
sandbox.window.managerSyntaxHighlightAuto = syntaxSandbox.window.managerSyntaxHighlightAuto;
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const { editor } = sandbox;
assert.equal(editor.state.inspectorClosed, true, 'the inspector starts closed before the first workflow load');
assert.match(workflowTemplate, /<section\b[^>]*id="view-workflow"[^>]*data-inspector="closed"/, 'the initial HTML keeps the inspector closed while its lazy script loads');
editor.bindEvents();
let tests = 0;
function test(name, fn) { fn(); tests++; console.log(`PASS ${name}`); }
test('trial run duration formatting and cancellation statuses are visible', () => {
  assert.equal(editor.runDuration(65000), '1:05');
  assert.equal(editor.nodeRuntime({ elapsed_ms: 1250 }), '1.3 s');
  assert.equal(editor.nodeRuntime({ duration_ms: 8000, elapsed_ms: 12000 }), '8.0 s');
  assert.equal(editor.statusLabel('cancelling'), '正在停止');
  assert.equal(editor.statusLabel('cancelled'), '已停止');
  assert.match(workflowTemplate, /id="workflowRunStop"/);
});
test('run and stop buttons stay visible and reflect the active state', () => {
  const run = { disabled: false, addEventListener() {} };
  const stop = { disabled: false, addEventListener() {} };
  const stopLabel = { textContent: '' };
  elements.set('workflowRunSubmit', run);
  elements.set('workflowRunStop', stop);
  elements.set('workflowRunStopLabel', stopLabel);
  editor.state.runBusy = false;
  editor.state.run = null;
  editor.updateRunButtons();
  assert.equal(run.disabled, false);
  assert.equal(stop.disabled, true);
  editor.state.runBusy = true;
  editor.state.run = { status: 'running' };
  editor.updateRunButtons();
  assert.equal(run.disabled, true);
  assert.equal(stop.disabled, false);
  editor.state.run = { status: 'cancelling' };
  editor.updateRunButtons();
  assert.equal(stop.disabled, true);
  assert.equal(stopLabel.textContent, '正在停止…');
});
test('branch node is not offered in the creation palette', () => {
  assert.doesNotMatch(workflowTemplate, /data-node-type="branch"/);
  assert.match(workflowTemplate, /data-node-type="condition"/);
  assert.match(workflowTemplate, /data-node-type="ocr"/);
});
test('keyboard events without a key do not throw in the workflow shortcut handler', () => {
  elements.set('view-workflow', {classList: {contains: () => true}});
  const handler = documentListeners.findLast(listener => listener.name === 'keydown').callback;
  assert.doesNotThrow(() => handler({key: undefined, code: 'Unidentified', target: {tagName: 'INPUT', isContentEditable: false}, metaKey: true, ctrlKey: false, shiftKey: false, preventDefault() {}}));
  elements.delete('view-workflow');
});
test('node menu opens without selecting the node or opening its inspector', () => {
  editor.state.selectedId = null; editor.state.inspectorClosed = true;
  const menu = { classList: { toggle(name, hidden) { assert.equal(hidden, false); } } };
  sandbox.CSS = {escape: value => value};
  sandbox.document.querySelector = () => menu;
  editor.handleNodeAction({preventDefault() {}, stopPropagation() {}, target: {closest: selector => selector === '[data-node-action]' ? {dataset: {nodeAction: 'toggle-menu'}} : {dataset: {nodeId: 'ocr_1'}}}});
  assert.equal(editor.state.selectedId, null);
  assert.equal(editor.state.inspectorClosed, true);
  sandbox.document.querySelector = () => null;
});
test('deleting a node from its menu keeps the configuration drawer closed', () => {
  for (const closed of [true, false]) {
    editor.state.current = {created_by: 'owner', definition: editor.defaultDefinition()};
    editor.state.selectedId = closed ? null : 'start'; editor.state.selectedEdge = null;
    editor.state.inspectorClosed = closed; editor.state.inspectorDirty = false;
    editor.handleNodeAction({preventDefault() {}, stopPropagation() {}, target: {closest: selector => selector === '[data-node-action]' ? {dataset: {nodeAction: 'delete'}} : {dataset: {nodeId: 'llm'}}}});
    assert.equal(editor.state.current.definition.nodes.some(node => node.id === 'llm'), false);
    assert.equal(editor.state.inspectorClosed, true);
    assert.equal(editor.state.selectedId, null);
  }
});
test('node click opens the inspector without bubbling into the blank-area closer', () => {
  const nodeClicks = []; let viewClick;
  elements.set('workflowNodes', {addEventListener(name, callback) { if (name === 'click') nodeClicks.push(callback); }});
  elements.set('view-workflow', {dataset: {}, addEventListener(name, callback) { if (name === 'click') viewClick = callback; }});
  editor.bindEvents();
  editor.state.current = {definition: editor.defaultDefinition()};
  editor.state.selectedId = null; editor.state.selectedEdge = null;
  editor.state.inspectorClosed = true; editor.state.inspectorDirty = false;
  const card = {dataset: {nodeId: 'start'}};
  let stopped = false;
  const event = {stopPropagation() { stopped = true; }, target: {closest(selector) { return selector === '.workflow-node-card' ? card : null; }}};
  nodeClicks.at(-1)(event);
  if (!stopped) viewClick(event);
  assert.equal(editor.state.inspectorClosed, false);
  assert.equal(editor.state.selectedId, 'start');
  assert.equal(stopped, true);
  nodeClicks.at(-1)(event);
  assert.equal(editor.state.inspectorClosed, true);
  elements.delete('workflowNodes'); elements.delete('view-workflow');
});
test('configuration drawer has opaque backgrounds in light and dark themes', () => {
  const css = fs.readFileSync('static/manager/workflow/workflow.css', 'utf8');
  assert.match(css, /#view-workflow \.workflow-right-panel \{[^}]*background:#fff;/);
  assert.match(css, /#shell\[data-theme="midnight"\] #view-workflow \.workflow-right-panel \{ background:#162238; \}/);
});
test('long workflow node summaries clamp to eight lines with ellipsis', () => {
  const css = fs.readFileSync('static/manager/workflow/workflow.css', 'utf8');
  assert.match(css, /\.workflow-node-card \.workflow-node-body \{ display:-webkit-box; max-height:112px; overflow:hidden; -webkit-box-orient:vertical; -webkit-line-clamp:8;/);
});
test('canvas icons reuse palette SVG markup including the legacy branch icon', () => {
  const svg = '<svg viewBox="0 0 24 24"><path d="M0 0"/></svg>';
  const selectors = [];
  sandbox.document.querySelector = selector => { selectors.push(selector); return {outerHTML: svg}; };
  assert.equal(editor.nodeIconMarkup('ocr'), svg);
  assert.equal(editor.nodeIconMarkup('branch'), svg);
  assert.ok(selectors[1].includes('data-node-type="condition"'));
  sandbox.document.querySelector = () => null;
});
test('database inspector lists only the sources authorized for its operation', () => {
  editor.state.databaseSources = {read: [{id: 'read-a', name: 'Read A'}], write: [{id: 'write-b', name: 'Write B'}]};
  const fields = config => editor.nodeFields({id: 'db', name: 'Database', type: 'database', config});
  const query = fields({data_source_id: 'read-a', sql: 'SELECT 1', params: []});
  assert.match(query, /value="query" selected/);
  assert.match(query, /value="read-a" selected>Read A/);
  assert.doesNotMatch(query, /Write B|nodeProcedure/);
  const write = fields({operation: 'update', data_source_id: 'write-b', params: [1]});
  assert.match(write, /value="write-b" selected>Write B/);
  assert.match(write, /试跑也会写入所选库/);
  assert.doesNotMatch(write, /Read A/);
});
test('HTTP inspector exposes multipart form fields and file references', () => {
  const fields = editor.nodeFields({id: 'request', name: 'Request', type: 'http', config: {body_type: 'multipart', body: {fields: {}, files: {}}}});
  assert.match(fields, /id="nodeHttpBodyType"/);
  assert.match(fields, /id="nodeHttpBodyError" class="workflow-field-error"/);
  assert.match(fields, /value="multipart" selected>multipart\/form-data/);
  assert.match(fields, /input\.files/);
  assert.match(source, /cfg\.body_type = fieldValue\('nodeHttpBodyType', 'json'\)/);
  assert.match(source, /选择上游输出或开始参数，插入到光标位置。/);
  assert.match(workflowCss, /\.workflow-insert-variable-hint \{ display:block;/);
});
test('workflow validation appears under its field instead of the inspector footer', () => {
  let message = '';
  const inline = {id: 'nodeHttpBodyError', textContent: ''};
  const field = {querySelector: () => inline};
  const input = {closest: () => field, setAttribute() {}};
  elements.set('nodeHttpBody', input);
  elements.set('workflowInspectorError', {set textContent(value) { message = value; }, get textContent() { return message; }});
  editor.showWorkflowValidationError({fieldId: 'nodeHttpBody', message: 'JSON格式错误'});
  assert.equal(inline.textContent, 'JSON格式错误');
  assert.equal(message, '');
  const httpFields = editor.nodeFields({id: 'request', name: 'Request', type: 'http', config: {body: '{'}});
  assert.match(httpFields, /id="nodeHttpBody"[^>]*>[\s\S]*?<small id="nodeHttpBodyError" class="workflow-field-error" data-workflow-field-error role="alert"><\/small>/);
  elements.delete('nodeHttpBody'); elements.delete('workflowInspectorError');
});
test('OCR inspector offers basic recognition and identifies retired modes on old drafts', () => {
  const fields = config => editor.nodeFields({id: 'ocr', name: 'OCR', type: 'ocr', config});
  assert.match(fields({file: '{{ params.input }}'}), /图片或文档输入/);
  assert.doesNotMatch(fields({mode: 'text'}), /nodeOCRMode|nodeConvertOcr/);
  for (const mode of ['structured', 'auto']) {
    assert.match(fields({mode}), /修改下游输出引用/);
    assert.match(fields({mode}), /id="nodeConvertOcr"/);
  }
});
test('workflow OCR debug input accepts multiple image or PDF files', () => {
  assert.match(source, /type="file" multiple/);
  const files = [{name: 'one.png'}, {name: 'scan.pdf'}];
  elements.set('workflowRunUseJson', {checked: false});
  elements.set('workflowRunForm', {querySelectorAll: () => [{
    type: 'file', files, required: true, dataset: {runInput: 'documents', runType: 'File'},
  }]});
  const result = editor.readRunInput();
  assert.equal(result.files.map(item => item.file.name).join(','), 'one.png,scan.pdf');
  assert.equal(result.files.map(item => item.name).join(','), 'documents,documents');
});
test('workflow OCR node is documented for mixed-content files', () => {
  assert.match(source, /图片、PDF、Word、PPT、Excel、文本及最多 20 个文件/);
  assert.doesNotMatch(workflowTemplate, /通用表格结构提取/);
});
test('workflow result renders JSON as pretty-printed highlighted JSON', () => {
  const markup = editor.workflowResultMarkup('{"answer":42,"ok":true}');
  assert.match(markup, /workflow-result-json/);
  assert.match(markup, /data-language="json"/);
  assert.ok(markup.includes('{\n  "answer": 42,\n  "ok": true\n}'));
  assert.match(editor.workflowResultMarkup({ answer: 42 }), /\{\n  "answer": 42\n\}/);
});
test('workflow node trace values auto-highlight JSON, Python and SQL while keeping prose plain', () => {
  assert.match(editor.workflowTraceValueMarkup({ answer: 42 }), /syntax-token-property/);
  assert.match(editor.workflowTraceValueMarkup('def main(value):\n    return value'), /syntax-token-keyword/);
  assert.match(editor.workflowTraceValueMarkup('SELECT count(*) FROM users'), /syntax-token-keyword/);
  assert.equal(editor.workflowTraceValueMarkup('ordinary text'), '<pre>ordinary text</pre>');
  assert.equal(editor.workflowTraceValueMarkup(null, '暂无输出'), '<pre>暂无输出</pre>');
});
test('workflow result renders non-JSON strings as Markdown', () => {
  const markup = editor.workflowResultMarkup('# Result\n\n**finished**');
  assert.match(markup, /workflow-result-markdown/);
  assert.ok(markup.includes('<article># Result\n\n**finished**</article>'));
});
const workflowCopyCheck = (async () => {
  const lines = ['const value = 1;', '  return value;'];
  const codeNode = { querySelectorAll: () => lines.map((text, index) => ({ querySelector: selector => selector === '.manager-code-text' ? { textContent: text } : null, number: index + 1 })) };
  const button = { closest: selector => selector === '.chat-code-block' ? { querySelector: () => codeNode } : null, textContent: '复制' };
  await listeners.workflowRunResult({ target: { closest: selector => selector === '.chat-code-copy' ? button : null } });
  assert.deepEqual(copied, ['const value = 1;\n  return value;']);
  console.log('PASS workflow result code copy keeps indentation and line breaks without line numbers');
})();
test('workflow document Object value renders its Markdown content instead of JSON metadata', () => {
  const markup = editor.workflowResultMarkup({ kind: 'generated_file', format: 'markdown', filename: 'report.md', content: '# Report\n\n**ready**' });
  assert.match(markup, /workflow-result-markdown/);
  assert.ok(markup.includes('<article># Report\n\n**ready**</article>'));
  assert.ok(!markup.includes('"kind"'));
  assert.ok(editor.workflowResultMarkup({ report: { kind: 'generated_file', format: 'markdown', content: '# Nested' } }).includes('<article># Nested</article>'));
});
test('legacy templates migrate without changing Python code or literal prose', () => {
  const old = { nodes: [ { id: 's', type: 'start', config: { input_params: [{ name: 'question', type: 'text' }] } }, { id: 'llm', type: 'llm', config: { prompt: '用户说 {{ input.question }}，此前 {{ nodes.a.value }}' } }, { id: 'code', type: 'python', config: { code: 'output = input_data["input"]' } } ], edges: [] };
  const migrated = editor.normalizeDefinition(old);
  assert.equal(migrated.nodes[1].config.prompt, '用户说 {{ params.question }}，此前 {{ params.value }}');
  assert.equal(migrated.nodes[1].config.inputs[0].source, '{{ nodes.s.question }}');
  assert.equal(migrated.nodes[2].config.code, old.nodes[2].config.code);
  assert.equal(old.nodes[1].config.inputs, undefined);
  assert.equal(JSON.stringify(editor.normalizeDefinition(migrated)), JSON.stringify(migrated));
});
test('variable picker includes node names and output types and excludes siblings/downstream nodes', () => {
  editor.state.current = { definition: { nodes: [{ id:'s', type:'start', name:'输入源', config:{ input_params:[{name:'question',type:'text'}] } }, { id:'a', type:'llm', name:'自定义模型', config:{ output_params:[{name:'output',type:'Any'}] } }, {id:'b',type:'python',name:'B',config:{}}, {id:'end',type:'end',name:'结束',config:{}}], edges:[{source:'s',target:'a'},{source:'s',target:'b'},{source:'a',target:'end'}] } };
  assert.equal(JSON.stringify(editor.upstreamNodes('a').map(node => node.id)), '["s"]');
  const html = editor.referenceOptions('a');
  assert.ok(html.includes('输入源 question text')); assert.ok(html.includes('nodes.s.question')); assert.ok(!html.includes('nodes.b.')); assert.ok(!html.includes('nodes.end.'));
  const downstream = editor.referenceOptions('end');
  assert.ok(downstream.includes('自定义模型 output Any'));
  editor.state.current.definition.nodes[1].name = '已重命名模型';
  assert.ok(editor.referenceOptions('end').includes('已重命名模型 output Any'));
});
test('canvas metadata follows the selected workflow and hides without a selection', () => {
  assert.match(workflowTemplate, /id="workflowCanvasMeta"/);
  assert.match(workflowTemplate, /id="workflowCanvasName"/);
  assert.match(workflowTemplate, /workflow-canvas-topline[\s\S]*workflow-canvas-hint[\s\S]*workflowCanvasMeta/);
  assert.match(workflowCss, /\.workflow-viewport > \.workflow-canvas-topline \{[^}]*display:flex/);
  assert.match(workflowCss, /\.workflow-canvas-topline > \.workflow-canvas-meta \{[^}]*flex-direction:row;[^}]*white-space:nowrap/);
  assert.match(workflowCss, /\.workflow-canvas-topline > \.workflow-canvas-meta \{[^}]*flex:0 1 auto/);
  assert.match(workflowCss, /\.workflow-canvas-topline > \.workflow-canvas-meta \{[^}]*transform:translateY\(-2px\)/);
  assert.match(workflowCss, /\.workflow-canvas-topline > \.workflow-canvas-meta\[hidden\] \{ display:none; \}/);
  const metadata = {hidden: true, title: ''};
  const name = {textContent: ''}; const id = {textContent: ''};
  const creator = {textContent: ''}; const description = {textContent: '', hidden: true, title: ''};
  elements.set('workflowCanvasMeta', metadata); elements.set('workflowCanvasName', name);
  elements.set('workflowCanvasId', id); elements.set('workflowCanvasCreator', creator);
  elements.set('workflowCanvasDescription', description); elements.set('workflowSelect', {innerHTML: ''});
  editor.state.current = {id: 17, name: '审批流', created_by: 'alice', description: '自动处理审批请求'};
  editor.state.items = [{id: 17, name: '审批流', created_by: 'alice'}];
  editor.renderWorkflowSelect();
  assert.equal(metadata.hidden, false);
  assert.equal(name.textContent, '审批流');
  assert.equal(id.textContent, 'ID 17');
  assert.equal(creator.textContent, '创建人 · alice');
  assert.equal(description.textContent, '自动处理审批请求');
  assert.equal(description.hidden, false);
  assert.match(metadata.title, /alice/);
  editor.state.current = {id: null, name: '本地草稿', description: ''}; editor.state.items = [];
  editor.renderWorkflowSelect();
  assert.equal(id.textContent, '本地草稿');
  assert.equal(creator.textContent, '创建人 · 当前用户');
  assert.equal(description.hidden, true);
  editor.state.current = null;
  editor.renderWorkflowSelect();
  assert.equal(metadata.hidden, true);
  elements.delete('workflowCanvasMeta'); elements.delete('workflowCanvasName'); elements.delete('workflowCanvasId');
  elements.delete('workflowCanvasCreator'); elements.delete('workflowCanvasDescription'); elements.delete('workflowSelect');
});
test('referenced input and output parameter types follow the selected upstream output', () => {
  editor.state.current = { definition: { nodes: [
    { id: 'start', type: 'start', config: { input_params: [{ name: 'question', type: 'text' }] } },
    { id: 'db', type: 'database', config: { output_params: [{ name: 'rows', type: 'Array' }] } },
  ], edges: [] } };
  assert.equal(editor.referenceType('{{ nodes.start.question }}'), 'String');
  assert.equal(editor.referenceType('{{ nodes.db.rows }}'), 'Array');
  assert.equal(editor.referenceType('{{ nodes.db.missing }}'), '');
  assert.equal(editor.referenceType('{{ params.question }}'), '');
  const typeField = { value: 'Any', options: [{ value: 'Any' }, { value: 'Array' }, { value: 'String' }] };
  const row = { querySelector: selector => selector.includes('type') ? typeField : null };
  assert.equal(editor.syncReferenceType(row, '{{ nodes.db.rows }}'), 'Array');
  assert.equal(typeField.value, 'Array');
  assert.equal(editor.syncReferenceType(row, '{{ nodes.start.question }}'), 'String');
  assert.equal(typeField.value, 'String');
});
test('fit canvas uses rendered card dimensions and can fit long workflows below 50 percent', () => {
  editor.state.current = {definition: {nodes: [
    {id: 'left', position: {x: -100, y: 30}}, {id: 'right', position: {x: 2900, y: 30}},
  ], edges: []}};
  editor.state.inspectorClosed = true;
  elements.set('workflowViewport', {clientWidth: 600, clientHeight: 400, getBoundingClientRect: () => ({width: 594, height: 396})});
  const originalQuery = sandbox.document.querySelectorAll;
  sandbox.document.querySelectorAll = () => [
    {dataset: {nodeId: 'left'}, offsetWidth: 300, offsetHeight: 160},
    {dataset: {nodeId: 'right'}, offsetWidth: 420, offsetHeight: 200},
  ];
  editor.fitCanvas();
  assert.ok(editor.state.zoom < 0.5);
  assert.ok(-100 * editor.state.zoom + editor.state.panX >= 29);
  assert.ok(3320 * editor.state.zoom + editor.state.panX <= 571);
  assert.ok(Math.abs(((-100 + 3320) / 2) * editor.state.zoom + editor.state.panX - 300) < 0.001, 'node bounds are horizontally centered despite the entry scale animation');
  assert.ok(Math.abs(((30 + 230) / 2) * editor.state.zoom + editor.state.panY - 200) < 0.001, 'node bounds are vertically centered in the actual viewport');
  sandbox.document.querySelectorAll = originalQuery; elements.delete('workflowViewport');
});
test('typed constants preserve zero, false, arrays, objects and plain strings', () => {
  assert.equal(editor.parseTypedValue('false', 'Boolean', 'flag'), false);
  assert.equal(editor.parseTypedValue('0', 'Integer', 'count'), 0);
  assert.equal(editor.parseTypedValue('001', 'String', 'code'), '001');
  assert.equal(JSON.stringify(editor.parseTypedValue('[1,2]', 'Array', 'items')), '[1,2]');
  assert.throws(() => editor.parseTypedValue('"false"', 'Boolean', 'flag'));
  assert.throws(() => editor.parseTypedValue('1.5', 'Integer', 'count'));
});
test('condition right values follow the referenced left value type', () => {
  const stringConfig = {
    inputs: [{name: 'condition_input', type: 'String', mode: 'reference', source: '{{ nodes.start.user_input }}'}],
    left: '{{ params.condition_input }}',
  };
  const definition = {nodes: [{id: 'start', type: 'start', config: {input_params: [{name: 'user_input', type: 'text'}]}}]};
  assert.equal(editor.parseConditionRight('1', stringConfig, definition), '1');
  assert.equal(editor.parseConditionRight('1', {inputs: [{name: 'count', type: 'Integer'}], left: '{{ params.count }}'}, definition), 1);
  assert.equal(editor.parseConditionRight('true', {inputs: [{name: 'flag', type: 'Boolean'}], left: '{{ params.flag }}'}, definition), true);
});
test('normalization preserves string comparison literals from older condition configs', () => {
  const graph = {nodes: [
    {id: 'start', type: 'start', config: {input_params: [{name: 'user_input', type: 'text'}]}},
    {id: 'condition', type: 'condition', config: {
      inputs: [{name: 'condition_input', type: 'String', mode: 'reference', source: '{{ nodes.start.user_input }}'}],
      left: '{{ params.condition_input }}', operator: 'equals', right: 1,
    }},
    {id: 'end', type: 'end', config: {}},
  ], edges: [{source: 'start', target: 'condition'}, {source: 'condition', target: 'end', when: 'true'}]};
  const normalized = editor.normalizeDefinition(graph);
  assert.equal(normalized.nodes[1].config.right, '1');
  assert.equal(graph.nodes[1].config.right, 1);
});
test('editing start parameters preserves Integer and Array<String> declarations', () => {
  const html = editor.nodeFields({id: 'start', type: 'start', name: '开始', config: {input_params: [
    {name: 'count', type: 'Integer'}, {name: 'tags', type: 'Array<String>'}, {name: 'anything', type: 'Any'},
  ]}});
  assert.match(html, /value="Integer" selected/);
  assert.match(html, /value="Array&lt;String>" selected/);
  assert.match(html, /value="Any" selected/);
});
test('normalization does not silently rewrite saved parameter types', () => {
  const graph = {nodes: [
    {id: 'start', type: 'start', config: {input_params: [{name: 'data', type: 'Object'}]}},
    {id: 'end', type: 'end', config: {inputs: [{name: 'data', type: 'String', source: '{{ nodes.start.data }}'}], output_params: [{name: 'answer', type: 'String', source: '{{ params.data }}'}]}},
  ], edges: [{source: 'start', target: 'end'}]};
  const result = editor.normalizeDefinition(graph);
  assert.equal(result.nodes[1].config.inputs[0].type, 'String');
  assert.equal(result.nodes[1].config.output_params[0].type, 'String');
  assert.equal(graph.nodes[1].config.inputs[0].type, 'String');
});
test('debug form sends the declared names and does not drop false or zero', () => {
  elements.set('workflowRunUseJson', {checked:false});
  elements.set('workflowRunForm', {classList:{remove(){}},dataset:{},querySelectorAll: () => [
    {dataset:{runInput:'question',runType:'text'},value:' 你好 ',required:true},
    {dataset:{runInput:'count',runType:'number'},value:'0',required:true},
    {dataset:{runInput:'enabled',runType:'boolean'},value:'false',required:true},
    {dataset:{runInput:'optional',runType:'text'},value:'',required:false},
  ]});
  assert.equal(JSON.stringify(editor.readRunInput().input), '{"question":" 你好 ","count":0,"enabled":false}');
});
test('undeclared params.x references are detected like the backend validator', () => {
  const node = { id: 'end', type: 'end', name: '结束', config: {
    inputs: [{ name: 'rows', type: 'Any', mode: 'reference', source: '{{ nodes.db.rows }}' }],
    template: '{"rows":"{{ params.rows }}","count":"{{ params.row_count }}"}',
  } };
  const issues = editor.paramReferenceIssues(node);
  assert.equal(JSON.stringify(issues), '[{"field":"template","path":"params.row_count","name":"row_count"}]');
  // 结束节点的输出参数名也算已声明（与后端 binding_names 一致），补上后不再报。
  node.config.output_params = [{ name: 'row_count', type: 'Integer', source: '{{ result.row_count }}' }];
  assert.equal(editor.paramReferenceIssues(node).length, 0);
  // 输入名声明后可通过；code 内容与上游引用不参与检查。
  node.config.template = '{"count":"{{ params.row_count }}","q":"{{ nodes.db.rows }}"}';
  node.config.code = 'x = "{{ params.whatever }}"';
  assert.equal(editor.paramReferenceIssues(node).length, 0);
  node.config.inputs.push({ name: 'row_count', type: 'Any', mode: 'reference', source: '{{ nodes.db.row_count }}' });
  assert.equal(editor.declaredParamNames(node).has('row_count'), true);
  const markup = editor.paramIssueMarkup({ id: 'end', type: 'end', name: '结束', config: { template: '{"count":"{{ params.row_count }}"}' } });
  assert.ok(markup.includes('workflow-param-warning'));
  assert.ok(markup.includes('data-param-fix="row_count"'));
  assert.equal(editor.paramIssueMarkup(node), '');
});
test('new untouched nodes bind the connected upstream output automatically', () => {
  const source = { id: 'python', type: 'python', name: 'Python', config: { output_params: [{ name: 'answer', type: 'String' }] } };
  const target = { id: 'llm_1', type: 'llm', name: '大模型', config: { prompt: '请处理 {{ params.llm_input }}' } };
  editor.state.current = { definition: { nodes: [source, target], edges: [] } };
  editor.state.newNodeIds.clear(); editor.state.nodeParamTouched.clear(); editor.state.newNodeIds.add(target.id);
  assert.equal(editor.autoBindNewNode(target, source), true);
  assert.equal(JSON.stringify(target.config.inputs), JSON.stringify([{ name: 'llm_input', type: 'String', mode: 'reference', source: '{{ nodes.python.answer }}' }]));
  assert.equal(target.config.prompt, '{{ params.llm_input }}');
});
test('manual parameter edits and existing nodes are never overwritten by a later connection', () => {
  const source = { id: 'start', type: 'start', name: '开始', config: { input_params: [{ name: 'question', type: 'text' }] } };
  const target = { id: 'code', type: 'python', name: 'Python', config: { inputs: [{ name: 'custom', type: 'String', mode: 'constant', value: 'keep' }] } };
  editor.state.current = { definition: { nodes: [source, target], edges: [] } };
  editor.state.newNodeIds.clear(); editor.state.nodeParamTouched.clear(); editor.state.newNodeIds.add(target.id); editor.state.nodeParamTouched.add(target.id);
  assert.equal(editor.autoBindNewNode(target, source), false);
  assert.equal(target.config.inputs[0].name, 'custom');
  editor.state.nodeParamTouched.clear(); editor.state.newNodeIds.clear();
  assert.equal(editor.autoBindNewNode(target, source), false);
  assert.equal(target.config.inputs[0].name, 'custom');
});
test('automatic binding gives new node inputs type-specific names', () => {
  const source = { id: 'source', type: 'python', name: 'Python', config: { output_params: [{ name: 'text', type: 'String' }] } };
  const fields = { parse_file: 'file', ocr: 'file', rag: 'query', document: 'content', condition: 'left', branch: 'route' };
  editor.state.current = { definition: { nodes: [source], edges: [] } };
  editor.state.nodeParamTouched.clear();
  Object.entries(fields).forEach(([type, field]) => {
    const target = { id: `${type}_1`, type, name: editor.nodeDefaultName(type), config: {} };
    editor.state.newNodeIds.clear(); editor.state.newNodeIds.add(target.id);
    assert.equal(editor.autoBindNewNode(target, source), true);
    assert.equal(target.config[field], `{{ params.${type}_input }}`);
    assert.equal(target.config.inputs[0].source, '{{ nodes.source.text }}');
    assert.equal(target.config.inputs[0].type, 'String');
  });
});
test('every newly added node has declared params before it is connected', () => {
  editor.state.outputCatalog = {
    llm: [{name: 'output', type: 'String'}, {name: 'content', type: 'String'}],
    parse_file: [{name: 'text', type: 'String'}],
    ocr: [{name: 'text', type: 'String'}, {name: 'lines', type: 'Array'}, {name: 'count', type: 'Integer'}],
    python: [{name: 'output', type: 'Any'}, {name: 'stdout', type: 'String'}],
  };
  ['llm', 'parse_file', 'ocr', 'python', 'database', 'rag', 'http', 'document', 'condition', 'branch'].forEach(type => {
    editor.state.current = { definition: editor.defaultDefinition() }; editor.state.selectedId = 'start'; editor.state.selectedEdge = null;
    editor.state.inspectorDirty = false; editor.state.inspectorClosed = false; editor.addNode(type);
    assert.equal(editor.state.inspectorClosed, true);
    assert.equal(editor.state.selectedId, null);
    const node = editor.state.current.definition.nodes.at(-1);
    assert.equal(editor.paramReferenceIssues(node).length, 0, `${type} has an undeclared params reference`);
    if (node.config.inputs?.length) assert.equal(node.config.inputs[0].name, `${type}_input`);
    if (node.config.output_params?.length) assert.ok(node.config.output_params.every(item => item.name.startsWith(`${type}_`)));
    if (type === 'ocr') {
      assert.equal(node.config.mode, 'text');
      assert.deepEqual(node.config.output_params.map(item => item.name), ['ocr_text', 'ocr_lines', 'ocr_count']);
    }
  });
});
test('connecting an existing node and the end node creates default references', () => {
  const source = { id: 'source', type: 'python', name: 'Python', config: { output_params: [{ name: 'answer', type: 'String' }] } };
  const target = { id: 'target', type: 'llm', name: '大模型', config: { inputs: [{ name: 'input', type: 'Any', mode: 'constant', value: '' }], prompt: '{{ params.input }}' } };
  const end = { id: 'end', type: 'end', name: '结束', config: { inputs: [{ name: 'input', type: 'Any', mode: 'constant', value: '' }], output_params: [{ name: 'output', type: 'Any', source: '' }] } };
  editor.state.current = { definition: { nodes: [source, target, end], edges: [] } };
  editor.state.newNodeIds.clear(); editor.state.nodeParamTouched.clear();
  assert.equal(editor.autoBindNewNode(target, source), true);
  assert.equal(target.config.inputs[0].source, '{{ nodes.source.answer }}');
  assert.equal(target.config.inputs[0].name, 'llm_input');
  assert.equal(editor.autoBindNewNode(end, target), true);
  assert.equal(end.config.inputs[0].name, 'end_input');
  assert.equal(end.config.inputs[0].source, '{{ nodes.target.output }}');
  assert.equal(end.config.output_params[0].name, 'end_output');
  assert.equal(end.config.output_params[0].source, '{{ nodes.target.output }}');
});
test('connecting a manually named reference synchronizes its type without replacing the binding', () => {
  const source = {id: 'start', type: 'start', config: {input_params: [{name: 'data', type: 'Object'}]}};
  const target = {id: 'target', type: 'python', config: {inputs: [{name: 'custom_name', type: 'String', source: '{{ nodes.start.data }}'}]}};
  editor.state.current = {definition: {nodes: [source, target], edges: []}};
  assert.equal(editor.addEdge('start', 'target'), true);
  assert.equal(target.config.inputs[0].type, 'Object');
  assert.equal(target.config.inputs[0].name, 'custom_name');
});
test('adding a second upstream does not silently replace an already connected input', () => {
  const first = {id: 'first', type: 'python', config: {output_params: [{name: 'data', type: 'Object'}]}};
  const second = {id: 'second', type: 'python', config: {output_params: [{name: 'data', type: 'String'}]}};
  const target = {id: 'target', type: 'llm', config: {inputs: [{name: 'llm_input', type: 'Object', source: '{{ nodes.first.data }}'}]}};
  editor.state.current = {definition: {nodes: [first, second, target], edges: [{source: 'first', target: 'target'}, {source: 'second', target: 'target'}]}};
  editor.state.nodeParamTouched.clear();
  assert.equal(editor.autoBindNewNode(target, second), false);
  assert.equal(target.config.inputs[0].source, '{{ nodes.first.data }}');
});
test('node deletion animates a disposable copy without delaying data cleanup', () => {
  const node = {id: 'animated', type: 'python', config: {}};
  editor.state.current = {definition: {nodes: [node], edges: []}};
  editor.state.selectedId = node.id; editor.state.selectedEdge = null;
  const ghost = {style: {}, setAttribute() {}, removeAttribute() {}, remove() {this.removed = true;}};
  const card = {animate() {}, offsetWidth:270, offsetHeight:100, getBoundingClientRect:()=>({left:25,top:30,width:135,height:50}), cloneNode:()=>ghost};
  sandbox.document.querySelector = () => card;
  sandbox.document.body = {append(copy) {assert.equal(copy,ghost);}};
  sandbox.window.matchMedia = () => ({matches:false});
  let animated = false;
  sandbox.animateManagerCardDelete = (copy, options) => {assert.equal(options.collapse,false);assert.equal(copy,ghost);animated=true;return {finally(cleanup){cleanup();}};};
  editor.deleteSelection();
  assert.equal(animated,true);
  assert.equal(ghost.style.transform,'scale(0.5)');
  assert.equal(ghost.removed,true);
  assert.equal(editor.state.current.definition.nodes.length,0);
  editor.undo();
  assert.equal(editor.state.current.definition.nodes[0].id,node.id);
  sandbox.document.querySelector = () => null;
});
test('deleting a node removes its bindings and dependent params references', () => {
  const deleted = { id: 'deleted', type: 'python', name: '待删除', config: { output_params: [{ name: 'output', type: 'String' }] } };
  const target = { id: 'target', type: 'condition', name: '条件', config: {
    inputs: [{ name: 'input', type: 'Any', mode: 'reference', source: '{{ nodes.deleted.output }}' }],
    left: '{{ params.input }}', right: '{{ nodes.deleted.output }}',
  } };
  editor.state.current = { definition: { nodes: [deleted, target], edges: [{ source: 'deleted', target: 'target' }] } };
  editor.state.selectedId = 'deleted'; editor.state.selectedEdge = null; editor.state.inspectorDirty = false;
  editor.deleteSelection();
  assert.equal(editor.state.current.definition.nodes.some(node => node.id === 'deleted'), false);
  assert.equal(editor.state.current.definition.nodes[0].config.inputs.length, 0);
  assert.equal(editor.state.current.definition.nodes[0].config.left, '');
  assert.equal(editor.state.current.definition.nodes[0].config.right, '');
  assert.equal(JSON.stringify(editor.state.current.definition).includes('nodes.deleted'), false);
});
test('new workflow and node defaults use their type names', () => {
  editor.state.outputCatalog = {llm: [{name: 'output', type: 'String'}, {name: 'content', type: 'String'}]};
  const definition = editor.defaultDefinition();
  assert.equal(JSON.stringify(definition.nodes.map(node => node.name)), JSON.stringify(['开始', '大模型', '结束']));
  assert.equal(definition.nodes[0].config.input_params[0].name, 'user_input');
  assert.equal(definition.nodes[1].config.inputs[0].name, 'llm_input');
  assert.equal(definition.nodes[1].config.inputs[0].source, '{{ nodes.start.user_input }}');
  assert.deepEqual(definition.nodes[1].config.output_params.map(item => item.name), ['llm_output', 'llm_content']);
  assert.equal(definition.nodes[2].config.inputs[0].name, 'end_input');
  assert.equal(definition.nodes[2].config.output_params[0].name, 'end_output');
  ['start', 'end', 'llm', 'parse_file', 'ocr', 'python', 'database', 'rag', 'http', 'document', 'condition', 'branch'].forEach(type => assert.equal(editor.nodeDefaultName(type), ({ start: '开始', end: '结束', llm: '大模型', parse_file: '解析文档', ocr: 'OCR识别', python: 'Python', database: '数据库操作', rag: '知识库检索', http: '请求API', document: '生成文件', condition: '条件分支', branch: '分支' })[type]));
});
test('new parameter names use user and node prefixes without generic input/output', () => {
  assert.equal(editor.nextSchemaParamName('input', ['user_input']), 'user_input1');
  assert.equal(editor.nextSchemaParamName('input', ['user_input', 'user_input1']), 'user_input2');
  assert.equal(editor.nextSchemaParamName('binding', ['ocr_input'], 'ocr'), 'ocr_input1');
  assert.equal(editor.nextSchemaParamName('node-output', ['ocr_text'], 'ocr'), 'ocr_output');
  const ocr = editor.prefixedNodeOutputParams('ocr', [
    {name: 'text', type: 'String'}, {name: 'lines', type: 'Array'}, {name: 'count', type: 'Integer'},
  ]);
  assert.deepEqual(ocr.map(item => item.name), ['ocr_text', 'ocr_lines', 'ocr_count']);
  assert.deepEqual(ocr.map(item => item.source), ['{{ result.text }}', '{{ result.lines }}', '{{ result.count }}']);
});
test('clicking a palette card flies a copy to the rendered node and cleans it up', () => {
  editor.state.current = { definition: editor.defaultDefinition() };
  editor.state.inspectorClosed = true;
  editor.state.panX = 0; editor.state.panY = 0; editor.state.zoom = 1;
  const animations = [];
  const animate = (frames, options) => {
    const animation = { frames, options, cancel() { this.oncancel?.(); } };
    animations.push(animation);
    return animation;
  };
  const ghost = { style: {}, removeAttribute() {}, setAttribute() {}, animate, remove() { this.removed = true; } };
  const rect = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
  const card = { getBoundingClientRect: () => rect(500, 220, 270, 200), offsetWidth: 270, offsetHeight: 200, cloneNode: () => ghost, animate };
  const button = { getBoundingClientRect: () => rect(70, 170, 200, 42) };
  const previousQuery = sandbox.document.querySelector;
  sandbox.document.querySelector = () => card;
  sandbox.window.matchMedia = () => ({ matches: false });
  elements.set('view-workflow', { dataset: {}, append(child) { assert.equal(child, ghost); } });
  elements.set('workflowViewport', { getBoundingClientRect: () => rect(280, 100, 800, 600) });
  try {
    editor.addNode('rag', null, button);
    assert.equal(animations.length, 2);
    assert.match(animations[1].frames[0].transform, /scale\(0\.21\)/);
    assert.equal(animations[1].frames[1].transform, 'translate(0px, 0px) scale(1)');
    assert.equal(ghost.inert, true);
    animations[1].onfinish();
    assert.equal(ghost.removed, true);
    assert.equal(editor.state.current.definition.nodes.at(-1).type, 'rag');
    sandbox.window.matchMedia = () => ({ matches: true });
    editor.addNode('python', null, button);
    editor.addNode('python', { x: 10, y: 20 });
    assert.equal(animations.length, 2);
  } finally {
    elements.delete('view-workflow');
    elements.delete('workflowViewport');
    sandbox.document.querySelector = previousQuery;
    delete sandbox.window.matchMedia;
  }
});
test('adding nodes preserves existing nodes, connections and canvas transform', () => {
  ['start', 'llm', 'end', null].forEach(selectedId => {
    ['llm', 'parse_file', 'ocr', 'python', 'database', 'rag', 'http', 'document', 'condition', 'branch'].forEach(type => {
      [null, { x: 420, y: 240 }].forEach(position => {
        const definition = editor.defaultDefinition();
        editor.state.current = { definition };
        editor.state.selectedId = selectedId; editor.state.selectedEdge = null;
        editor.state.inspectorDirty = false; editor.state.history = []; editor.state.future = [];
        editor.state.zoom = 0.8; editor.state.panX = 45; editor.state.panY = -20;
        const originalNodes = JSON.stringify(definition.nodes); const originalEdges = JSON.stringify(definition.edges);
        editor.addNode(type, position);
        const added = definition.nodes.at(-1);
        assert.equal(definition.nodes.length, 4);
        assert.equal(JSON.stringify(definition.nodes.slice(0, -1)), originalNodes);
        assert.equal(JSON.stringify(definition.edges), originalEdges);
        assert.ok(!definition.edges.some(edge => edge.source === added.id || edge.target === added.id));
        if (position) assert.equal(JSON.stringify(added.position), JSON.stringify(position));
        assert.deepEqual([editor.state.zoom, editor.state.panX, editor.state.panY], [0.8, 45, -20]);
        editor.undo();
        assert.equal(editor.state.current.definition.nodes.length, 3);
        assert.equal(JSON.stringify(editor.state.current.definition.edges), originalEdges);
        editor.redo();
        assert.equal(editor.state.current.definition.nodes.length, 4);
        assert.equal(JSON.stringify(editor.state.current.definition.edges), originalEdges);
        editor.state.selectedId = added.id; editor.deleteSelection();
        assert.equal(editor.state.current.definition.nodes.length, 3);
        assert.equal(JSON.stringify(editor.state.current.definition.edges), originalEdges);
        assert.deepEqual([editor.state.zoom, editor.state.panX, editor.state.panY], [0.8, 45, -20]);
      });
    });
  });
});
test('repeated nodes get incrementing default names by node type', () => {
  editor.state.current = { definition: editor.defaultDefinition() };
  editor.state.selectedId = 'start'; editor.state.selectedEdge = null; editor.state.inspectorDirty = false;
  editor.addNode('llm');
  editor.addNode('llm');
  assert.equal(editor.state.current.definition.nodes.slice(-2).map(node => node.name).join(','), '大模型2,大模型3');
  editor.addNode('rag');
  editor.addNode('rag');
  assert.equal(editor.state.current.definition.nodes.slice(-2).map(node => node.name).join(','), '知识库检索,知识库检索2');
});
test('new nodes keep coordinates beyond every canvas edge', () => {
  editor.state.current = { definition: editor.defaultDefinition() };
  editor.state.selectedId = 'start'; editor.state.selectedEdge = null; editor.state.inspectorDirty = false;
  editor.addNode('python', { x: -5000, y: 8000 });
  assert.deepEqual(editor.state.current.definition.nodes.at(-1).position, { x: -5000, y: 8000 });
});
test('drag batches pointer updates and preserves SVG groups through the final drop', () => {
  const node = { id: 'far', type: 'python', config: {}, position: { x: 1400, y: 1000 } };
  const target = { id: 'target', type: 'python', config: {}, position: { x: 100, y: 100 } };
  const incident = { source: 'far', target: 'target', when: 'true' };
  const unrelated = { source: 'target', target: 'target' };
  editor.state.current = { definition: { nodes: [node, target], edges: [incident, unrelated] } };
  editor.state.selectedEdge = null; editor.state.inspectorDirty = false; editor.state.history = [];
  editor.state.zoom = 0.5;
  const card = { dataset: { nodeId: 'far' }, style: {}, isConnected: true };
  const paths = [];
  const path = { setAttribute(name, value) { assert.equal(name, 'd'); paths.push(value); } };
  const control = { setAttribute() {} };
  const label = { setAttribute() {} };
  const previousQuery = sandbox.document.querySelector;
  sandbox.document.querySelector = () => null;
  sandbox.CSS = { escape: value => value };
  elements.set('workflowEdges', {
    querySelector(selector) {
      assert.equal(selector, '[data-edge-index="0"]');
      return { querySelector: selector => ({ '.workflow-edge-path': path, '.workflow-edge-delete': control, '.workflow-edge-label': label })[selector] };
    },
    set innerHTML(_) { assert.fail('drag replaced the SVG layer'); },
  });
  const frames = new Map();
  let nextFrame = 0;
  sandbox.requestAnimationFrame = callback => { frames.set(++nextFrame, callback); return nextFrame; };
  sandbox.cancelAnimationFrame = id => frames.delete(id);
  try {
    editor.startMove({ pointerId: 1, clientX: 100, clientY: 50 }, card);
    editor.moveNode({ pointerId: 1, clientX: 101, clientY: 50 });
    assert.equal(frames.size, 0);
    editor.moveNode({ pointerId: 1, clientX: 2500, clientY: -1900 });
    editor.moveNode({ pointerId: 1, clientX: 2600, clientY: -1950 });
    assert.equal(frames.size, 1);
    const [frame, callback] = frames.entries().next().value;
    frames.delete(frame);
    callback();
    assert.equal(JSON.stringify(node.position), '{"x":6400,"y":-3000}');
    assert.equal(paths.length, 1);
    editor.moveNode({ pointerId: 1, clientX: 2700, clientY: -1950 });
    editor.finishMove({ type: 'pointerup', pointerId: 1, clientX: 2800, clientY: -2000 });
    assert.equal(JSON.stringify(node.position), '{"x":6800,"y":-3100}');
    assert.equal(card.style.left, '6800px');
    assert.equal(paths.length, 2);
    assert.match(paths[1], /^M 7038 -3059 .* 100 141$/);
    assert.equal(frames.size, 0);
    assert.equal(editor.state.history.length, 1);
  } finally {
    editor.state.moving = null;
    editor.state.zoom = 1;
    sandbox.document.querySelector = previousQuery;
    elements.delete('workflowEdges');
    delete sandbox.requestAnimationFrame;
    delete sandbox.cancelAnimationFrame;
  }
});
test('a node can fan out to several downstream nodes and repeat a route', () => {
  const definition = { nodes: [{id:'start',type:'start',config:{}},{id:'a',type:'python',config:{}},{id:'b',type:'python',config:{}},{id:'c',type:'condition',config:{}}], edges: [{source:'start',target:'c'}] };
  editor.state.current = { definition };
  assert.equal(editor.addEdge('start', 'a'), true);
  assert.equal(editor.addEdge('start', 'b'), true);
  assert.equal(editor.addEdge('c', 'a', 'true'), true);
  assert.equal(editor.addEdge('c', 'b', 'true'), true);
  assert.equal(definition.edges.length, 5);
  // 完全相同的连线仍然只保留一条。
  assert.equal(editor.addEdge('start', 'a'), false);
  assert.equal(definition.edges.length, 5);
});
test('sql highlighter marks inserted {{ }} variables so they stay visible in the code box', () => {
  const html = editor.highlightSql("select * from org_info where f_org_no = {{ params.f_org_no }} -- 备注");
  assert.ok(html.includes('<span class="tok-var">{{ params.f_org_no }}</span>'));
  assert.ok(html.includes('<span class="tok-keyword">select</span>'));
  assert.ok(html.includes('<span class="tok-comment">-- 备注</span>'));
  // 高亮层是 innerHTML，变量里的 HTML 必须转义。
  assert.ok(editor.highlightSql("{{ params.a<b }}").includes('&lt;b'));
});
test('knowledge base field renders a multi-select dropdown from the collection list', () => {
  editor.state.collections = [{ name: 'default', count: 12 }, { name: 'faq', count: 3 }];
  const html = editor.multiSelectField('nodeCollections', '知识库', ['default', 'gone']);
  assert.ok(html.includes('data-multi-toggle="1"'));
  assert.ok(html.includes('value="default" checked'));
  assert.ok(html.includes('value="faq"'));
  // 已选但服务端已不存在的知识库要保留显示，否则保存时会被静默丢掉。
  assert.ok(html.includes('value="gone" checked'));
  assert.ok(html.includes('不在列表中'));
  assert.ok(html.includes('12篇'));
  assert.ok(html.includes('data-empty="0"'));
  assert.ok(editor.multiSelectField('nodeCollections', '知识库', []).includes('data-empty="1"'));
  editor.state.collections = [];
  const empty = editor.multiSelectField('nodeCollections', '知识库', []);
  assert.ok(empty.includes('暂无可选知识库') && empty.includes('未选择知识库'));
  // 选项包在内部滚动容器里，搜索框固定在面板顶部，滚动时不会压到选项。
  assert.ok(html.includes('<div class="workflow-multi-list">'));
  assert.match(workflowCss, /\.workflow-multi-list \{ max-height:\s*\d+px; overflow:\s*auto; \}/);
  // enterprise 主题的 #shell input 规则会把搜索框撑到 36px，需要更高特异性的紧凑尺寸。
  assert.match(workflowCss, /#shell \.workflow-multi-select \.workflow-multi-panel \.workflow-multi-search \{[^}]*height:\s*28px;/);
});
test('multi-select reads only the checked collections', () => {
  elements.set('nodeCollections', { querySelectorAll: () => [{ value: 'a' }, { value: 'b' }] });
  assert.equal(JSON.stringify(editor.multiSelectValues('nodeCollections')), '["a","b"]');
  elements.delete('nodeCollections');
  assert.equal(JSON.stringify(editor.multiSelectValues('nodeCollections')), '[]');
});
test('template reuse copies system settings while preserving user input bindings', () => {
  editor.state.current = {definition: editor.defaultDefinition()}; editor.state.selectedId = 'llm'; editor.state.inspectorDirty = false;
  editor.state.templates = [{identifier: 'summary', prompt: 'Summarize briefly', temperature: 0, top_p: 0.8, expected_response_format: 'json'}];
  const node = editor.state.current.definition.nodes.find(node => node.id === 'llm');
  const prompt = node.config.prompt; const inputs = JSON.stringify(node.config.inputs);
  editor.applyPromptTemplate('summary');
  assert.equal(node.config.system_prompt, 'Summarize briefly'); assert.equal(node.config.temperature, 0);
  assert.equal(node.config.output_format, 'json'); assert.equal(node.config.prompt, prompt);
  assert.equal(JSON.stringify(node.config.inputs), inputs);
});
test('workflow title selector shows the current draft or saved workflow name', () => {
  const select = {innerHTML: ''}; elements.set('workflowSelect', select);
  editor.state.items = [{id: 7, name: '已有流程'}];
  editor.state.current = {id: null, name: '新建草稿'};
  editor.renderWorkflowSelect();
  assert.match(select.innerHTML, /<option value="" selected>新建草稿<\/option>/);
  editor.state.current = {id: 7, name: '重命名流程'};
  editor.renderWorkflowSelect();
  assert.match(select.innerHTML, /value="7" selected data-manager-option-label="重命名流程" data-manager-option-badge="[^"]+" data-manager-option-badge-key="[^"]+">重命名流程 · [^<]+<\/option>/);
  assert.match(select.innerHTML, /选择工作流…/);
});
test('download links only use artifacts belonging to the displayed run', () => {
  const prefix = '/myai/apijson/workflows/1/runs/run1/files/';
  const html = editor.workflowFileLinks({workflow_id: 1, run_id: 'run1', output: {nodes: {
    first: {download_url: prefix + 'report.xlsx', filename: 'report.xlsx'},
    second: {download_url: prefix + 'report.xlsx', filename: 'report.xlsx'},
    malicious: {download_url: 'javascript:alert(1)', filename: 'unsafe'},
    wrongRun: {download_url: '/myai/apijson/workflows/1/runs/other/files/a', filename: 'other'},
  }}});
  assert.equal((html.match(/<a /g) || []).length, 1);
  assert.ok(html.includes('report.xlsx')); assert.ok(!html.includes('javascript:'));
});
test('workflow AI builder UI and client generation code are removed', () => {
  const template = fs.readFileSync('templates/manager/workflow.html', 'utf8');
  const css = fs.readFileSync('static/manager/workflow/workflow.css', 'utf8');
  assert.doesNotMatch(template, /workflowAi|workflow-ai-/);
  assert.doesNotMatch(source, /generateWorkflowDraft|workflowAi|aiBusy|workflows\/generate/);
  assert.doesNotMatch(css, /workflow-ai-|"title canvas ai actions"/);
  for (const id of ['workflowSelect', 'workflowNew', 'workflowSave', 'workflowRun', 'workflowPublish']) {
    assert.ok(template.includes(`id="${id}"`));
  }
});
test('duplicate button sits right after the new workflow button', () => {
  assert.match(workflowTemplate, /id="workflowNew"[^>]*>[^<]*<\/button>\s*<button id="workflowDuplicate"/);
  assert.match(source, /\$\('workflowDuplicate'\)\?\.addEventListener\('click', duplicateWorkflow\)/);
});
async function checkAsync() {
  sandbox.api = () => new Promise(resolve => { sandbox.finishSave = resolve; });
  sandbox.uiAlert = async () => {};
  editor.state.current = {id: 99, name: 'Before', created_by: 'owner', definition: editor.defaultDefinition()};
  editor.state.inspectorDirty = false; editor.state.selectedEdge = null;
  const saved = JSON.parse(JSON.stringify(editor.state.current));
  const pending = editor.saveWorkflow();
  editor.state.current.definition.nodes[1].config.prompt = 'Edited during request';
  editor.state.current.name = 'After';
  sandbox.finishSave({workflow: saved});
  await pending;
  assert.equal(editor.state.current.name, 'After');
  assert.equal(editor.state.current.definition.nodes[1].config.prompt, 'Edited during request');
  assert.equal(editor.hasUnsavedChanges(), true);
  console.log('PASS save response preserves edits made during request');
  editor.state.current = JSON.parse(JSON.stringify(saved)); editor.state.savedSnapshot = '';
  let fetched = false;
  sandbox.api = async () => { fetched = true; return {workflow: saved}; };
  sandbox.uiConfirm = async () => false;
  await editor.selectWorkflow(100);
  assert.equal(fetched, false); assert.equal(editor.state.current.id, 99);
  console.log('PASS cancelling workflow switch retains unsaved work');
  sandbox.uiConfirm = async () => true;
  sandbox.api = () => new Promise(resolve => { sandbox.finishSelect = resolve; });
  const switching = editor.selectWorkflow(100);
  for (let i = 0; i < 5 && !sandbox.finishSelect; i++) await Promise.resolve();
  assert.equal(typeof sandbox.finishSelect, 'function');
  editor.state.current.name = 'Editing while loading';
  sandbox.finishSelect({workflow: {...saved, id: 100}});
  await switching;
  assert.equal(editor.state.current.id, 99);
  assert.equal(editor.state.current.name, 'Editing while loading');
  console.log('PASS loading another workflow preserves edits made during request');
  editor.state.items = [{id: 99, name: 'Editing while loading'}];
  elements.set('workflowSelect', {innerHTML: ''});
  sandbox.uiPrompt = async (message, value) => { assert.equal(message, '请输入新的工作流名称'); assert.equal(value, 'Editing while loading'); return '重命名后的流程'; };
  let renameSaveRequest;
  sandbox.api = async (url, options) => {
    renameSaveRequest = {url, options};
    return {workflow: {...JSON.parse(options.body), id: 99, created_by: 'owner'}};
  };
  const renameEvent = {target: {closest: () => ({dataset: {workflowAction: 'rename'}})}, preventDefault() {}, stopPropagation() {}};
  await editor.handleWorkflowAction(renameEvent);
  assert.equal(editor.state.current.name, '重命名后的流程');
  assert.match(elements.get('workflowSelect').innerHTML, /重命名后的流程/);
  assert.equal(renameSaveRequest.url, '/myai/apijson/manager/workflows/99');
  assert.equal(JSON.parse(renameSaveRequest.options.body).name, '重命名后的流程');
  assert.equal(editor.hasUnsavedChanges(), false);
  console.log('PASS renaming from the title menu saves the new name immediately');
  editor.state.current = {id: 99, name: '复制来源', created_by: 'owner', description: '来源描述', definition: editor.defaultDefinition()};
  editor.state.current.definition.nodes[1].config.prompt = '复制来源提示词';
  const sourceDefinition = editor.state.current.definition;
  editor.state.inspectorDirty = false; editor.state.selectedEdge = null;
  editor.state.items = [{id: 99, name: '复制来源'}];
  elements.set('workflowSelect', {innerHTML: ''});
  sandbox.uiPrompt = async (message, value) => { assert.equal(message, '请输入新工作流名称'); assert.equal(value, '复制来源 副本'); return '演示副本'; };
  let duplicateRequest;
  sandbox.api = async (url, options) => {
    duplicateRequest = {url, options};
    const body = JSON.parse(options.body);
    return {workflow: {id: 100, created_by: 'owner', api_enabled: false, ...body, definition: JSON.parse(JSON.stringify(body.definition))}};
  };
  await editor.duplicateWorkflow();
  assert.equal(duplicateRequest.url, '/myai/apijson/manager/workflows');
  assert.equal(duplicateRequest.options.method, 'POST');
  const duplicateBody = JSON.parse(duplicateRequest.options.body);
  assert.equal(duplicateBody.name, '演示副本');
  assert.equal(duplicateBody.description, '来源描述');
  assert.equal(duplicateBody.definition.nodes[1].config.prompt, '复制来源提示词');
  assert.notEqual(duplicateBody.definition, sourceDefinition);
  assert.equal(editor.state.current.id, 100);
  assert.equal(editor.state.current.name, '演示副本');
  assert.equal(editor.state.items[0].id, 100);
  assert.equal(editor.hasUnsavedChanges(), false);
  assert.match(elements.get('workflowSelect').innerHTML, /演示副本/);
  console.log('PASS duplicating a workflow creates a new one named by the prompt');
  sandbox.uiPrompt = async () => false;
  let duplicated = false;
  sandbox.api = async () => { duplicated = true; return {workflow: {}}; };
  editor.state.current = {id: 99, name: '复制来源', created_by: 'owner', definition: editor.defaultDefinition()};
  await editor.duplicateWorkflow();
  assert.equal(duplicated, false); assert.equal(editor.state.current.id, 99);
  console.log('PASS cancelling the copy prompt keeps the current workflow');
  let runPanelHidden = false; let apiPanelHidden = true;
  elements.set('workflowRunPanel', {classList: {add: () => { runPanelHidden = true; }}});
  elements.set('workflowApiPanel', {classList: {remove: () => { apiPanelHidden = false; }}});
  elements.set('workflowApiList', {innerHTML: ''});
  elements.set('view-workflow', {setAttribute() {}});
  sandbox.api = async () => ({apis: []});
  await editor.openPublishedApis();
  assert.equal(runPanelHidden, true); assert.equal(apiPanelHidden, false);
  console.log('PASS opening published APIs closes the trial-run panel');
  const publishedApis = count => Array.from({length: count}, (_, index) => ({id: `api-${index + 1}`, name: `API ${index + 1}`, url: `/api/${index + 1}`, method: 'POST'}));
  sandbox.api = async () => ({apis: publishedApis(10)});
  await editor.openPublishedApis();
  assert.match(elements.get('workflowApiList').innerHTML, /<h3>API 1<\/h3>/);
  assert.doesNotMatch(elements.get('workflowApiList').innerHTML, /<h3>API 9<\/h3>/);
  assert.match(elements.get('workflowApiList').innerHTML, /第1 \/ 2页，共10个接口/);
  const nextPageButton = {disabled: false, dataset: {apiPage: '2'}};
  await editor.handlePublishedApiAction({target: {closest: selector => selector === '.workflow-api-pagination [data-api-page]' ? nextPageButton : null}});
  assert.doesNotMatch(elements.get('workflowApiList').innerHTML, /<h3>API 1<\/h3>/);
  assert.match(elements.get('workflowApiList').innerHTML, /<h3>API 9<\/h3>/);
  assert.match(elements.get('workflowApiList').innerHTML, /第2 \/ 2页，共10个接口/);
  sandbox.api = async () => ({apis: publishedApis(8)});
  await editor.openPublishedApis();
  assert.equal(editor.state.publishedApiPage, 1);
  assert.doesNotMatch(elements.get('workflowApiList').innerHTML, /workflow-api-pagination/);
  console.log('PASS published API pagination changes pages and clamps after the list shrinks');
  editor.state.publishedApis = publishedApis(10);
  elements.set('workflowApiSearch', {value: ' api 2 '});
  editor.updatePublishedApiSearch();
  assert.match(elements.get('workflowApiList').innerHTML, /<h3>API 2<\/h3>/);
  assert.doesNotMatch(elements.get('workflowApiList').innerHTML, /<h3>API 1<\/h3>/);
  assert.equal(editor.state.publishedApiPage, 1);
  elements.get('workflowApiSearch').value = '/API/10';
  editor.updatePublishedApiSearch();
  assert.match(elements.get('workflowApiList').innerHTML, /<h3>API 10<\/h3>/);
  assert.doesNotMatch(elements.get('workflowApiList').innerHTML, /workflow-api-pagination/);
  elements.get('workflowApiSearch').value = 'missing';
  editor.updatePublishedApiSearch();
  assert.match(elements.get('workflowApiList').innerHTML, /没有匹配的已发布API/);
  console.log('PASS published API search filters names and URLs and resets pagination');
  elements.set('workflowApiName', {value: 'Test API'});
  elements.set('workflowApiMethod', {value: 'POST'});
  elements.set('workflowApiDescription', {value: ''});
  elements.set('workflowPublishSubmit', {disabled: false});
  editor.state.current = {id: 99, created_by: 'owner', definition: editor.defaultDefinition()};
  editor.state.inspectorDirty = false; editor.state.selectedEdge = null;
  const publishRequests = [];
  sandbox.api = async (url, options) => { publishRequests.push([url, options?.method]); return {apis: []}; };
  await editor.submitPublishWorkflow();
  assert.deepEqual(publishRequests, [['/myai/apijson/manager/workflows/99/publish', 'POST'], ['/myai/apijson/manager/workflows/published', undefined]]);
  assert.equal(editor.state.publishedApisOpen, true);
  console.log('PASS successful publication automatically opens the published API page');
  editor.state.inspectorClosed = false; editor.state.selectedId = 'start';
  runPanelHidden = false;
  editor.handleWorkflowCanvasClick({target: {closest: () => null}});
  assert.equal(runPanelHidden, true);
  assert.equal(editor.state.inspectorClosed, true);
  assert.equal(editor.state.selectedId, null);
  runPanelHidden = false;
  editor.handleWorkflowCanvasClick({target: {closest: selector => selector.includes('.workflow-node-card') ? {} : null}});
  assert.equal(runPanelHidden, false);
  console.log('PASS blank canvas click closes the trial-run panel without closing on a node');
  elements.set('workflowViewport', {classList: {add() {}, remove() {}}});
  const blankClick = {target: {closest: () => null}};
  runPanelHidden = false;
  editor.startPan({clientX: 100, clientY: 100});
  editor.movePan({clientX: 180, clientY: 140});
  editor.finishPan();
  editor.handleWorkflowCanvasClick(blankClick);
  assert.equal(runPanelHidden, false, 'drag-generated click must keep trial-run drawer open');
  editor.startPan({clientX: 180, clientY: 140});
  editor.finishPan();
  editor.handleWorkflowCanvasClick(blankClick);
  assert.equal(runPanelHidden, true, 'subsequent real blank click closes drawer');
  runPanelHidden = false;
  editor.startPan({clientX: 100, clientY: 100});
  editor.movePan({clientX: 101, clientY: 102});
  editor.finishPan();
  editor.handleWorkflowCanvasClick(blankClick);
  assert.equal(runPanelHidden, true, 'small pointer jitter remains a click');
  runPanelHidden = false;
  editor.startPan({clientX: 100, clientY: 100});
  editor.movePan({clientX: 180, clientY: 140});
  editor.finishPan();
  editor.startPan({clientX: 180, clientY: 140});
  editor.finishPan();
  editor.handleWorkflowCanvasClick(blankClick);
  assert.equal(runPanelHidden, true, 'drag without a click must not swallow next gesture');
  console.log('PASS canvas drag keeps trial-run drawer open while blank click and pointer jitter close it');

}
Promise.all([checkAsync(), workflowCopyCheck]).then(() => console.log(`${tests} editor regression tests and async checks passed`)).catch(error => { console.error(error); process.exitCode = 1; });
