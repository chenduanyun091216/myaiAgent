const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const script = fs.readFileSync(path.join(__dirname, '../../static/manager/agent-studio/agent-studio.js'), 'utf8');
const start = script.indexOf('  async function readWorkProgress(');
const end = script.indexOf('  async function sendWorkMessage(', start);
function fakeElement(tagName) {
  return {tagName,children:[],attributes:{},dataset:{},append(...items){this.children.push(...items);},setAttribute(name,value){this.attributes[name]=value;},replaceChildren(...items){this.children=items;},querySelector(){return null;}};
}
const progressContent={children:[],append(...items){this.children.push(...items);}};
const progressRoot={children:[],querySelectorAll:selector=>selector==='.chat-message:not(.user)'?[{querySelector:()=>progressContent}]:[],append(...items){this.children.push(...items);},replaceChildren(...items){this.children=items;},querySelector(){return null;}};
const storage=new Map();
const context = vm.createContext({TextDecoder, Uint8Array, toolNames:{write_file:'修改项目文件'},workServerOnly:false,workAgent:{id:7},activeWorkConversationId:'conversation-2',requestAnimationFrame:callback=>callback(),document:{createElement:fakeElement},window:{sessionStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value)}},el:id=>progressRoot});
const progressSource=script.slice(start,end);
vm.runInContext(progressSource, context);

function response(text, step=1) {
  const bytes = new TextEncoder().encode(text);
  let offset=0;
  return {ok:true,body:{getReader:()=>({
    async read(){const value=bytes.slice(offset,offset+step);offset+=value.length;return {value,done:!value.length};},
    async cancel(){},releaseLock(){},
  })}};
}

