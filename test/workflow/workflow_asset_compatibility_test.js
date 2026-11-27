const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/workflow/workflow.js', 'utf8').replace('  bindEvents(); window.loadWorkflows = loadWorkflows;', '  window.editor = {state, loadWorkflows, selectNode, applyNodeInspector, renderInspector};');
function createPage() {
  const elements = new Map();
  const element = () => ({dataset: {}, innerHTML: '', textContent: '', classList: {add() {}, remove() {}, toggle() {}}, querySelectorAll: () => []});
  for (const id of ['workflowInspectorEmpty', 'workflowInspectorFields', 'workflowEdgeFields', 'workflowInspectorTitle', 'view-workflow', 'workflowValidationHint']) elements.set(id, element());
  const sandbox = {window: {addEventListener() {}}, console, $: id => elements.get(id), escapeHtml: value => String(value).replaceAll('<', '&lt;').replaceAll('"', '&quot;'), document: {querySelectorAll: () => [], querySelector: () => null}, managerCurrentUser: {username: 'owner', is_admin: false}, setManagerPermission() {}, managerUserDisplayName: String};
  vm.createContext(sandbox); vm.runInContext(source, sandbox);
  return {sandbox, elements, editor: sandbox.window.editor};
}
(async () => {
  const {sandbox, elements, editor} = createPage();
  editor.state.current = {definition: {nodes: [
    {id: 'start', name: '开始', type: 'start', config: {input_params: [{name: 'file', type: 'file'}]}},
    {id: 'http', name: '请求 API', type: 'http', config: {inputs: [{name: 'file', type: 'File', source: '{{ nodes.start.file }}'}], url: 'https://example.invalid'}},
    {id: 'python', name: 'Python', type: 'python', config: {code: 'output = 1'}},
    ...['llm', 'end', 'parse_file', 'ocr', 'rag', 'database', 'document', 'condition'].map(type => ({id: type, type, name: type, config: {}})),
  ], edges: [{source: 'start', target: 'http'}]}};
  // The minimal DOM reparses only the controls needed by renderInspector.
  Object.defineProperty(elements.get('workflowInspectorFields'), 'innerHTML', {set(value) { this.markup = value; elements.set('workflowApplyInspector', {}); }, get() { return this.markup || ''; }});
  for (const [id, expected, absent] of [['start', 'workflow-system-params', 'nodeHttpUrl'], ['http', 'nodeHttpUrl', 'workflow-system-params'], ['python', 'nodePythonCode', 'nodeHttpUrl'], ['llm', 'nodePrompt', 'nodeHttpUrl'], ['end', 'nodeResponseMode', 'nodePythonCode'], ['parse_file', 'nodeFileMode', 'nodeHttpUrl'], ['ocr', 'nodeOCRMode', 'nodeHttpUrl'], ['rag', 'nodeRagQuery', 'nodeHttpUrl'], ['database', 'nodeSql', 'nodeHttpUrl'], ['document', 'nodeDocumentFormat', 'nodeHttpUrl'], ['condition', 'nodeConditionOperator', 'nodeHttpUrl']]) {
    editor.selectNode(id);
    assert.ok(elements.get('workflowInspectorFields').innerHTML.includes(expected), id);
    assert.ok(!elements.get('workflowInspectorFields').innerHTML.includes(absent), id);
    assert.equal(elements.get('workflowInspectorTitle').textContent, editor.state.current.definition.nodes.find(node => node.id === id).name);
  }
  console.log('PASS workflow node inspector renders the correct configuration for all 11 node types');
  editor.state.selectedId = 'http'; elements.get('workflowInspectorFields').dataset.nodeId = 'start';
  const before = JSON.stringify(editor.state.current.definition);
  assert.equal(editor.applyNodeInspector(), false);
  assert.equal(JSON.stringify(editor.state.current.definition), before);
  console.log('PASS a stale panel cannot write its fields into another selected node');
  editor.state.current.definition.nodes[1].config.inputs = [null];
  editor.renderInspector();
  assert.equal(elements.get('workflowInspectorFields').innerHTML, '');
  assert.equal(elements.get('workflowInspectorFields').dataset.nodeId, '');
  assert.equal(elements.get('workflowInspectorTitle').textContent, '配置加载失败');
  assert.equal(editor.applyNodeInspector(), false);
  editor.selectNode('start');
  assert.ok(elements.get('workflowInspectorFields').innerHTML.includes('workflow-system-params'));
  console.log('PASS rendering failure clears the old form, blocks writes and allows another node to open');
})().catch(error => { console.error(error); process.exitCode = 1; });
