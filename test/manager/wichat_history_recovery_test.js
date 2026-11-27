const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const WiChatSync=require('../../static/manager/wichat/sync.js');
let source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
const start=source.indexOf('  function renderMessages('),end=source.indexOf('  function openAttachmentPreview(',start);
source=source.slice(0,start)+'  function renderMessages(messages){window.renders.push(messages.map(message=>message.id));}\n'+source.slice(end);
source=source.replace(/\}\)\(\);\s*$/, 'window.qa={state,sendMessage,refresh,loadMessagesForCurrent,api,startEvents,startPolling,saveOutgoingMessage,submitForward};})();');
function harness(handler,timers={}){
  const nodes=new Map(),requests=[],calls=[];
  const element=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,value:'',textContent:'',innerHTML:'',classList:{toggle(){},add(){},remove(){}},querySelector:()=>null,querySelectorAll:()=>[],addEventListener(){}});return nodes.get(id);};
  const context={window:{renders:[]},URL,AbortController,AbortSignal,setTimeout:(fn,ms)=>setTimeout(fn,ms===2500?1:ms),clearTimeout,location:{origin:'http://localhost'},WiChatSync,document:{getElementById:element,hidden:false},console:{warn(){}},EventSource:undefined,crypto:require('node:crypto').webcrypto,
    ...timers,fetch:async(url,options)=>{requests.push(url);calls.push({url,options});const data=await handler(url,options);return data instanceof Response?data:{ok:true,json:async()=>data};}};
  vm.runInNewContext(source,context);
  const qa=context.window.qa;qa.state.user={username:'alice'};qa.state.current='chat';
  return {...qa,requests,calls,renders:context.window.renders,element,document:context.document};
}
const normal=url=>url.endsWith('/sync')?{cursor:1,events:[],has_more:false}:url.endsWith('/messages/query')?{messages:[{id:1,body:'history'}],has_more:false}:url.endsWith('/conversations')?{conversations:[],unread:0}:{success:true};
(async()=>{
  const writes=[];
  let releaseHistory;
  const historyGate=new Promise(resolve=>{releaseHistory=resolve;});
  const peer={id:'chat',kind:'direct',title:'普通会话'};
  const sequential=harness(async(url,options)=>{
    if(url.endsWith('/messages')){
      writes.push(JSON.parse(options.body).body);
      return {message_id:writes.length+1};
    }
    if(url.endsWith('/messages/query')){
      await historyGate;
      return {messages:writes.map((body,index)=>({id:index+2,body})),has_more:false};
    }
    if(url.endsWith('/conversations'))return {conversations:[peer]};
    return normal(url);
  });
  Object.assign(sequential.state,{conversations:[peer],conversationsLoaded:true,historyLoaded:true,messages:[{id:1}]});
  const input=sequential.element('wichat-input');
  input.value='第一条';
  const first=sequential.sendMessage();
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(sequential.requests.some(url=>url.endsWith('/messages/query')));
  assert.equal(sequential.state.sending,false,'a slow history query must not hold the send lock');
  input.value='第二条';
  await sequential.sendMessage();
  assert.deepEqual(writes,['第一条','第二条']);
  releaseHistory();
  await first;
  await sequential.refresh(true);
  assert.deepEqual(Array.from(sequential.state.messages,m=>m.id),[1,2,3]);

  let releaseSync;
  const slowSync=harness(url=>url.endsWith('/sync')?new Promise(resolve=>{releaseSync=()=>resolve({cursor:1,events:[],has_more:false});}):normal(url));
  const opening=slowSync.refresh(true);
  while(!releaseSync)await new Promise(resolve=>setImmediate(resolve));
  assert.equal(slowSync.state.conversationsLoaded,true,'conversation list renders before sync bootstrap completes');
  assert.equal(slowSync.state.messages.length,1,'history renders before sync bootstrap completes');
  releaseSync();await opening;

  let fail=2;
  const q=harness(url=>{if(url.endsWith('/messages/query')&&fail){fail--;throw new Error('temporary failure');}return normal(url);});
  await q.refresh(true);
  assert.equal(q.state.messages.length,0);
  await q.refresh(true,false,true);
  assert.equal(q.state.messages.length,1,'poll with no new events retries failed initial history');
  const reads=q.requests.filter(url=>url.endsWith('/messages/query')).length;
  await q.refresh(true,false,true);
  assert.equal(q.requests.filter(url=>url.endsWith('/messages/query')).length,reads,'loaded history is not fetched on every quiet poll');

  let listFail=2;
  const list=harness(url=>{if(url.endsWith('/conversations')&&listFail){listFail--;throw new Error('list unavailable');}return normal(url);});
  await list.refresh(true);
  assert.equal(list.state.conversationsLoadError,true,'a failed initial conversation list exposes an error state');
  assert.match(list.element('wichat-list').innerHTML,/会话列表加载失败/,'the empty conversation list shows a retrying status instead of a blank list');
  await list.refresh(true,false,true);
  assert.equal(list.requests.filter(url=>url.endsWith('/conversations')).length,4,'quiet polling retries the failed list and confirms its empty response');
  assert.equal(list.state.conversationsLoaded,true);
  assert.equal(list.state.conversationsLoadError,false,'a successful list retry clears the error state');
  assert.match(list.element('wichat-list').innerHTML,/暂无会话/,'a successful empty list returns to the normal empty state');

  const initialEmpty=harness(normal);
  initialEmpty.state.current='';
  initialEmpty.element('wichat-list').innerHTML='正在加载会话…';
  await initialEmpty.refresh(true);
  assert.equal(initialEmpty.requests.filter(url=>url.endsWith('/conversations')).length,2,'an empty initial conversation response is confirmed with one retry');
  assert.equal(initialEmpty.state.conversationsLoaded,true,'a successful initial empty list completes loading');
  assert.match(initialEmpty.element('wichat-list').innerHTML,/暂无会话/,'a successful initial empty list replaces the loading placeholder');

  let emptyConversationRead=true;
  const recoveredList=harness(url=>{
    if(url.endsWith('/conversations')){
      if(emptyConversationRead){emptyConversationRead=false;return {conversations:[],unread:0};}
      return {conversations:[{id:'chat',kind:'group',title:'已存在会话',avatar_users:[]}],unread:0};
    }
    return normal(url);
  });
  recoveredList.state.current='';
  await recoveredList.refresh(true);
  assert.equal(recoveredList.requests.filter(url=>url.endsWith('/conversations')).length,2,'a first empty response triggers exactly one confirming request');
  assert.equal(recoveredList.state.conversations[0]?.id,'chat','the confirming response restores existing conversations');

  const bootstrap=harness(url=>{if(url.endsWith('/sync'))throw new Error('sync temporarily unavailable');return normal(url);});
  await bootstrap.refresh(true);
  assert.equal(bootstrap.state.messages.length,1,'sync bootstrap failure must not block history');
  assert.ok(bootstrap.requests.some(url=>url.endsWith('/conversations')),'sync bootstrap failure must not block list');

  let syncFail=false;
  const afterBootstrap=harness(url=>{if(url.endsWith('/sync')&&syncFail)throw new Error('sync server error');return normal(url);});
  await afterBootstrap.refresh(true);
  syncFail=true;
  afterBootstrap.state.historyLoaded=false;
  afterBootstrap.state.messages=[];
  await afterBootstrap.refresh(true,false,true);
  assert.equal(afterBootstrap.state.messages.length,1,'sync failure after bootstrap still retries missing history');
  assert.ok(afterBootstrap.requests.filter(url=>url.endsWith('/conversations')).length>=2,'sync failure after bootstrap still refreshes conversations');

  let malformedSync=false;
  const malformedAfterBootstrap=harness((url,options)=>{
    if(url.endsWith('/sync'))return malformedSync?{}:normal(url);
    if(url.endsWith('/messages/query'))return JSON.parse(options.body||'{}').after?{messages:[{id:2,body:'new'}],has_more:false}:normal(url);
    return normal(url);
  });
  await malformedAfterBootstrap.refresh(true);
  malformedSync=true;
  await malformedAfterBootstrap.refresh(true,false,true);
  assert.ok(malformedAfterBootstrap.state.messages.some(message=>message.id===2),'malformed sync response cannot suppress direct message recovery');

  let partialFailure=false;
  const partial=harness((url,options)=>{
    if(url.endsWith('/sync')&&partialFailure)throw new Error('sync unavailable');
    if(url.endsWith('/messages/query')){
      const payload=JSON.parse(options.body||'{}');
      if(payload.ids&&partialFailure)throw new Error('old message check unavailable');
      if(payload.after)return {messages:[{id:2,body:'new'}],has_more:false};
    }
    return normal(url);
  });
  await partial.refresh(true);
  partialFailure=true;
  await partial.refresh(true,false,true);
  assert.ok(partial.state.messages.some(message=>message.id===2),'failed old-message reconciliation must not block new-message catch-up');
  assert.ok(partial.requests.filter(url=>url.endsWith('/conversations')).length>=2,'failed old-message reconciliation must not block list refresh');
  const checks=partial.calls.filter(call=>JSON.parse(call.options.body||'{}').ids).length;
  partialFailure=false;
  await partial.refresh(true,false,true);
  assert.ok(partial.calls.filter(call=>JSON.parse(call.options.body||'{}').ids).length>checks,'old-message reconciliation is retried after recovery');

  const empty=harness(url=>url.endsWith('/messages/query')?{messages:[],has_more:false}:normal(url));
  await empty.loadMessagesForCurrent(false,true,false);
  assert.equal(empty.renders.length,1,'first successful empty page renders an explicit empty state');

  const emptyWithPreview=harness(url=>url.endsWith('/messages/query')?{messages:[],has_more:false}:normal(url));
  emptyWithPreview.state.conversations=[{id:'chat',last_message:'已有历史记录'}];
  await assert.rejects(emptyWithPreview.loadMessagesForCurrent(),/已有聊天记录/,'an empty page cannot mark known non-empty history as loaded');
  assert.equal(emptyWithPreview.state.historyLoaded,false);
  assert.match(emptyWithPreview.element('wichat-messages').innerHTML,/加载失败/);

  const malformed=harness(url=>url.endsWith('/messages/query')?{}:normal(url));
  await assert.rejects(malformed.loadMessagesForCurrent(),/聊天记录/,'invalid response is not accepted as an empty history');

  let timeout,waiting,hang=true;
  const started=new Promise(resolve=>waiting=resolve);
  const timed=harness((url,options)=>{
    if(url.endsWith('/messages/query')&&hang)return new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>reject(new Error('aborted')));waiting();});
    if(url.endsWith('/conversations'))return {conversations:[{id:'chat',avatar_users:[]}]};
    return normal(url);
  },{setTimeout:(callback,ms)=>{if(ms===15000||ms===2500)timeout=callback;else{callback();}return 1;},clearTimeout(){}});
  const blocked=timed.refresh(true);await started;timeout();await new Promise(resolve=>setImmediate(resolve));timeout();await blocked;
  assert.match(timed.element('wichat-messages').innerHTML,/加载失败/);
  hang=false;await timed.refresh(true,false,true);
  assert.equal(timed.state.messages.length,1,'read timeout releases coordinator and permits recovery');

  let release;
  const stale=harness(async url=>{if(url.endsWith('/messages/query'))return new Promise(resolve=>release=resolve);return normal(url);});
  const pending=stale.loadMessagesForCurrent();
  stale.state.current='other';release({messages:[{id:1}],has_more:false});await pending;
  assert.equal(stale.state.messages.length,0,'stale history never appears in another conversation');

  const burst=harness((url, options)=>{
    const payload=JSON.parse(options.body||'{}');
    if(url.endsWith('/sync'))throw new Error('event sync unavailable');
    if(url.endsWith('/messages/query')){
      const first=payload.after?Number(payload.after)+1:72;
      return {messages:Array.from({length:102-first},(_,index)=>({id:first+index})),has_more:false};
    }
    return normal(url);
  });
  burst.state.historyLoaded=true;
  burst.state.messages=Array.from({length:30},(_,index)=>({id:index+1}));
  await burst.refresh(true,false,true);
  assert.equal(burst.state.messages.length,101,'fallback polls from the last loaded ID without gaps');

  let finishHidden;
  const hidden=harness(url=>url.endsWith('/messages/query')?new Promise(resolve=>{finishHidden=resolve;}):normal(url));
  const loading=hidden.loadMessagesForCurrent();
  hidden.document.hidden=true;
  hidden.element('wichat-window').hidden=true;
  finishHidden({messages:[{id:2}],has_more:false});
  await loading;
  assert.ok(!hidden.requests.some(url=>url.endsWith('/read')),'background responses do not mark messages read after the window closes');

  const reset=harness((url,options)=>{
    if(url.endsWith('/sync'))return JSON.parse(options.body).cursor==='-1'?{cursor:'4'}:{reset:true,cursor:'9'};
    return normal(url);
  });
  reset.element('wichat-window').hidden=true;
  await reset.refresh(false,false,true);
  assert.ok(!reset.requests.some(url=>url.endsWith('/messages/query')||url.endsWith('/read')),'reset does not read a closed WiChat conversation');

  const file=new Blob(['attachment']);
  let uploadResponse=new Response('<html>Payload Too Large</html>',{status:413});
  const uploadTimers=new Map();let uploadTimerId=0;
  const uploading=harness(url=>url.endsWith('/upload')?uploadResponse:{message_id:10},{
    FormData,setTimeout:(callback,ms)=>{uploadTimers.set(++uploadTimerId,{callback,ms});return uploadTimerId;},
    clearTimeout:id=>uploadTimers.delete(id),
  });
  const composeField={};
  uploading.element('wichat-pending').closest=selector=>selector==='.wichat-compose-field'?composeField:null;
  await assert.rejects(uploading.saveOutgoingMessage('chat','file',null,file),/服务器.*上传大小限制/);
  assert.equal(uploading.calls[0].options.uploadProgress.anchor,composeField,'progress sits outside the clipped composer field');
  assert.equal(uploading.calls.length,1,'a rejected upload never sends the message');

  uploadResponse=new Response('<html>Bad Gateway</html>',{status:502});
  await assert.rejects(uploading.saveOutgoingMessage('chat','file',null,file),/上传失败/);

  uploadResponse=new Promise((resolve,reject)=>{
    queueMicrotask(()=>{
      const signal=uploading.calls.at(-1).options.signal;
      signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
      const timer=[...uploadTimers.values()].find(item=>item.ms===15*60*1000);
      assert.ok(timer,'upload uses a separate timeout from message saving');
      timer.callback();
    });
  });
  await assert.rejects(uploading.saveOutgoingMessage('chat','file',null,file),/上传超时/);
  assert.equal(uploadTimers.size,0);
  uploadResponse=Response.json({file:{file_id:'uploaded-file'}});
  const uploaded=await uploading.saveOutgoingMessage('chat','file',null,file);
  assert.equal(uploaded.attachmentId,'uploaded-file');
  assert.equal(JSON.parse(uploading.calls.at(-1).options.body).attachment_id,'uploaded-file');

  let loseResponse=true;
  const sending=harness(url=>{
    if(loseResponse){loseResponse=false;throw new Error('response lost after commit');}
    return url.endsWith('/forward')?{forwarded:1}:{message_id:10};
  });
  await assert.rejects(sending.saveOutgoingMessage('chat','same draft',null,null),/response lost/);
  await sending.saveOutgoingMessage('chat','same draft',null,null);
  assert.equal(JSON.parse(sending.calls[0].options.body).client_id,JSON.parse(sending.calls[1].options.body).client_id);
  await sending.saveOutgoingMessage('chat','same draft',null,null);
  assert.notEqual(JSON.parse(sending.calls[1].options.body).client_id,JSON.parse(sending.calls[2].options.body).client_id);
  loseResponse=true;
  await assert.rejects(sending.submitForward([10],['chat']),/response lost/);
  assert.equal(await sending.submitForward([10],['chat']),1);
  assert.equal(JSON.parse(sending.calls[3].options.body).batch_id,JSON.parse(sending.calls[4].options.body).batch_id);

  const sources=[],scheduled=new Map();let timerId=0,offlineMessage=false;
  class FakeEventSource{
    constructor(url){this.url=url;this.listeners={};this.closed=false;sources.push(this);}
    addEventListener(name,callback){this.listeners[name]=callback;}
    close(){this.closed=true;}
  }
  const recovered=harness((url,options)=>{
    const payload=JSON.parse(options.body||'{}');
    if(url.endsWith('/sync')&&payload.cursor==='-1')return {cursor:'4',events:[],has_more:false};
    if(url.endsWith('/sync')&&payload.cursor==='4')return offlineMessage?{cursor:'5',events:[{revision:'5',kind:'send',conversation_id:'chat',message_ids:[2]}],has_more:false}:{cursor:'4',events:[],has_more:false};
    if(url.endsWith('/chat/messages/query')&&payload.after==='1')return {messages:offlineMessage?[{id:2,body:'sent while disconnected'}]:[],has_more:false};
    if(url.endsWith('/chat/messages/query'))return {messages:[{id:1,body:'before outage'}],has_more:false};
    if(url.endsWith('/conversations'))return {conversations:[{id:'chat',kind:'group',title:'聊天',avatar_users:[]}],unread:0};
    return normal(url);
  },{EventSource:FakeEventSource,setTimeout:(callback,ms)=>{const id=++timerId;scheduled.set(id,{callback,ms});return id;},clearTimeout:id=>scheduled.delete(id)});
  await recovered.refresh(true);
  assert.equal(sources.length,1,'initial sync opens the realtime stream');
  sources[0].onerror();
  const retry=[...scheduled.entries()].find(([,timer])=>timer.ms===30000);
  assert.ok(retry,'stream outage schedules a reconnect');
  scheduled.delete(retry[0]);retry[1].callback();
  assert.equal(sources.length,2,'reconnect opens a new realtime stream');
  offlineMessage=true;
  sources[1].listeners.ready();
  for(let attempt=0;attempt<20&&!recovered.calls.some(call=>call.url.endsWith('/sync')&&JSON.parse(call.options.body||'{}').cursor==='4');attempt++)await new Promise(resolve=>setTimeout(resolve,0));
  assert.ok(recovered.calls.some(call=>call.url.endsWith('/sync')&&JSON.parse(call.options.body||'{}').cursor==='4'),'reconnected stream reconciles from the last durable cursor');
  assert.ok(recovered.state.messages.some(message=>message.id===2),'message persisted during the outage is loaded after reconnect');
  for(let attempt=0;attempt<20&&recovered.state.messages.length<2;attempt++)await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(recovered.state.messages.length,2);
  recovered.startPolling();
  assert.ok([...scheduled.values()].some(timer=>timer.ms===15000),'a ready stream still gets a timely reconciliation poll');
  console.log('PASS WiChat initial history recovery, reconnect cursor catch-up, quiet polling, sync fallback and stale-response handling');
})().catch(error=>{console.error(error);process.exitCode=1;});
