const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
function harness(fetchImpl){
  const notices=[],elements=new Map([['wichat-input',{value:'测试问题'}],['wichat-pending',{closest:()=>({})}],['wichat-stop',{hidden:true}],['wichat-replying',{hidden:true}]]);
  const timers=new Map(),renders=[];let timerId=0;
  const state={current:'qa',user:{username:'qa'},messages:[],conversations:[],modelMode:'llm',pending:null,reply:null,draftByConversation:new Map(),pendingByConversation:new Map(),messageRefreshSequence:0};
  class FakeFormData{constructor(){this.values=[];}append(...value){this.values.push(value);}}
  const refreshes=[];
  const ctx={state,diagnoseWiChat(){},syncPersistedSendingMessage(){},isAbaoConversation:()=>false,syncGeneration:0,sendAttempts:new Map(),URL,location:{origin:'http://localhost'},AbortController,AbortSignal,TextDecoder,FormData:FakeFormData,crypto:require('node:crypto').webcrypto,performance:require('node:perf_hooks').performance,fetch:fetchImpl,window:{},$:id=>elements.get(id),esc:value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char])),notify:x=>notices.push(x),renderMessages:messages=>renders.push(messages.map(message=>({role:message.role,kind:message.kind,loading:message.loading,body:message.body,mode:message.mode,elapsed_seconds:message.elapsed_seconds,token_usage:message.token_usage,generation_seconds:message.generation_seconds}))),refresh:(...args)=>refreshes.push(args),pendingMatchesConversation:()=>true,updateModelChip(){},renderPending(){},scheduleLlmStreamRender(){},flushLlmStreamRender(){},requestAnimationFrame:callback=>{callback();return 1;},setTimeout:(fn,ms)=>{timers.set(++timerId,{fn,ms});return timerId;},clearTimeout:id=>timers.delete(id)};
  vm.createContext(ctx);
  vm.runInContext(source.slice(source.indexOf('  const api ='),source.indexOf('  const esc =')),ctx);
  vm.runInContext(source.slice(source.indexOf('  async function readSseStream'),source.indexOf('  function renderBodyHtml')),ctx);
  vm.runInContext(`${source.slice(source.indexOf('  function llmMetricsMarkup'),source.indexOf('  function setSelectionMode'))};globalThis.llmMetricsMarkup=llmMetricsMarkup;`,ctx);
  vm.runInContext(source.slice(source.indexOf('  function replacePendingFiles('),source.indexOf('  function removePendingFile(')),ctx);
  return {ctx,state,elements,notices,timers,renders,refreshes,fire:ms=>{const entry=[...timers.values()].find(t=>t.ms===ms);assert.ok(entry,`timer ${ms}`);entry.fn();}};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const stalled=signal=>new Promise((resolve,reject)=>{if(signal.aborted)return reject(new DOMException('aborted','AbortError'));signal.addEventListener('abort',()=>reject(new DOMException('aborted','AbortError')),{once:true});});
