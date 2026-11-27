const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/dashboard/dashboard-v2.js', 'utf8');
const loadDashboardSource = source.match(/async function loadDashboardV2\(\) \{[\s\S]*?\n\}/)?.[0];
assert.ok(loadDashboardSource, 'dashboard data loader remains independently callable');

function createDashboard(api) {
  const nodes = new Map([
    'dashboardV2WelcomeName',
    'dashboardV2CollectionList',
    'dashboardV2Templates',
    'dashboardV2Files',
    'dashboardV2FileGroups',
    'dashboardV2FileBytes',
    'dashboardV2Calls',
    'dashboardV2UsageChart',
  ].map(id => [id, {textContent: '—', dataset:{}}]));
  const renders = {};
  const context = {
    api,
    window: {}, Date, Map, Promise, URL, location:{href:'http://localhost/'}, CustomEvent: class {},
    document:{getElementById:()=>null},
    managerCurrentUser: {username: 'tester', full_name: '测试用户'},
    $: id => nodes.get(id) || null,
    formatDashboardV2Number: value => `n:${value}`,
    formatDashboardV2Bytes: value => `b:${value}`,
    animateDashboardV2Metric: (value, render) => render(value),
    renderDashboardV2Collections: value => { renders.collections = value; },
    renderDashboardV2TokenKpi: value => { renders.tokens = value; },
    renderDashboardV2Usage: value => { renders.usage = value; },
    renderDashboardV2Tasks: value => { renders.tasks = value; },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('static/manager/shared/manager-read-cache.js','utf8'), context);
  vm.runInContext(`${source.match(/function animateDashboardV2Counts\(entries\) \{[\s\S]*?\n\}/)[0]}\n${loadDashboardSource}\nglobalThis.load = loadDashboardV2;`, context);
  return {load: context.load, nodes, renders};
}

async function main() {
  const results = new Map([
    ['/jxai/apijson/chromadb/collections', {collections: [{name: 'sample', document_count: 2}]}],
    ['/jxai/apijson/manager/templates/query', {count: 2}],
    ['/jxai/apijson/manager/llm-usage', {summary: {calls: 4, total_tokens: 12000}, daily: [{date: '2026-10-14'}]}],
    ['/jxai/apijson/manager/dashboard', {data_tasks: {total: 3, failed: 1}}],
    ['/jxai/apijson/manager/files/stats', {total: 5, group_count: 2, total_bytes: 1024}],
  ]);
  const calls = [];
  const success = createDashboard(async (path, options) => {
    calls.push([path, options]);
    return results.get(path);
  });
  await success.load();
  assert.equal(success.nodes.get('dashboardV2WelcomeName').textContent, '测试用户');
  assert.deepEqual(calls.map(([path]) => path), [...results.keys()]);
  assert.equal(success.nodes.get('dashboardV2Templates').textContent, 'n:2');
  assert.equal(success.nodes.get('dashboardV2Files').textContent, 'n:5');
  assert.equal(success.nodes.get('dashboardV2FileGroups').textContent, 'n:2');
  assert.equal(success.nodes.get('dashboardV2FileBytes').textContent, 'b:1024');
  assert.equal(success.nodes.get('dashboardV2Calls').textContent, 'n:4');
  assert.deepEqual(success.renders.collections, [{name: 'sample', document_count: 2}]);
  assert.equal(success.renders.tokens, 12000);
  assert.deepEqual(success.renders.usage, [{date: '2026-10-14'}]);
  assert.deepEqual(success.renders.tasks, {total: 3, failed: 1});

  const failedPaths = [];
  const failed = createDashboard(async path => {
    failedPaths.push(path);
    throw new Error('offline');
  });
  await failed.load();
  assert.equal(failedPaths.length, 5, 'one failed request does not prevent the other dashboard requests');
  assert.equal(failed.nodes.get('dashboardV2CollectionList').textContent, '知识库数据暂不可用');
  assert.equal(failed.nodes.get('dashboardV2UsageChart').textContent, '大模型用量暂不可用');
  for (const id of ['dashboardV2Templates', 'dashboardV2Files', 'dashboardV2Calls']) {
    assert.equal(failed.nodes.get(id).textContent, '—', `${id} stays unknown rather than showing a false zero`);
  }
  assert.equal(failed.renders.tasks, undefined, 'failed task data is not rendered as a zero-valued result');
  let finishSlow;
  const independent = createDashboard(async path => path.endsWith('/files/stats')
    ? new Promise(resolve => { finishSlow = resolve; }) : results.get(path));
  const loading = independent.load();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(independent.renders.tasks, {total:3, failed:1}, 'fast panels render before the slow file request');
  assert.equal(independent.nodes.get('dashboardV2Files').textContent, '—');
  finishSlow(results.get('/jxai/apijson/manager/files/stats')); await loading;
  const before = calls.length;
  await success.load();
  assert.equal(calls.length, before, 'returning to the dashboard uses the fresh cache');
  console.log('PASS dashboard v2 successful data and isolated request failure states');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
