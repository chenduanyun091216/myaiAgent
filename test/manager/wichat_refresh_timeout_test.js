const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const WiChatSync = require('../../static/manager/wichat/sync.js');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const renderStart = source.indexOf('  function renderMessages(');
const renderEnd = source.indexOf('  function openAttachmentPreview(', renderStart);
const script = (source.slice(0, renderStart) + '  function renderMessages(){}\n' + source.slice(renderEnd))
  .replace(/\}\)\(\);\s*$/, 'window.qa={state,refresh};})();');

function harness(blockedPath, ignoreAbort=false) {
  let releaseLate;
  const nodes = new Map(), requests = [], timers = new Map();
  const element = id => {
    if (!nodes.has(id)) nodes.set(id, {
      hidden:false, value:'', innerHTML:'', scrollHeight:0, scrollTop:0, clientHeight:0,
      classList:{add(){}, remove(){}, toggle(){}}, setAttribute(){},
      querySelector:selector => selector === '[data-message-id="1"]' ? {} : null,
      querySelectorAll:() => [], addEventListener(){},
    });
    return nodes.get(id);
  };
  const location = new URL('http://localhost/jxai/manager');
  const context = vm.createContext({
    location, URL, Request, Response, Headers, AbortController, AbortSignal, WiChatSync,
    document:{getElementById:element, hidden:false}, console:{warn(){}},
    setTimeout(callback, ms) { const id = Symbol(); timers.set(id, {callback, ms}); return id; },
    clearTimeout(id) { timers.delete(id); },
    async fetch(input, options) {
      const request = new Request(new URL(typeof input === 'string' ? input : input.url, location), options || input);
      const endpoint = new URL(request.url).pathname.split('/').at(-1);
      requests.push({endpoint, signal:options?.signal ?? input.signal});
      if (endpoint === blockedPath) return new Promise((resolve, reject) => {
        releaseLate=()=>resolve(new Response(JSON.stringify({conversations:[]})));
        if(!ignoreAbort)request.signal.addEventListener('abort', () => reject(request.signal.reason), {once:true});
      });
      const data = {
        'session-crypto-key':{authenticated:true, key:'0123456789abcdef'},
        sync:{cursor:'1', events:[], has_more:false},
        query:{messages:[{id:1, body:'历史消息'}], has_more:false},
        conversations:{conversations:[{id:'chat', kind:'direct', title:'聊天', avatar_users:[]}], unread:0},
        read:{success:true},
      };
      return new Response(JSON.stringify(data[endpoint]));
    },
  });
  context.window = context.self = context;
  for (const name of ['core', 'enc-base64', 'cipher-core', 'aes']) {
    vm.runInContext(fs.readFileSync(`static/manager/vendor/crypto-js-4.2.0/${name}.js`, 'utf8'), context);
  }
  vm.runInContext(fs.readFileSync('static/manager/shared/response-crypto.js', 'utf8'), context);
  context.JxaiResponseCrypto.install('', true);
  vm.runInContext(script, context);
  const qa = context.qa;
  qa.state.user = {username:'alice'};
  qa.state.current = 'chat';
  element('wichat-list').innerHTML = '正在加载会话…';
  return {...qa, requests, timers, element, releaseLate:()=>releaseLate?.(), unblock() { blockedPath = null; }};
}

async function expire(q, endpoint, ms) {
  const pending = () => q.requests.find(request => request.endpoint === endpoint && !request.signal?.aborted);
  for (let attempt = 0; attempt < 30 && !pending(); attempt++) {
    await new Promise(resolve => setImmediate(resolve));
  }
  const request = pending();
  assert.ok(request?.signal, `${endpoint} must receive a cancellation signal`);
  const timer = [...q.timers.values()].find(item => item.ms === ms);
  assert.ok(timer, `${endpoint} must have a deadline`);
  timer.callback();
  if(ms===10000||endpoint!=='session-crypto-key')assert.equal(request.signal.aborted, true);
  await new Promise(resolve=>setImmediate(resolve));
}

test('a stalled session key request releases the initial refresh and can be retried', {timeout:2000}, async () => {
  const q = harness('session-crypto-key');
  const first = q.refresh(true);
  await expire(q, 'session-crypto-key', 2500);
  await expire(q, 'session-crypto-key', 10000);
  assert.equal(await first, false);
  assert.match(q.element('wichat-list').innerHTML, /会话列表加载失败/);
  q.unblock();
  assert.equal(await q.refresh(true, false, true), true);
  assert.equal(q.state.conversationsLoaded, true);
  assert.equal(q.state.messages[0].body, '历史消息');
});

test('a stalled read receipt releases refresh and can be retried safely', {timeout:2000}, async () => {
  const q = harness('read');
  const first = q.refresh(true, false, true);
  await expire(q, 'read', 15000);
  assert.equal(await first, false);
  assert.match(q.element('wichat-list').innerHTML, /data-conversation="chat"/);
  assert.equal(q.state.messages[0].body, '历史消息');
  q.unblock();
  assert.equal(await q.refresh(true, false, true), true);
  assert.equal(q.state.conversationsLoaded, true);
  assert.equal(q.state.messages[0].body, '历史消息');
  assert.equal(q.requests.filter(request => request.endpoint === 'read').length, 2);
});

test('first-page timeout retries at 2.5 seconds even if a fetch wrapper ignores cancellation', {timeout:2000}, async()=>{
  const q=harness('conversations',true);
  const first=q.refresh(true,false,true);
  for(let i=0;i<30&&!q.requests.some(item=>item.endpoint==='conversations');i++)await new Promise(resolve=>setImmediate(resolve));
  q.unblock();
  await expire(q,'conversations',2500);
  assert.equal(await first,true);
  assert.equal(q.requests.filter(item=>item.endpoint==='conversations').length,2);
  assert.equal(q.state.conversations[0].id,'chat');
  q.releaseLate();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(q.state.conversations[0].id,'chat','late empty response cannot replace a recovered list');
  assert.equal(q.state.messages[0].id,1);
});