const saved=()=>({ok:true,json:async()=>({message_id:10})});
const frame=text=>new TextEncoder().encode(text);
function streamResponse(signal,frames,hang=false){let cancelled=false;return {ok:true,body:{getReader:()=>({read:async()=>frames.length?{value:frame(frames.shift()),done:false}:hang?stalled(signal):{done:true},cancel:async()=>{cancelled=true;},releaseLock(){assert.ok(cancelled);}})}};}
async function main(){
  const abao=harness((url,opts)=>url.endsWith('/messages')?Promise.resolve(saved()):stalled(opts.signal));
  abao.ctx.isAbaoConversation=()=>true;
  abao.ctx.abaoAnswerPayload=()=>({});
  const runAbao=abao.ctx.sendMessage();
  assert.equal(abao.elements.get('wichat-input').placeholder,'正在等待消息保存确认');
  await tick();
  assert.equal(abao.elements.get('wichat-input').placeholder,'已发送，A宝正在回复');
  await abao.ctx.sendMessage();
  assert.equal(abao.notices.at(-1),'已发送，A宝正在回复');
  abao.state.llmAbort();
  await runAbao;
  assert.equal(abao.state.sending,false);

  for(const mode of ['llm','search']){
    const h=harness((url,opts)=>url.includes('/messages')?Promise.resolve(saved()):stalled(opts.signal));h.state.modelMode=mode;
    const run=h.ctx.sendMessage();assert.equal(h.elements.get('wichat-input').value,'');assert.ok(h.renders.at(-1).some(message=>message.kind==='llm'&&message.loading),'the thinking bubble is rendered before network requests');await tick();assert.equal(h.elements.get('wichat-stop').hidden,false);h.fire(90000);await run;
    assert.equal(h.state.sending,false);assert.equal(h.state.llmStreaming,false);assert.equal(h.elements.get('wichat-stop').hidden,true);assert.match(h.notices.at(-1),/超时/);
    h.state.modelMode=mode;h.elements.get('wichat-input').value='重试问题';const again=h.ctx.sendMessage();await tick();h.state.llmAbort();await again;assert.match(h.notices.at(-1),/已停止/);assert.equal(h.state.sending,false);
  }
  for(const failure of ['idle','total','error','truncated']){
    const h=harness((url,opts)=>Promise.resolve(url.includes('/messages')?saved():streamResponse(opts.signal,[`event: delta\ndata: {"content":"部分回复"}\n\n`,...(failure==='error'?['event: error\ndata: {"message":"服务不可用"}\n\n']:[])],['idle','total'].includes(failure))));
    const run=h.ctx.sendMessage();await tick();if(failure==='idle')h.fire(90000);if(failure==='total')h.fire(300000);await run;
    assert.equal(h.state.sending,false);assert.equal(h.state.messages.at(-1).body,'部分回复');assert.equal(h.state.messages.at(-1).loading,false);assert.equal(h.timers.size,0);
    if(failure==='truncated')assert.match(h.notices.at(-1),/连接中断/);
  }
  const success=harness((url,opts)=>Promise.resolve(url.includes('/messages')?saved():streamResponse(opts.signal,['event: delta\ndata: {"content":"完成"}\n\nevent: usage\ndata: {"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}\n\nevent: done\ndata: {"token_usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15},"generation_seconds":0.5,"elapsed_seconds":1.2}\n\n'],true)));
  await success.ctx.sendMessage();assert.equal(success.state.sending,false);assert.equal(success.elements.get('wichat-input').value,'');assert.equal(success.notices.length,0);assert.equal(success.timers.size,0);assert.deepEqual(success.refreshes,[[true,false,true]],'finishing an AI stream immediately catches up durable message events');assert.deepEqual(JSON.parse(JSON.stringify(success.state.messages.at(-1).token_usage)),{prompt_tokens:10,completion_tokens:5,total_tokens:15});assert.equal(success.state.messages.at(-1).generation_seconds,0.5);assert.equal(success.state.messages.at(-1).elapsed_seconds,1.2);assert.equal(success.state.messages.at(-1).mode,'llm');const metrics=success.ctx.llmMetricsMarkup(success.state.messages.at(-1));assert.match(metrics,/耗时1\.20秒[\s\S]*Token15（入10\/出5）[\s\S]*生成10\.0tokens\/s/);
  const searchMetrics=success.ctx.llmMetricsMarkup({mode:'search',sql_stats:{tool_calls:2},rag_stats:{vector_queries:1,recall_hits:4},rag_references:[{},{}]});assert.match(searchMetrics,/SQL查询2次[\s\S]*向量查询1次[\s\S]*召回4条[\s\S]*引用2条/);
  const retrieval=harness((url,opts)=>Promise.resolve(url.includes('/messages')?saved():streamResponse(opts.signal,['event: delta\ndata: {"content":"检索完成"}\n\nevent: done\ndata: {"elapsed_seconds":1.4,"token_usage":{"prompt_tokens":8,"completion_tokens":4,"total_tokens":12},"sql_stats":{"tool_calls":2},"rag_stats":{"vector_queries":1,"recall_hits":4},"rag_references":[{},{}]}\n\n'],true)));retrieval.state.modelMode='search';await retrieval.ctx.sendMessage();assert.deepEqual(JSON.parse(JSON.stringify(retrieval.state.messages.at(-1).rag_stats)),{vector_queries:1,recall_hits:4});assert.equal(retrieval.state.messages.at(-1).rag_references.length,2);assert.match(retrieval.ctx.llmMetricsMarkup(retrieval.state.messages.at(-1)),/SQL查询2次[\s\S]*引用2条/);
  const requests=[],withAttachment=harness(async(url,opts)=>{requests.push({url,opts});if(url.endsWith('/upload'))return {ok:true,json:async()=>({file:{file_id:'file-1'}})};if(url.includes('/messages'))return saved();return streamResponse(opts.signal,['event: done\ndata: {}\n\n'],true);});
  withAttachment.state.pending=[{name:'scan.png'}];withAttachment.state.pendingConversationId='qa';withAttachment.state.pendingByConversation.set('qa',withAttachment.state.pending);await withAttachment.ctx.sendMessage();
  const userRequest=requests.find(item=>item.url.endsWith('/messages')),llmRequest=requests.find(item=>item.url.endsWith('/llm'));
  assert.ok(requests.some(item=>item.url.endsWith('/upload')));assert.equal(JSON.parse(userRequest.opts.body).attachment_id,'file-1');assert.equal(JSON.parse(llmRequest.opts.body).attachment_message_id,10);
  const saveHang=harness((url,opts)=>stalled(opts.signal));const saving=saveHang.ctx.sendMessage();await tick();saveHang.fire(30000);await saving;assert.equal(saveHang.state.sending,false);assert.match(saveHang.notices.at(-1),/保存超时/);
  console.log('PASS WiChat LLM idle/total/save timeout, Stop/retry, partial reply, SSE error/truncation/done cleanup');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