(async()=>{
  const events=[];
  const result=await context.readWorkProgress(response(
    ': keep-alive\r\n\r\ndata: {"type":"progress","stage":"tool","path":"中文.txt"}\r\n\r\n'+
    'data: {"type":"complete","message":{"content":"完成"}}\n\n',
  ),event=>events.push(event));
  assert.equal(events.length,1);
  assert.equal(events[0].path,'中文.txt');
  assert.equal(result.message.content,'完成');
  await assert.rejects(context.readWorkProgress(response('data: {"type":"error","message":"执行失败"}\n\n'),()=>{}),/执行失败/);
  await assert.rejects(context.readWorkProgress(response('data: {"type":"progress"}\n\n'),()=>{}),/连接已中断/);
  assert.equal(context.workProgressText({stage:'tool',tool:'write_file',status:'running',path:'demo.txt'}),'正在执行 · 修改项目文件 · demo.txt');
  assert.match(context.workProgressText({stage:'tool',tool:'write_file',status:'completed',path:'demo.txt',bytes:123,provisional:true,elapsed_ms:24}),/已准备变更.*123字节.*0\.0秒/);
  assert.match(context.workProgressText({stage:'tool',tool:'move_file',status:'completed',path:'a.txt',destination:'archive/a.txt',affected_files:1}),/a\.txt → archive\/a\.txt/);
  assert.match(context.workProgressText({stage:'retry',reason:'源文件或文件夹不存在',next_call:2,max_calls:3,discarded_operations:1}),/第2\/3轮.*源文件或文件夹不存在.*已放弃1项.*尚未保存/);
  assert.match(context.workProgressText({stage:'queue',status:'completed',elapsed_ms:123}),/已获得项目工作区.*0\.1秒/);
  assert.match(context.workProgressText({stage:'context',engine:'chat',context_mode:'paths',workspace_files:4,history_messages:2,selected_files:0,elapsed_ms:12}),/本轮仅发送路径.*准备0\.0秒/);
  assert.match(context.workProgressText({stage:'model',status:'running',call:2,input_chars:800}),/请求消息800字符/);
  assert.match(context.workProgressText({stage:'model',status:'completed',call:2,elapsed_ms:1523,response_chars:400,input_tokens:90,output_tokens:33,total_tokens:123}),/1\.5秒.*400字符.*Token入90 \/ 出33 \/ 总计123/);
  assert.match(context.workProgressText({stage:'model',status:'completed',call:1,total_tokens:123}),/Token总计123/);
  assert(!context.workProgressText({stage:'model',status:'completed',call:1,elapsed_ms:10}).includes('Token'),'missing usage must not be fabricated');
  assert.match(context.workProgressText({stage:'context',engine:'chat',model:'test',workspace_files:4,workspace_directories:1,history_messages:2,selected_files:1,context_chars:200,file_paths:['README.md']}),/本轮提供1个文件正文（200字符）\n上下文文件：README.md/);
  assert.match(context.workProgressText({stage:'validating',status:'completed',operations_count:1,elapsed_ms:1500}),/校验通过.*1\.5秒/);
  assert.match(context.workProgressText({stage:'saving',status:'completed',created_files:2,modified_files:1,created_directories:1}),/已保存.*新增文件2个.*修改文件1个.*新增文件夹1个/);
  assert.match(context.workProgressText({stage:'sync',status:'running',direction:'output'}),/将任务结果写回本地项目/);
  const entries=[
    {event:{stage:'model',status:'running',call:1,input_chars:100},elapsed_ms:200},
    {event:{stage:'saving',status:'completed'},elapsed_ms:1300},
  ];
  progressRoot.querySelectorAll=selector=>selector==='.chat-message:not(.user)'?[{dataset:{workMessageId:'message-7'},querySelector:()=>progressContent}]:[];
  context.attachWorkProgressArchive(entries,0,7,'conversation-2');
  const archive=progressContent.children[0];
  assert.equal(archive.tagName,'details');
  assert.equal(archive.open,false,'completed process must be collapsed');
  assert.match(archive.children[0].textContent,/查看执行过程 · 2条 · 任务全程1\.3秒/);
  assert.equal(archive.children[1].children.length,2);
  const stored=JSON.parse(storage.get('jxai.agent-studio.work-progress.v1:7'));
  assert.equal(stored[0].message_id,'message-7');
  assert.equal(stored[0].entries[0].text,'正在请求模型 · 第1轮 · 请求消息100字符');
  assert(!JSON.stringify(stored).includes('input_chars'),'session archive stores displayed progress only');
  const restoredContent={children:[],append(...items){this.children.push(...items);}};
  context.restoreWorkProgressArchive(7,'conversation-2','message-7',restoredContent);
  assert.equal(restoredContent.children.length,1,'refresh should restore the session archive by message id');
  assert.equal(restoredContent.children[0].open,false,'restored process should remain collapsed');
  assert.equal(restoredContent.children[0].children[1].children.length,2);
  assert.match(script,/服务端耗时：从服务端开始处理（含工作区排队）到答复保存；不含页面前后的本地同步/);
  const render=script.slice(script.indexOf('  function renderWorkMessages('),script.indexOf('  async function loadWorkConversation('));
  vm.runInContext(render,context);
  context.renderWorkMessages([{id:'message-7',role:'assistant',content:'完成'}]);
  const renderedContent=progressRoot.children[0].children[1];
  const renderedArchive=renderedContent.children.find(item=>item.className==='agent-studio-work-progress-archive');
  assert(renderedArchive,'reloading the conversation should render the stored archive beside its message');
  assert.equal(renderedArchive.open,false);
  assert(!render.includes('agent-studio-work-trace-wrap'),'saved conversation must not render the temporary execution log');
  assert(script.includes('clearInterval(progressTimer);pending.remove()'));
  assert(script.includes('attachWorkProgressArchive(progressEntries,previousAssistantCount,agent.id,conversationId)'));
  assert(script.includes('restoreWorkProgressArchive(workAgent?.id,activeWorkConversationId,message.id,content)'));
  console.log('PASS work progress stream: fragmented UTF-8, errors, disconnect, collapsed archive');
})().catch(error=>{console.error(error);process.exitCode=1;});
