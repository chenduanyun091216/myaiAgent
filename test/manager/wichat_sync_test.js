const assert=require('node:assert/strict');
const {merge,latest,order,serial}=require('../../static/manager/wichat/sync.js');
const history=Array.from({length:150},(_,i)=>({id:i+1,body:'old '+i}));
const page=Array.from({length:60},(_,i)=>({id:i+92,body:'new '+i}));
assert.equal(latest(history,page).length,151,'latest page retains older loaded history');
assert.equal(latest(history,page)[0].id,1);
assert.equal(merge(history,[{id:3,body:'changed'}],[3,4]).length,149,'only explicitly reconciled IDs may disappear');
assert.equal(merge(history,[{id:3,body:'changed'}])[2].body,'changed');
assert.equal(merge(history,[{id:150}]).length,150,'duplicate message is replaced');
const mixedTime=[
  {id:301,created_at:'19:39'},
  {id:302,created_at:'2026-11-04 18:42:00'},
  {id:303,created_at:'2026-11-04 18:40:00'},
];
assert.deepEqual(merge([],mixedTime).map(message=>message.id),[301,302,303],'mixed local and persisted timestamps never override message ID order');
const outOfOrder=[{id:307},{id:308},{id:293},{id:294},{id:305},{id:306}];
assert.deepEqual(order(outOfOrder).map(message=>message.id),[293,294,305,306,307,308],'render order repairs an already mixed history before appending messages');
assert.deepEqual(order([{id:'local-u-1'},{id:309},{id:'local-ai-1'},{id:308}]).map(message=>message.id),[308,309,'local-u-1','local-ai-1'],'optimistic messages stay after persisted messages while retaining pair order');
(async()=>{
  let running=0,max=0,count=0,release;
  const gate=new Promise(resolve=>release=resolve);
  const request=serial(async()=>{running++;max=Math.max(max,running);count++;if(count===1)await gate;running--;});
  const a=request({load:true,bottom:false,background:true});
  request({load:false,bottom:false,background:true});
  request({load:true,bottom:true,background:false});
  release();await a;
  assert.equal(max,1);assert.equal(count,2,'concurrent refresh requests coalesce');
  console.log('PASS WiChat history merge, deduplication, targeted removals and serial synchronization');
})().catch(error=>{console.error(error);process.exitCode=1;});

// Exercise the actual WiChat coordinator with HTTP/DOM boundaries replaced.
const fs=require('node:fs'),vm=require('node:vm');
let source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
const renderStart=source.indexOf('  function renderMessages('),renderEnd=source.indexOf('  function openAttachmentPreview(',renderStart);
source=source.slice(0,renderStart)+'  function renderMessages(){}\n'+source.slice(renderEnd);
source=source.replace(/\}\)\(\);\s*$/, 'window.qa={state,refresh,loadMessagesForCurrent};})();');
const nodes=new Map();
const element=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,value:'',textContent:'',classList:{toggle(){},add(){},remove(){}},querySelector:selector=>id==='wichat-messages'&&selector.startsWith('[data-message-id="')?{}:null,querySelectorAll:()=>[],addEventListener:()=>{}});return nodes.get(id);};
const requests=[];
let unread=0, through=null, inboxRefreshes=0;
const context={window:{refreshAbaoInbox:()=>{inboxRefreshes++;}},URL,AbortController,AbortSignal,location:{origin:'http://localhost'},WiChatSync:{merge,latest,serial},document:{getElementById:element,hidden:false},console,setTimeout,clearTimeout,EventSource:undefined,
  fetch:async (url,options={})=>{
    requests.push({url,options});
    if(url.includes('/sync'))return {ok:false,status:503,json:async()=>({error:'disabled'})};
    if(url.includes('/messages')){
      const query=JSON.parse(options.body);
      const messages=query.ids?history.filter(message=>String(query.ids).split(',').includes(String(message.id))):
        query.after?[]:[{id:91,body:'recent'}];
      return {ok:true,json:async()=>({messages,has_more:false})};
    }
    if(url.includes('/read'))return {ok:true,json:async()=>({success:true})};
    return {ok:true,json:async()=>({conversations:[{id:'old',kind:'direct',title:'Alice',last_message:'',unread,through_message_id:through}],unread,sync_cursor:null})};
  }};
vm.runInNewContext(source,context);
(async()=>{
  const {state,refresh}=context.window.qa;
  state.user={username:'alice'};state.current='old';state.messages=history.slice(0,90);state.hasOlder=true;state.conversationsLoaded=true;
  await refresh(true,false,true);
  assert.equal(state.messages.length,91,'actual refresh keeps old history');
  assert.ok(requests.some(({url,options})=>url.endsWith('/messages/query')&&JSON.parse(options.body).limit==='30'&&JSON.parse(options.body).mark_read==='false'),'latest page requests 30 messages in the JSON body');
  assert.equal(requests.filter(({url})=>url.endsWith('/conversations')).length,1,'one list request per full refresh');
  assert.equal(requests.filter(({url})=>url.endsWith('/read')).length,1);
  await refresh(true,false,true);
  assert.equal(requests.filter(({url})=>url.endsWith('/read')).length,1,'unchanged read position is not submitted twice');
  element('wichat-window').hidden=true;
  unread=1;through=92;
  await refresh(false,false,true);
  assert.equal(inboxRefreshes,1,'background WiChat sync refreshes the inbox when unread messages arrive');
  await refresh(false,false,true);
  assert.equal(inboxRefreshes,1,'unchanged unread messages do not trigger another inbox query');
  through=93;
  await refresh(false,false,true);
  assert.equal(inboxRefreshes,2,'a new unread boundary triggers refresh even if the count stays the same');
  console.log('PASS actual WiChat refresh: history preserved, one list request, no repeated read submission');
})().catch(error=>{console.error(error);process.exitCode=1;});
