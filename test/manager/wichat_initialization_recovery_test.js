const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
const helpers=source.slice(source.indexOf('  let initializationCleanup='),source.indexOf('  function syncWiChatPopoverOverlay'));
const initializer=source.slice(source.indexOf('  window.initWiChat ='),source.indexOf('  window.editUserAvatar'));
const nodes=new Map(),timers=new Map();let nextTimer=0,fail=true,refreshes=0,pastes=0;
function node(id){if(!nodes.has(id))nodes.set(id,{hidden:false,value:'',listeners:[],getAttribute(){return '';},querySelector(){return node('child');},addEventListener(type,fn){this.listeners.push({type,fn});},removeEventListener(type,fn){this.listeners=this.listeners.filter(x=>x.type!==type||x.fn!==fn);}});return nodes.get(id);}
const noOp=()=>{};
const context={window:{addEventListener:noOp,removeEventListener:noOp,initAbaoInbox(){throw new Error('optional inbox');}},console:{warn:noOp},$:node,state:{initialized:false,user:null},petLayoutObserver:{},MutationObserver:undefined,document:node('document'),
 setTimeout(fn){timers.set(++nextTimer,fn);return nextTimer;},clearTimeout(id){timers.delete(id);},
 initWiChatPopoverOverlays:noOp,placePet:noOp,initDrag:noOp,composeHint:'',syncWiChatPetLayer:noOp,
 searchCurrentConversation:noOp,onListDragStart:noOp,onListDragOver:noOp,onListDrop:noOp,onListDragEnd:noOp,initComposeResize:noOp,renderHeaderAvatar:noOp,
 manageGroup:noOp,transfers:null,notify:noOp,onComposeInput:noOp,onComposeKeydown:noOp,uploadAbaoKnowledge:noOp,clearAbaoContext:noOp,sendMessage:noOp,onModelModeKeydown:noOp,
 bindFilePaste(input,add,listen){listen(input,'paste',()=>pastes++);},addPendingFiles:noOp,pasteCopiedFile:noOp,syncCaptureShortcutUi(){if(fail)throw new Error('injected late initialization failure');},toggleScreenshotMenu:noOp,showFavorites:noOp,manualRefresh:noOp,
 consumeWiChatReopen:()=>false,placeWindow:noOp,startPolling:noOp,stopPolling:noOp,refresh(){refreshes++;},
};
const attachments=fs.readFileSync('static/manager/chat/attachments.js','utf8');
vm.runInNewContext(attachments+helpers+initializer,context);
const user={id:1,username:'fixture'};
context.window.initWiChat(user);
assert.equal(context.state.initialized,false);
assert.equal([...nodes.values()].reduce((n,x)=>n+x.listeners.length,0),0,'partial bindings are rolled back');
assert.equal(timers.size,1,'initialization failure schedules a bounded retry');
assert.match(node('wichat-list').innerHTML,/初始化失败/);
fail=false;const retry=[...timers.values()][0];retry();
assert.equal(context.state.initialized,true);
assert.equal(refreshes,1);
assert.equal(node('wichat-input').listeners.filter(x=>x.type==='paste').length,1);
assert.equal(node('wichat-pet').onclick,null,'successful retry removes fallback launcher action');
const count=[...nodes.values()].reduce((n,x)=>n+x.listeners.length,0);
context.window.initWiChat(user);
assert.equal([...nodes.values()].reduce((n,x)=>n+x.listeners.length,0),count,'repeat initialization does not duplicate bindings');
assert.ok(context.window.getWiChatDiagnostics().some(x=>x.phase==='initialization-failed'));
assert.ok(!JSON.stringify(context.window.getWiChatDiagnostics()).includes('fixture'),'diagnostics contain no account identity');
console.log('PASS WiChat late initialization failure, rollback, retry, optional inbox isolation and diagnostic privacy');

let disconnected=0;
context.initWiChatPopoverOverlays=()=>context.initObserver({observe(){},disconnect(){disconnected++;}},node('overlay'),{});
context.state.initialized=false;fail=true;
context.window.initWiChat(user);
assert.equal(disconnected,1,'failed initialization disconnects its observers');
// A healthy initialization has no timer; each failed retry replaces the previous timer.
[...timers.values()][0]();
[...timers.values()][0]();
assert.equal(timers.size,0,'automatic initialization retries are bounded');
