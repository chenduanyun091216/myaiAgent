const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '../..');
const html = fs.readFileSync(path.join(root, 'templates/manager/agent-studio.html'), 'utf8');
const script = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'static/manager/agent-studio/agent-studio.css'), 'utf8');

assert.match(html, /id="agentStudioTestPanel"[^>]*aria-labelledby="agentStudioTestTitle"/);
assert.match(html, /id="agentStudioScenarioIntro"[^>]*hidden/);
assert.doesNotMatch(html, /agent-studio-scenario-hero-icon/, 'scenario summary has no leading hero icon');
for (const id of [
  'agentStudioScenarioType', 'agentStudioScenarioSummary', 'agentStudioScenarioSubject',
  'agentStudioScenarioBasis', 'agentStudioScenarioResult', 'agentStudioScenarioEndpointRow',
  'agentStudioScenarioEndpoint', 'agentStudioScenarioTag1', 'agentStudioScenarioTag2', 'agentStudioScenarioTag3',
  'agentStudioQuestionField', 'agentStudioRunActions', 'agentStudioOutputSection',
]) assert(html.includes(`id="${id}"`), `missing ${id}`);
assert.equal((html.match(/class="agent-studio-scenario-icon/g)||[]).length,4,'three detail icons plus one interface icon');

const scenariosSource = script.match(/const agentScenarioDescriptions = (\{[\s\S]*?\n  \});/)?.[1];
assert(scenariosSource, 'scenario descriptions should be explicit and easy to verify');
const scenarios = vm.runInNewContext(`(${scenariosSource})`);
assert.deepEqual(Object.keys(scenarios), ['system:smart-report', 'system:eagle-eye', 'system:labor-site-ocr']);
assert.match(scenarios['system:smart-report'].basis, /模板管理.*提示词/);
assert.match(scenarios['system:smart-report'].subject, /各组织的报告数据/);
assert.match(scenarios['system:smart-report'].result, /优势、劣势/);
assert.match(scenarios['system:eagle-eye'].basis, /候选/);
assert.match(scenarios['system:labor-site-ocr'].result, /评分人/);
assert.equal(scenarios['system:smart-report'].endpoint, '/jxai/apijson/templates/chat');
assert.equal(scenarios['system:eagle-eye'].endpoint, '/jxai/apijson/scene/objs/search_cj');
assert.equal(scenarios['system:labor-site-ocr'].endpoint, '/jxai/apijson/scene/ocr_evaluation/parse');

const elementIds = [
  'agentStudioScenarioIntro', 'agentStudioQuestionField', 'agentStudioRunActions',
  'agentStudioOutputSection', 'agentStudioTraceSection', 'agentStudioTestTitle', 'agentStudioTestDescription',
  'agentStudioScenarioType', 'agentStudioScenarioSummary', 'agentStudioScenarioSubject',
  'agentStudioScenarioBasis', 'agentStudioScenarioResult', 'agentStudioScenarioEndpoint',
  'agentStudioScenarioTag1','agentStudioScenarioTag2','agentStudioScenarioTag3',
  'agentStudioScenarioEndpointRow',
];
const elements = Object.fromEntries(elementIds.map(id => [id, {
  hidden: false,
  textContent: '',
}]));
const renderSource = script.match(/  function renderAgentScenarioIntroduction\(agent\) \{[\s\S]*?\n  \}/)?.[0];
assert(renderSource, 'scenario renderer is required');
const renderScenario = vm.runInNewContext(`${renderSource}; renderAgentScenarioIntroduction`, {
  agentScenarioDescriptions: scenarios,
  el: id => elements[id],
  setText: (id, value) => { elements[id].textContent = String(value ?? ''); },
});

for (const [id, scenario] of Object.entries(scenarios)) {
  renderScenario({id});
  assert.equal(elements.agentStudioTestTitle.textContent, '场景介绍');
  assert.equal(elements.agentStudioTestDescription.hidden, true);
  assert.equal(elements.agentStudioScenarioIntro.hidden, false);
  assert.equal(elements.agentStudioScenarioType.textContent, scenario.type);
  assert.equal(elements.agentStudioScenarioSummary.textContent, scenario.summary);
  assert.equal(elements.agentStudioScenarioSubject.textContent, scenario.subject);
  assert.equal(elements.agentStudioScenarioBasis.textContent, scenario.basis);
  assert.equal(elements.agentStudioScenarioResult.textContent, scenario.result);
  assert.equal(elements.agentStudioScenarioEndpoint.textContent, scenario.endpoint);
  assert.deepEqual(
    ['agentStudioScenarioTag1','agentStudioScenarioTag2','agentStudioScenarioTag3'].map(tag=>elements[tag].textContent),
    [...scenario.highlights],
  );
  assert.equal(elements.agentStudioScenarioEndpointRow.hidden, !scenario.endpoint);
  for (const controlId of ['agentStudioQuestionField', 'agentStudioRunActions', 'agentStudioOutputSection', 'agentStudioTraceSection']) {
    assert.equal(elements[controlId].hidden, true, `${controlId} remains hidden for ${id}`);
  }
}

renderScenario(null);
assert.equal(elements.agentStudioTestTitle.textContent, '试运行');
assert.equal(elements.agentStudioTestDescription.hidden, false);
assert.equal(elements.agentStudioScenarioIntro.hidden, true);
for (const id of ['agentStudioQuestionField', 'agentStudioRunActions', 'agentStudioOutputSection']) {
  assert.equal(elements[id].hidden, false, `${id} returns for personal agents`);
}
assert.match(css, /#agentStudioScenarioIntro:not\(\[hidden\]\)\s*\{[^}]*overflow-y:auto/);
assert.match(css, /\.agent-studio-scenario-lead\s*\{[^}]*grid-template-columns:minmax\(0,1fr\)/);
assert.match(css, /\.agent-studio-scenario-tag/);
assert.match(css, /\.agent-studio-scenario-endpoint code\s*\{[^}]*overflow-wrap:anywhere/);
console.log('PASS agent_studio_scenario_intro_test');
