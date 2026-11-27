const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const start = source.indexOf('  function renderStatistics(');
const end = source.indexOf('\n  function simulatedKnowledgeTrendDays(', start);
assert.ok(start >= 0 && end > start);
const elements = Object.fromEntries(['Published','Contributors','Categories','Searches'].map(name => [`knowledgeStatToday${name}`, {}]));
const render = daily => vm.runInNewContext(source.slice(start, end) + '\nrenderStatistics({daily});', {
  daily, animateKnowledgeCounts() {}, renderKnowledgeTrend() {}, renderKnowledgeCategoryChart() {}, $: id => elements[id], formatKnowledgeNumber: value => Number(value).toLocaleString('zh-CN'),
});
render([{count:3,contributor_count:2,category_count:1,search_count:5}]);
for (const [name, value] of [['Published','3'],['Contributors','2'],['Categories','1'],['Searches','5']]) {
  assert.equal(elements[`knowledgeStatToday${name}`].textContent, value);
}
render([{count:0,contributor_count:0,category_count:0,search_count:null}]);
assert.equal(elements.knowledgeStatTodayContributors.textContent, '0');
assert.equal(elements.knowledgeStatTodaySearches.textContent, '—');
assert.equal(elements.knowledgeStatTodaySearches.title, '暂无数据');
render([]);
assert.equal(elements.knowledgeStatTodayPublished.textContent, '—');
const template = fs.readFileSync('templates/manager/knowledge-base.html', 'utf8');
assert.ok(!template.includes('较昨日'));
assert.ok(!source.includes('较昨日'));
console.log('knowledge today metrics regression: passed');
