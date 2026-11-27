const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const css = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
const start = source.indexOf('  function renderLeaders(');
const end = source.indexOf('\n  async function loadHome', start);
assert.ok(start >= 0 && end > start, 'renderLeaders source is available');

const elements = {knowledgePodium:{innerHTML:''},knowledgeLeaderboard:{innerHTML:''}};
const context = {
  esc:value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char])),
  $:id=>elements[id],
  leaderAvatar:()=>'<span></span>',
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

context.renderLeaders([
  {username:'one',full_name:'姓名一',points:9,knowledge_count:4,retrieved_count:22,like_count:6},
  {username:'two',full_name:'姓名二',points:7,knowledge_count:3,retrieved_count:17,like_count:2},
  {username:'three',full_name:'姓名三',points:6,knowledge_count:2,retrieved_count:9,like_count:1},
  {username:'qsz',full_name:'丘石珍',points:5,knowledge_count:1,retrieved_count:4,like_count:3},
]);
assert.match(elements.knowledgeLeaderboard.innerHTML, /<b title="丘石珍@qsz">丘石珍@qsz<\/b>/, 'lower leaderboard rows show name@username');
assert.match(elements.knowledgeLeaderboard.innerHTML, /class="knowledge-row-metrics"><span class="knowledge-row-metric"><small>知识数<\/small><strong>1<\/strong><\/span><span class="knowledge-row-metric"><small>被检索数<\/small><strong>4<\/strong><\/span><span class="knowledge-row-metric"><small>点赞数<\/small><strong>3<\/strong><\/span><span class="knowledge-row-score"><small>得分<\/small><strong>5<i>分<\/i><\/strong>/, 'lower rows show all four metrics with score last');
assert.match(elements.knowledgePodium.innerHTML, /class="knowledge-medal-score"><strong>7<\/strong><span>分<\/span><\/div>/, 'podium shows only the score outside hover');
assert.match(elements.knowledgePodium.innerHTML, /class="knowledge-medal-tooltip" role="tooltip">[\s\S]*?得分[\s\S]*?7分[\s\S]*?知识数[\s\S]*?3[\s\S]*?被检索数[\s\S]*?17[\s\S]*?点赞数[\s\S]*?2/, 'podium tooltip shows score and contribution counts');
assert.match(css, /\.knowledge-medal-score strong \{[^}]*font-family:"Barlow Condensed","DIN Alternate","Arial Narrow",sans-serif/, 'podium score uses the dashboard metric number font');
assert.match(css, /\.knowledge-medal-tooltip[^\n]*visibility:hidden/, 'podium metrics tooltip is hidden until hover or focus');

context.renderLeaders([
  {username:'one'}, {username:'two'}, {username:'three'}, {username:'qsz',full_name:'',points:0},
]);
assert.match(elements.knowledgeLeaderboard.innerHTML, /<b title="qsz">qsz<\/b>/, 'missing names fall back to username without duplication');
assert.match(elements.knowledgeLeaderboard.innerHTML, /class="knowledge-row-metrics"><span class="knowledge-row-metric"><small>知识数<\/small><strong>0<\/strong><\/span><span class="knowledge-row-metric"><small>被检索数<\/small><strong>0<\/strong><\/span><span class="knowledge-row-metric"><small>点赞数<\/small><strong>0<\/strong><\/span><span class="knowledge-row-score"><small>得分<\/small><strong>0<i>分<\/i><\/strong>/, 'missing counts fall back to zero');
assert.match(css, /#view-knowledge-base \.knowledge-row-metrics \{[^}]*display:flex/, 'lower leaderboard metrics stay on one line');

assert.match(elements.knowledgePodium.innerHTML, /role="button" tabindex="0" data-knowledge-contributor="one"/);
assert.match(elements.knowledgeLeaderboard.innerHTML, /role="button" tabindex="0" data-knowledge-contributor="qsz"/);
context.renderLeaders([]);
assert.doesNotMatch(elements.knowledgePodium.innerHTML, /data-knowledge-contributor=/, 'empty podium is not clickable');
console.log('knowledge leaderboard name display and contributor controls: passed');

const championShell = css.match(/\.knowledge-podium-place-1:not\(\.is-empty\) \.knowledge-medal-shell \{([^}]+)\}/)[1];
assert.doesNotMatch(championShell, /perspective|rotate|skew/, 'champion medal stays front-facing without perspective tilt');
const championBackground = css.match(/\.knowledge-podium-place-1:not\(\.is-empty\) \.knowledge-medal-background \{([^}]+)\}/)[1];
assert.ok([...championBackground.matchAll(/drop-shadow\(([^ ]+)/g)].every(match => Number(match[1]) === 0), 'champion depth shadows remain horizontally centered');
