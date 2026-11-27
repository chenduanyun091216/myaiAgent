const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
assert.ok(source.includes('async function readWiChatList('),'list reads need bounded fast recovery');
const helper=source.slice(source.indexOf('  async function readWiChatList('),source.indexOf('  let transfers,'));
function harness(responses){
 const calls=[],delays=[],events=[];let valid=true;
 const context={document:{hidden:false},diagnoseWiChat:(...args)=>events.push(args),setTimeout(fn,ms){delays.push(ms);queueMicrotask(fn);},api:async(path,options)=>{calls.push(options);const result=responses.shift();if(result instanceof Error)throw result;return result;}};
 vm.runInNewContext(helper,context);
 return {calls,delays,events,read:()=>context.readWiChatList('/conversations','conversations',{},()=>valid,true),invalidate(){valid=false;}};
}
(async()=>{
 const empty=harness([{conversations:[]},{conversations:[{id:1}]}]);
 assert.equal((await empty.read()).conversations.length,1);assert.deepEqual(empty.delays,[2500]);assert.deepEqual(empty.calls.map(x=>x.timeoutMs),[2500,15000]);
 const timeout=Object.assign(new Error('timeout'),{wichatTimeout:true});
 const stalled=harness([timeout,{conversations:[{id:1}]}]);await stalled.read();assert.equal(stalled.calls.length,2);assert.equal(stalled.delays.length,0,'a 2.5 second timeout retries immediately');
 const missing=harness([{},{}]);await assert.rejects(missing.read(),/响应无效/);assert.equal(missing.calls.length,2);
 const legitimate=harness([{conversations:[]},{conversations:[]}]);assert.equal((await legitimate.read()).conversations.length,0);assert.equal(legitimate.calls.length,2,'a confirmed empty account does not spin');
 const denied=harness([Object.assign(new Error('denied'),{status:403})]);await assert.rejects(denied.read());assert.equal(denied.calls.length,1);
 const stale=harness([{conversations:[]},{conversations:[{id:1}]}]);const task=stale.read();stale.invalidate();assert.equal(await task,null);assert.equal(stale.calls.length,1,'account/conversation changes suppress old retries');
 console.log('PASS WiChat bounded 2.5s empty/timeout recovery, invalid payload, authorization and stale-context guards');
})().catch(error=>{console.error(error);process.exitCode=1;});
