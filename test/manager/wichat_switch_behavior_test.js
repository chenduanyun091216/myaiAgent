const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const WiChatSync=require('../../static/manager/wichat/sync.js');
let source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
const renderStart=source.indexOf('  function renderMessages('),renderEnd=source.indexOf('  function openAttachmentPreview(',renderStart);
source=source.slice(0,renderStart)+`  function renderMessages(messages){window.renders.push(messages.map(message=>message.id));const box=document.getElementById('wichat-messages');box.innerHTML=messages.map(message=>'<article data-message-id="'+message.id+'">'+message.body+'</article>').join('');}\n`+source.slice(renderEnd);
source=source.replace(/\}\)\(\);\s*$/,'window.qa={state,selectConversation};})();');

const nodes=new Map(),timers=new Map();
let timerId=0,releaseMessages=null,listHtml='';
const listItems=['a','b'].map(id=>({dataset:{conversation:id},classList:{active:id==='a',toggle(name,on){if(name==='active')this.active=on;}}}));
const element=id=>{
  if(nodes.has(id))return nodes.get(id);
  const node={hidden:false,value:'',placeholder:'',textContent:'',innerHTML:'',disabled:false,
    classList:{toggle(){},add(){},remove(){},contains(){return false;}},
    querySelector:()=>null,querySelectorAll:()=>[],replaceChildren(){},addEventListener(){},setAttribute(){},removeAttribute(){}};
  if(id==='wichat-list'){node.querySelectorAll=selector=>selector==='[data-conversation]'?listItems:[];Object.defineProperty(node,'innerHTML',{get:()=>listHtml,set:value=>{listHtml=value;}});}
  if(id==='wichat-messages')node.querySelector=selector=>selector==='[data-message-id]'?(String(node.innerHTML).includes('data-message-id')?{}:null):null;
  nodes.set(id,node);return node;
};
const context={window:{renders:[]},URL,AbortController,AbortSignal,location:{origin:'http://localhost'},WiChatSync,CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},
  document:{getElementById:element,hidden:false,dispatchEvent(){},querySelector:()=>null},
  console:{warn(){}},
  setTimeout:(callback,ms)=>{const id=++timerId;timers.set(id,{callback,ms});return id;},
  clearTimeout:id=>timers.delete(id),
  EventSource:undefined,
  fetch:async url=>{
    if(url.endsWith('/messages/query'))return new Promise(resolve=>{releaseMessages=()=>resolve({ok:true,status:200,json:async()=>({messages:[{id:2,body:'new B'}],has_more:false})});});
    if(url.endsWith('/read'))return {ok:true,status:200,json:async()=>({success:true})};
    if(url.endsWith('/conversations'))return {ok:true,status:200,json:async()=>({conversations:context.window.qa.state.conversations,unread:0})};
    return {ok:true,status:200,json:async()=>({})};
  }};
vm.runInNewContext(source,context);

(async()=>{
  const {state,selectConversation}=context.window.qa;
  const list=element('wichat-list'),box=element('wichat-messages'),title=element('wichat-conversation-title');
  state.user={username:'me'};
  state.conversations=[{id:'a',kind:'direct',title:'Alice',avatar_users:[{username:'alice',full_name:'Alice'}]},{id:'b',kind:'direct',title:'Bob',avatar_users:[{username:'bob',full_name:'Bob'}]}];
  state.current='a';state.historyLoaded=true;state.messages=[{id:1,body:'old A'}];
  box.innerHTML='<article data-message-id="1">old A</article>';
  const keptListHtml='<button data-conversation="a" class="active"></button><button data-conversation="b"></button>';
  list.innerHTML=keptListHtml;
  const pending=selectConversation('b');
  assert.equal(state.current,'b');
  assert.equal(title.textContent,'Bob','switching updates the conversation title');
  assert.equal(listHtml,keptListHtml,'switching does not rebuild the conversation list');
  assert.equal(listItems[0].classList.active,false,'the previous conversation card loses its active state');
  assert.equal(listItems[1].classList.active,true,'the selected conversation card becomes active');
  assert.match(box.innerHTML,/old A/,'a fast switch keeps the previous history visible instead of flashing a loading state');
  const loadingTimer=[...timers.values()].find(timer=>timer.ms===180);
  assert.ok(loadingTimer,'a slow history request arms the delayed loading state');
  loadingTimer.callback();
  assert.match(box.innerHTML,/正在加载聊天记录/,'a slow switch still shows the loading state');
  releaseMessages();
  await pending;
  assert.match(box.innerHTML,/new B/,'the new conversation history replaces the previous records');
  assert.deepEqual(context.window.renders.at(-1),[2]);
  console.log('PASS WiChat conversation switching: in-place selection, no blank flash, delayed loading state');
})().catch(error=>{console.error(error);process.exitCode=1;});
