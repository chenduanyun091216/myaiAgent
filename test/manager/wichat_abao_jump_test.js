const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const start = source.indexOf('  function renderAbaoBodyHtml(body){');
const end = source.indexOf('  function renderLlmAnswer(', start);
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const context = {esc, renderManagerMarkdown: value => esc(value).replace(/\n/g, '<br>')};
vm.createContext(context);
vm.runInContext(`${source.slice(start, end)}\nglobalThis.renderAbaoBodyHtml=renderAbaoBodyHtml;`, context);

const rendered = context.renderAbaoBodyHtml('今日推荐：经纬工作流。\n\n[快速打开：经纬工作流](/jxai/manager?view=workflow)');
assert.match(rendered, /今日推荐：经纬工作流。<br><br><button type="button" class="wichat-abao-jump" data-abao-view="workflow">快速打开：经纬工作流<\/button>/);

const unsafe = context.renderAbaoBodyHtml('<img src=x onerror=alert(1)>\n[打开外站](https://example.com)\n[未知页面](/jxai/manager?view=javascript)');
assert.doesNotMatch(unsafe, /<img /);
assert.doesNotMatch(unsafe, /<button/);
assert.match(unsafe, /&lt;img src=x onerror=alert\(1\)&gt;/);

const avatar = fs.readFileSync('static/manager/wichat/avatars/abao.png');
assert.deepEqual([...avatar.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10]);
assert.match(source, /user\?\.sender==='abao'\)\&\&preset==='abao'/);
const jumpHandler = source.split("\n").find(line => line.includes("closest('[data-abao-view]')"));
const calls = [];
const jumpContext = {
  initListener: (node,event,handler) => node.addEventListener(event,handler),
  $: () => ({addEventListener: (_, handler) => { jumpContext.click = handler; }}),
  switchView: (view, history, event) => { calls.push(['navigate', view, history, event]); return jumpContext.allowed; },
  closeWindow: immediate => calls.push(['close', immediate])
};
vm.runInNewContext(jumpHandler, jumpContext);
for (const view of ['dashboard','chat','agent-studio','workflow','template','knowledge-base','vector','files','data-distribution','common-tools','database-workbench','tools','help','app-config','users']) {
  const event = {target: {closest: () => ({dataset: {abaoView: view}})}};
  jumpContext.allowed = undefined;
  jumpContext.click(event);
  assert.deepEqual(calls.splice(0), [['navigate', view, true, event], ['close', true]], view);
}
jumpContext.allowed = false;
const denied = {target: {closest: () => ({dataset: {abaoView: 'users'}})}};
jumpContext.click(denied);
assert.deepEqual(calls.splice(0), [['navigate', 'users', true, denied]]);
jumpContext.click({target: {closest: () => null}});
assert.deepEqual(calls, []);
assert.match(source, /data-abao="\$\{c\.is_abao\?'true':'false'\}" draggable="\$\{c\.is_abao\?'false':'true'\}"/);
assert.match(source, /c\.is_abao\?'<span class="wichat-item-badge">AI个人助手<\/span>':''/);
assert.match(source, /if\(conversation\.is_abao\)return;/);
assert.match(source, /if\(conversation&&!conversation\.is_abao\)showConversationMenu/);
assert.match(source, /!isAbaoConversation\(\)&&input\.value==='\/'&&input\.selectionStart===1/);
assert.match(source, /!isAbaoConversation\(\)&&e\.key==='\/'&&/);

console.log('PASS A宝 slash shortcut exclusion, quick-jump rendering, list badge and operation guards, route allowlist, and avatar asset');
