const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const styles = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
const template = fs.readFileSync('templates/manager/knowledge-base.html', 'utf8');

function extract(startText, endText) {
  const start = source.indexOf(startText);
  const end = source.indexOf(endText, start);
  assert.ok(start >= 0 && end > start, `source contains ${startText}`);
  return source.slice(start, end);
}

const fixtureSource = extract('  function simulatedKnowledgeTrendDays()', '\n  function buildKnowledgeTrendSvg');
const svgSource = extract('  function buildKnowledgeTrendSvg(days, simulated = false)', '\n  function renderKnowledgeTrend');
const context = {
  Date,
  esc: value => String(value),
  formatKnowledgeNumber: value => String(value),
};
vm.runInNewContext(`${fixtureSource}\n${svgSource}`, context);
const days = Array.from(vm.runInNewContext('simulatedKnowledgeTrendDays()', context));
const svg = vm.runInNewContext('buildKnowledgeTrendSvg(simulatedKnowledgeTrendDays(), true)', context);
assert.equal(days.length, 7, 'preview supplies seven simulated dates');
assert.deepEqual(days.map(day => day.count), [2, 5, 3, 7, 4, 6, 9]);
assert.equal(new Set(days.map(day => day.date)).size, 7, 'simulated dates are distinct');
assert.equal((svg.match(/class="knowledge-trend-bar"/g) || []).length, 7, 'preview draws one bar per day');
assert.match(svg, /width="22"/, 'trend bars are thicker');
assert.match(svg, /模拟预览/, 'chart labels simulated data accessibly');
assert.match(styles, /knowledge-trend-rise/, 'trend bars animate into view');
assert.match(styles, /scaleX\(1\.45\)/, 'trend bars grow on hover like the workbench chart');
assert.match(styles, /knowledge-podium \{[^}]*padding:10px 0 4px/, 'podium content moves up and uses less vertical space');
assert.match(styles, /knowledge-podium-place-1 \{[^}]*--medal-height:204px/, 'the first place medal is shorter');
assert.match(template, /id="knowledgeTrendPreview"/, 'page exposes a simulation preview toggle');
assert.match(source, /knowledgeResultsList'\)\.addEventListener\('scroll'/, 'search results load more on scroll');
assert.match(source, /offset\s*:\s*page\.offset/, 'follow-up searches request the next result offset');
assert.match(template, /id="knowledgeMoreResults"[^>]*type="button"/, 'search has a keyboard-accessible load-more control');

const button = {}, rendered = [], requests = [];
const paging = {
  $: id => id === 'knowledgeMoreResults' ? button : {
    insertAdjacentHTML: (where, text) => rendered.push([where, text]),
  },
  itemMarkup: item => item.id,
  request: (url, payload) => new Promise((resolve, reject) => requests.push({url, payload, resolve, reject})),
  knowledgeSearchPage: {q:'first', category:'all', offset:10, more:true, seen:new Set(['existing'])},
};
vm.runInNewContext(extract('  function updateSearchMoreButton()', '\n  async function search()'), paging);
(async () => {
  const first = paging.loadMoreKnowledge();
  await paging.loadMoreKnowledge();
  assert.equal(requests.length, 1, 'scroll and button cannot duplicate an in-flight page');
  assert.equal(requests[0].payload.offset, 10);
  assert.equal(button.disabled, true);
  requests[0].resolve({items:[{id:'existing'},{id:'new'}], has_more:true});
  await first;
  assert.deepEqual(rendered, [['beforeend', 'new']]);
  assert.equal(paging.knowledgeSearchPage.offset, 12);

  const failing = paging.loadMoreKnowledge();
  requests[1].reject(new Error('fixture failed'));
  await failing;
  assert.match(button.textContent, /重试/);
  assert.equal(paging.knowledgeSearchPage.offset, 12);
  const stale = paging.loadMoreKnowledge();
  paging.knowledgeSearchPage = null;
  paging.updateSearchMoreButton();
  requests[2].resolve({items:[{id:'old search result'}], has_more:false});
  await stale;
  assert.equal(rendered.length, 1, 'a reset or new search discards late results');
  assert.equal(button.hidden, true);
  console.log('PASS knowledge trend and paginated search, including retries and stale results');
})().catch(error => { console.error(error); process.exitCode = 1; });
