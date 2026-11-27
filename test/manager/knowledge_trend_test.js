const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const css = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
const start = source.indexOf('  function renderStatistics(');
const end = source.indexOf('\n  function isOwnKnowledge(', start + 1);
const handlers = {};
const tooltip = {hidden:true,innerHTML:'',style:{},offsetWidth:100,offsetHeight:40};
const svg = {addEventListener(name, handler) {handlers[name]=handler;},getBoundingClientRect:()=>({left:0,top:0,width:360,height:140})};
const chart = {innerHTML:'',querySelector:selector=>selector==='svg'?svg:tooltip,getBoundingClientRect:svg.getBoundingClientRect};
const context = { $: () => chart, animateKnowledgeCounts() {}, renderKnowledgeCategoryChart() {}, esc: String, formatKnowledgeNumber: String };
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
function render(counts) {
  context.renderStatistics({ daily: counts.map((count, i) => ({ date: `2026-10-${20 + i}`, count })) });
  return chart.innerHTML;
}
for (const counts of [[0,0,0,0,0,0,1], [0,0,0,0,0,0,0], [3,1,8,0,5,2,4], [1]]) {
  const html = render(counts);
  const bars = [...html.matchAll(/<rect class="knowledge-trend-bar" x="([^"]+)" y="([^"]+)" width="([^"]+)" height="([^"]+)"/g)].map(m => m.slice(1).map(Number));
  assert.equal(bars.length, counts.length, 'each day has one bar, including zero days');
  const max = Math.max(2, ...counts);
  bars.forEach(([x,y,width,height], index) => {
    assert.ok([x,y,width,height].every(Number.isFinite));
    assert.equal(height, counts[index] / max * 72, 'bar height reflects the daily count');
    assert.equal(y + height, 104, 'all bars share the zero baseline');
    assert.ok(x >= 26 && x + width <= 350, 'bars stay inside the plot');
  });
  assert.match(html, /aria-label="近七日知识发布数量柱状图"/);
  assert.doesNotMatch(html, /<path|<circle/, 'the chart no longer renders a curve or dots');
  assert.equal((html.match(/<title>/g) || []).length, counts.length, 'daily values remain available');
}
assert.match(render([0,0,0,0,0,0,1]), /height="36"/, 'one item uses half the minimum two-item scale');
handlers.pointermove({clientX:334,clientY:72});
assert.equal(tooltip.hidden,false);
assert.match(tooltip.innerHTML,/发布知识：1\s*条/);
assert.ok(Number.isFinite(parseFloat(tooltip.style.left)));
handlers.pointerleave();
assert.equal(tooltip.hidden,true);
assert.match(render([]), /暂无发布记录/);
assert.equal((render([1,2,3,4,5,6,7,8]).match(/<rect /g)||[]).length, 7, 'only the most recent seven days are shown');
assert.match(css, /\.knowledge-trend-bar \{[^}]*fill:#facc15/, 'bars use yellow');
console.log('knowledge yellow bar chart regression: passed');
