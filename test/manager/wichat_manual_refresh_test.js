const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('templates/manager/wichat.html','utf8');
const indexHtml=fs.readFileSync('templates/manager/index.html','utf8');
const css=fs.readFileSync('static/manager/wichat/wichat.css','utf8');
let source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');

assert.match(indexHtml,/wichat\/wichat\.css\?v=[^" ]*-20261103-refresh-spacing-02/,'WiChat style cache key includes the refresh UI');
assert.match(indexHtml,/wichat\/wichat\.js\?v=[^" ]*-local-recovery-02/,'WiChat script cache key includes the refresh behavior');

assert.match(html,/<footer class="wichat-side-footer">\s*<button id="wichat-refresh" type="button" aria-label="刷新信息" data-tooltip="重新加载会话与聊天记录">[\s\S]*?<svg[\s\S]*?<\/svg><span class="wichat-refresh-label">刷新信息<\/span><\/button>\s*<\/footer>/,
  'hovering the refresh control exposes the recovery instructions as its tooltip');
assert.match(css,/\.wichat-side-footer\{[^}]*display:grid;[^}]*place-items:center;[^}]*min-height:68px;[^}]*padding-bottom:20px;[^}]*border:0/,
  'the refresh control keeps its existing footer geometry');
assert.match(css,/#wichat-refresh\[data-tooltip\]:hover::after[\s\S]*?focus-visible::after[\s\S]*?content:attr\(data-tooltip\)/,'the custom tooltip appears on hover and keyboard focus');
assert.match(css,/#wichat-refresh\{[^}]*display:inline-flex;[^}]*color:var\(--wichat-accent-dark,[^}]*background:transparent;/,
  'the refresh button uses the darker theme accent for its label and icon on a transparent background');
assert.match(css,/#wichat-refresh\[data-tooltip\]:hover::after[^}]*border:1px solid color-mix\(in srgb,var\(--wichat-accent,[^}]*background:color-mix\(in srgb,var\(--wichat-accent,/,
  'the tooltip border and surface are tinted by the current theme');
assert.match(css,/#wichat-refresh \.wichat-refresh-label\{font-size:11px/,
  'the refresh label uses small type');
assert.match(source,/initListener\(\$\('wichat-refresh'\),'click',manualRefresh\)/,
  'the refresh button runs local recovery');
const pollingSource=source.match(/function startPolling\(\)\{[\s\S]*?\n  \}/)?.[0]||'';
assert.match(pollingSource,/eventReady&&state\.conversationsLoaded[^\n]*\?15000/,
  'the automatic durable cursor check runs within 15 seconds while SSE is ready');

assert.match(source,/if\(consumeWiChatReopen\(\)\)openWindow\(\)/,'the authenticated WiChat initializer reopens the window');
const handler=source.slice(source.indexOf('  function manualRefresh()'),source.indexOf('  function consumeWiChatReopen()'));
let opened=0,stopped=0,settled=0;
const state={user:{id:7},conversationsLoaded:true,historyLoaded:true,messages:[{id:1}],draftByConversation:new Map([['chat','draft']])};
const context={state,diagnoseWiChat(){},notify(){},window:{WiChatWindowMotion:{settle(){settled++;}}},syncGeneration:1,syncCursor:5,syncSupported:false,needsReconcile:false,pollDelay:30000,listRetryDelay:12000,stopPolling(){stopped++;},openWindow(){opened++;}};
vm.runInNewContext(handler+'\nthis.refresh=manualRefresh;',context);
state.llmStreaming=true;context.refresh();assert.equal(opened,0);
state.llmStreaming=false;state.sending=true;context.refresh();assert.equal(opened,0);
state.sending=false;context.refresh();assert.equal(opened,1);assert.equal(stopped,1);assert.equal(settled,1);
assert.equal(state.conversationsLoaded,false);assert.equal(state.historyLoaded,false);
assert.equal(state.messages.length,1,'visible messages survive recovery');
assert.equal(state.draftByConversation.get('chat'),'draft','draft survives recovery');
assert.equal(context.syncCursor,null);assert.equal(context.syncGeneration,2);
assert.ok(!handler.includes('location.reload'),'recovery does not reload the page');
console.log('PASS WiChat local recovery preserves drafts and history and guards active sends');
