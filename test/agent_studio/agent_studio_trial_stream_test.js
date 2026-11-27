const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const script=fs.readFileSync('static/manager/agent-studio/agent-studio.js','utf8');
const parser=script.slice(script.indexOf('  async function readWorkProgress('),script.indexOf('  function workProgressText('));
const binding=script.slice(script.indexOf("  el('agentStudioRun').addEventListener('click'"),script.indexOf("  el('agentStudioAnswer').addEventListener('click'"));

async function run(events,{switchAgent=false}={}){
  const nodes=new Map(),answers=[],statuses=[];
  let click,scheduled,reads=0,shownDuringStream=false;
  const el=id=>{
    if(!nodes.has(id))nodes.set(id,{value:'你好',disabled:false,scrollHeight:140,scrollTop:0,clientHeight:110,addEventListener(type,handler){click=handler;}});
    return nodes.get(id);
  };
  const chunks=events.map(event=>new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n'));
  const context=vm.createContext({
    TextDecoder,Uint8Array,activeAgentId:'1',trialRunSequence:0,base:'/api',el,
    getStudioAgent:()=>({agent_type:'dialogue'}),
    renderAgentAnswer:text=>answers.push(text),renderTrace(){},
    setText:(id,value)=>statuses.push([id,value]),
    setTimeout(callback){scheduled=callback;return 1;},clearTimeout(){scheduled=null;},
    fetch:async(url,options)=>{
      assert.equal(url,'/api/agents/1/run');
      assert.deepEqual(JSON.parse(options.body),{question:'你好',stream:true});
      return {ok:true,body:{getReader:()=>({
        async read(){
          if(reads===1){
            if(switchAgent){context.activeAgentId='2';context.trialRunSequence++;}
            scheduled?.();
            shownDuringStream=answers.includes('你好');
          }
          const value=chunks[reads++];return {value,done:!value};
        },async cancel(){},releaseLock(){},
      })}};
    },
  });
  vm.runInContext(parser+binding,context);
  await click();
  return {answers,statuses,nodes,shownDuringStream};
}

(async()=>{
  let result=await run([{type:'delta',content:'你好'},{type:'delta',content:' 世界'},{type:'complete',answer:'你好 世界',trace:[],run_id:'run',runtime_engine:'chat'}]);
  assert(result.shownDuringStream,'must render the first chunk before completion');
  assert.equal(result.answers.at(-1),'你好 世界');
  assert.equal(result.nodes.get('agentStudioRun').disabled,false);
  assert(result.statuses.some(([id,value])=>id==='agentStudioRunStatus'&&value==='运行完成'));
  result=await run([{type:'delta',content:'你好'},{type:'error',message:'模型连接断开'}]);
  assert.equal(result.answers.at(-1),'你好','stream errors preserve partial text');
  assert(result.statuses.some(([,value])=>value==='运行失败：模型连接断开'));
  result=await run([{type:'delta',content:'你好'},{type:'complete',answer:'旧智能体的回答'}],{switchAgent:true});
  assert(!result.answers.includes('你好'));
  assert(!result.answers.includes('旧智能体的回答'),'switching agents must ignore stale output');
  const html=fs.readFileSync('templates/manager/agent-studio.html','utf8');
  assert(!html.includes('agentStudioRuns'));
  assert(!html.includes('agentStudioRefreshRuns'));
  assert(script.includes('window.renderManagerMarkdown(text)'),'reuse the chat Markdown renderer');
  console.log('PASS Agent Studio trial streaming, partial errors, and stale output isolation');
})().catch(error=>{console.error(error);process.exitCode=1;});
