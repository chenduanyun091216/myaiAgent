const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const css = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
function functionSource(name) {
  const start = source.search(new RegExp(`  (?:async )?function ${name}\\(`));
  assert.ok(start >= 0);
  const end = source.indexOf('\n  function ', start + 1);
  const asyncEnd = source.indexOf('\n  async function ', start + 1);
  return source.slice(start, Math.min(...[end, asyncEnd].filter(index => index >= 0)));
}
function control(id, liked, count, heat) {
  return {
    dataset: {knowledgeLike:id, likeCount:String(count)}, pressed:String(liked), disabled:false,
    heat:{textContent:`热度 ${heat}`},
    getAttribute() { return this.pressed; },
    setAttribute(name, value) { this.pressed = value; },
    closest() { return {querySelector:() => this.heat}; },
  };
}
const controls = [control('one', false, 2, 4), control('one', false, 2, 4), control('two', true, 3, 7)];
let complete, requests = 0, refreshes = 0, errors = [];
const bursts = [];
const context = {
  esc:String, status:()=>'可检索', pendingLikes:new Set(),
  request:() => { requests++; return new Promise(resolve => {complete = resolve;}); },
  document:{querySelectorAll:() => controls}, $:id=>id==='knowledgeLikeDetail'?null:{hidden:true},
  loadHome:async()=>{refreshes++;}, showError:message=>errors.push(message), uiAlert:async message=>errors.push(message),
};
vm.createContext(context);
for (const name of ['isOwnKnowledge','likeMarkup','itemMarkup','toggleLike']) vm.runInContext(functionSource(name), context);
context.animateLike = (button, previousCount) => { bursts.push([button, previousCount]); };
(async () => {
  assert.match(css, /\.knowledge-results \.knowledge-result-list\s*\{[^}]*grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/, 'search results keep two readable desktop card columns');
  assert.match(css, /\.knowledge-hot-list\s*\{[^}]*grid-template-columns:repeat\(auto-fill,minmax\(180px,1fr\)\)/, 'popular knowledge fits three compact cards when space allows');
  assert.match(css, /@container knowledge-hot \(min-width:560px\)[^\n]*grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/, 'popular knowledge caps at three columns when the panel is wide enough');
  assert.match(css, /#knowledgeScopeList\s*\{[^}]*grid-template-columns:1fr/, 'scope drawers keep readable cards');
  assert.doesNotMatch(css, /counter-increment:knowledge-row/, 'reference cards have no list sequence numbers');
  assert.match(css, /\.knowledge-item::before\s*\{[^}]*height:3px/, 'cards use the reference category stripe');
  assert.match(css, /grid-auto-rows:max-content/, 'scrolling grids never shrink their cards');
  const html = context.itemMarkup({id:'one',title:'Example',liked:true,like_count:2});
  assert.match(html, /<article/);
  assert.match(html, /class="knowledge-item-format"/, 'attachment information stays visible');
  assert.match(context.itemMarkup({id:'dated',created_at:'2026-10-27 12:34:56'}), /<time datetime="2026-10-27">2026-10-27<\/time>/, 'card dates use the real creation date');
  assert.doesNotMatch(html, /<time/, 'missing dates are not fabricated');
  assert.match(html, /class="knowledge-item-go"/, 'cards expose the reference view action');
  assert.match(html, /class="knowledge-item-category"/, 'category has a separate visual label');
  assert.match(html, /class="knowledge-item-status"/, 'parsing state is separate from category');
  assert.match(context.itemMarkup({id:'file',file_id:'attachment',status:'failed'}), /data-status="failed"/, 'failed parsing remains visible');
  assert.match(context.itemMarkup({id:'file',file_id:'attachment'}), /含附件/, 'attachment information is preserved');
  assert.match(html, /aria-pressed="true"/);
  assert.match(html, /class="knowledge-like-heart"/);
  assert.match(html, /class="knowledge-like-count">2</);
  assert.match(context.likeMarkup(true, 3, true), /已点赞.*class="knowledge-like-count">3</);
  assert.match(html, /<\/button><div class="knowledge-item-metrics">[\s\S]*?<footer>/, 'like control must not be nested inside the preview button');
  context.managerCurrentUser = {username:'alice'};
  assert.match(context.itemMarkup({id:'own',created_by:'alice'}), /disabled title="不能给自己/);
  await context.toggleLike('own', {disabled:true});
  assert.equal(requests, 0);
  const first = context.toggleLike('one', controls[0]);
  await context.toggleLike('one', controls[1]);
  assert.equal(requests, 1, 'duplicate clicks must not toggle twice');
  assert.equal(controls[0].disabled, true);
  complete({liked:true}); await first;
  for (const button of controls.slice(0,2)) {
    assert.equal(button.pressed, 'true'); assert.equal(button.dataset.likeCount, '3');
    assert.equal(button.heat.textContent, '热度9');
  }
  assert.equal(controls[2].dataset.likeCount, '3');
  const second = context.toggleLike('one', controls[0]); complete({liked:false}); await second;
  assert.equal(controls[0].dataset.likeCount, '2');
  assert.equal(controls[0].heat.textContent, '热度4');
  assert.equal(refreshes, 2);
  assert.deepEqual(bursts, [[controls[0], 2]], 'only the clicked control bursts when the like succeeds');
  context.request = async () => {throw new Error('offline');};
  await context.toggleLike('one', controls[0]);
  assert.equal(controls[0].disabled, false);
  assert.equal(context.pendingLikes.size, 0);
  assert.equal(controls[0].dataset.likeCount, '2');
  assert.deepEqual(errors, ['offline']);
  assert.equal(bursts.length, 1, 'a failed request never celebrates a like');
  const handler = source.slice(source.indexOf("  $('view-knowledge-base').addEventListener('click'"), source.indexOf("  $('knowledgePreview').onclick"));
  const listeners = {}; let previews = 0, likes = 0;
  vm.runInNewContext(handler, {document:{addEventListener(){}},$:()=>({addEventListener:(name,fn)=>{listeners[name]=fn;}}),toggleLike:()=>{likes++;},openScope(){},openItem:()=>{previews++;}});
  listeners.click({target:{closest:selector=>selector==='[data-knowledge-like]'?{dataset:{knowledgeLike:'one'}}:selector==='[data-knowledge-item]'?{dataset:{knowledgeItem:'one'}}:null}});
  assert.equal(likes,1); assert.equal(previews,0, 'liking a card must not open its preview');
  console.log('knowledge card interaction regression: passed');
})().catch(error => {console.error(error);process.exitCode=1;});
