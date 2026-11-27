const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const moved = core.includes('const quickDescriptions=') ? core : fs.readFileSync('static/manager/dashboard/overview.js', 'utf8');
const prefixes = [
  'function moveUsagePanel(',
  'const loadDashboardBase=',
  'const quickDescriptions=',
  'const quickGrid=',
  "quickGrid?.querySelector('[data-open=\"app-config\"]')",
  'const dashboardQuickDescriptions=',
  "document.querySelectorAll('#view-dashboard .quick-card[data-open]')",
  'const dashboardInsights=',
  'dashboardInsights.remove();',
  "const welcomeText=document.querySelector('#view-dashboard .hero-card p')",
];
const source = moved.split('\n').filter(line => prefixes.some(prefix => line.startsWith(prefix))).join('\n');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.doesNotMatch(scripts, /dashboard\/overview\.js/, 'classic dashboard overview behavior is no longer loaded');

const calls = [];
const descriptions = ['workflow', 'files', 'data', 'help'].map((name, index) => ({textContent: '', index, name}));
const cardDescriptions = Object.fromEntries(['vector', 'workflow', 'data', 'help'].map(name => [name, {textContent: ''}]));
const viewCards = ['chat', 'vector'].map(name => ({dataset: {open: name}, onclick: null, onkeydown: null}));
const scroll = {append(node) { calls.push(['append-insights', node]); }};
const hero = {textContent: ''};
let quickAppCard = null;
const quickGrid = {
  after(node) { calls.push(['usage-after', node]); },
  firstElementChild: {after(node) { quickAppCard = node; calls.push(['insert-app-config', node]); }},
  querySelector(selector) { return selector === '[data-open="app-config"]' ? quickAppCard?.button || null : null; },
};
const dashboard = {querySelector: selector => selector === '.quick-grid' ? quickGrid : selector === '.view-scroll' ? scroll : null};
const usagePanel = {id: 'usage-panel'};
const usageChart = {closest: selector => selector === '.usage-panel' ? usagePanel : null};
const document = {
  createElement: tag => {
    const node = {tagName: tag, dataset: {}, classList: {add() {}}, button: {onclick: null}, querySelector: () => node.button, remove() {calls.push(['remove-card', this.className]);}};
    node.button.closest = () => node;
    return node;
  },
  querySelector: selector => selector === '#view-dashboard' ? dashboard
    : selector === '#view-dashboard .quick-grid' ? quickGrid
    : selector === '#view-dashboard .view-scroll' ? scroll
      : selector === '#view-dashboard .hero-card p' ? hero
        : selector === '#view-dashboard .quick-card-vector p' ? cardDescriptions.vector
          : selector === '#view-dashboard .quick-card-workflow p' ? cardDescriptions.workflow
            : selector === '#view-dashboard .quick-card-data p' ? cardDescriptions.data
              : selector === '#view-dashboard .quick-card-help p' ? cardDescriptions.help : null,
  querySelectorAll: selector => selector === '#view-dashboard .quick-card p' ? descriptions
    : selector === '#view-dashboard .quick-card[data-open]' ? viewCards : [],
};
const nodes = new Map([['usageChart', usageChart]]);
const metrics = ['statCollections', 'statDocuments', 'statTemplates', 'statLlmCalls', 'statLlmTokens', 'statLlmTokensCard'];
metrics.forEach((id, index) => nodes.set(id, {textContent: String((index + 1) * 1000)}));
const context = {
  document,
  $: id => id === 'view-dashboard' ? dashboard : nodes.get(id) || null,
  switchView: name => calls.push(['switch', name]),
  loadDashboard: async () => calls.push('load-dashboard'),
  formatTokenTotal: value => `formatted:${value}`,
};
vm.runInNewContext(source, context);

async function main() {
  const inserted = quickAppCard;
  assert.ok(inserted, 'the original app config quick card insertion still occurs');
  inserted.button.onclick();
  assert.deepEqual(calls.find(call => Array.isArray(call) && call[0] === 'switch'), ['switch', 'app-config']);
  assert.equal(calls.filter(call => Array.isArray(call) && call[0] === 'remove-card' && call[1] === 'quick-card').length, 1, 'the original app config card removal remains');
  assert.deepEqual(descriptions.map(item => item.textContent), [
  '设计节点、连接业务步骤并管理项目流程，让任务执行路径清晰可控。',
  '统一查看、搜索和维护项目文件，预览上传内容并管理经纬工作流、智能体等模块生成的文件。',
  '统一管理数据分发、数据集成与定时调度任务，掌握数据处理状态。',
  '查阅项目使用说明、系统功能介绍、配置指引与API 文档，快速了解各模块的使用方式。',
  ]);
  viewCards[0].onclick();
  viewCards[1].onkeydown({key: 'Enter', preventDefault() { calls.push('prevent'); }});
  viewCards[1].onkeydown({key: ' ', preventDefault() { calls.push('prevent'); }});
  assert.equal(calls.filter(call => Array.isArray(call) && call[0] === 'switch').length, 4);
  assert.equal(calls.filter(call => call === 'prevent').length, 2);
  assert.equal(cardDescriptions.vector.textContent.length > 0, true);
  assert.ok(calls.some(call => Array.isArray(call) && call[0] === 'append-insights'));
  assert.ok(calls.some(call => Array.isArray(call) && call[0] === 'remove-card' && call[1] === 'dashboard-insights'), 'the dashboard insight block is removed as in the prior flow');
  assert.ok(hero.textContent.includes('Redis数据'));

  await context.loadDashboard();
  assert.ok(calls.includes('load-dashboard'));
  assert.equal(nodes.get('statCollections').textContent, 'formatted:1000');
  assert.equal(nodes.get('statLlmTokensCard').textContent, 'formatted:6000');
  context.moveUsagePanel();
  assert.ok(calls.some(call => Array.isArray(call) && call[0] === 'usage-after'));
  console.log('PASS dashboard overview content, navigation, token formatting, and usage panel placement');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
