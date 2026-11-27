function isManagerAbortError(error){return error&&(error.name==='AbortError'||/abort|terminated/i.test(String(error.message||'')));}
function stopManagerChat(){const run=managerChat.activeRuns.get(managerChat.currentId);if(!run)return;run.cancelRequested=true;run.controller.abort();}
let sendManagerChat;

function keepManagerChatResultContent(message,canonical){
 if(!message.result_tables?.length)return;
 message.display_content=message.content;
 if(typeof canonical==='string')message.content=canonical;
}

function markManagerChatSessionSaved(run, count) {
 const {session,userCode}=run;
 if(session.isDraft&&typeof session.database_search==='boolean')void saveManagerChatMode(session,userCode);
 session.isDraft=false;
 session.message_count=count||session.messages.length;
}

function finishManagerChatRun(run,streaming){
 const {session,message}=run;
 if(managerChat.activeRuns.get(session.session_id)===run)managerChat.activeRuns.delete(session.session_id);
 const current=managerChat.currentId===session.session_id;
 if(current){
  if(message.result_tables?.length||run.revealMarkdown){
   renderManagerChatStreamAnswer(run);
   renderManagerChatSessions();
   updateManagerChatSendButton(session);
  }else if(streaming)renderManagerChatWithoutAutoFollow();
  else finishManagerChatReveal(run);
 }else if(streaming)renderManagerChatSessions();
 message.elapsedSeconds=((performance.now()-run.startedAt)/1000).toFixed(2);
 if(current){
  syncManagerChatMetrics(message);
  renderManagerRagReferences(message);
 }
}
function managerChatUsesMarkdownTables(run){
 return run.mode==='search'&&['toolkit','agent'].includes(run.sqlMode);
}
function managerChatRevealSpeed(){
 const configuredSpeed=Number($('appManagerChatTokensPerSecond')?.value);
 return Number.isFinite(configuredSpeed)&&configuredSpeed>0?configuredSpeed:Number(managerChatTokensPerSecond)||10;
}
const revealManagerChat = async (content, message, run) => {
 content=String(content||'');
 const plan=managerChatUsesMarkdownTables(run)?managerChatTableRevealPlan(content,true):null;
 run.revealMarkdown=!!plan?.tables.length;
 const chars=run.revealMarkdown?managerChatRevealUnits(content,plan):Array.from(content),speed=managerChatRevealSpeed();
 message.content=''; message.thinking=false;message.revealing=!message.result_tables?.length&&!run.revealMarkdown;
 clearManagerChatProgress(run);
 if(message.result_tables?.length)renderManagerChatStreamAnswer(run);
 if(!chars.length)return;
 const startedAt=performance.now();let revealed=0,lastUpdate=startedAt;
 await new Promise((resolve,reject)=>{const reveal=now=>{if(run.cancelRequested){reject(new DOMException('Aborted','AbortError'));return;}const target=Math.min(chars.length,Math.floor((now-startedAt)*speed/1000));if(target>revealed&&(now-lastUpdate>=50||target===chars.length)){const chunk=chars.slice(revealed,target).join('');message.content+=chunk;revealed=target;lastUpdate=now;if(managerChat.currentId===run.session.session_id)if(message.result_tables?.length||run.revealMarkdown)renderManagerChatStreamAnswer(run);else updateManagerChatRevealDom(run,chunk);}if(revealed===chars.length){resolve();return;}requestAnimationFrame(reveal);};requestAnimationFrame(reveal);});
};
sendManagerChat=async function(){
 const text=$('managerChatInput').value.trim(),session=managerChatCurrent();
 if(session&&managerChat.activeRuns.has(session.session_id)){stopManagerChat();return;}
 if(!text||!session)return;
 session.messages=session.messages||[];session.messages.push({role:'user',content:text});
 if(session.session_name==='新对话')session.session_name=text.slice(0,18);
 $('managerChatInput').value='';
 const thinking={role:'assistant',content:'正在分析你的问题…',thinking:true},startedAt=performance.now(),controller=new AbortController(),run={controller,cancelRequested:false,startedAt,mode:managerChat.mode,sqlMode:managerChat.sqlMode,message:thinking,session,userCode:managerChat.userCode};
 run.freezeScroll=true;run.userMessageIndex=session.messages.length-1;managerChat.activeRuns.set(session.session_id,run);session.messages.push(thinking);renderManagerChat();scrollManagerChatToMessage(session,run.userMessageIndex);
 let canonical;
 try{
  const result=await api('/myai/apijson/sessions/chat',{method:'POST',signal:controller.signal,body:JSON.stringify({name_code:managerChat.userCode,session_id:session.session_id,session_name:session.session_name,mode:run.mode,...managerChatTurnSettings(run),content:text})});
  if(run.cancelRequested)throw new DOMException('Aborted','AbortError');
  thinking.result_tables=result.result_tables;
  thinking.result_overview=result.result_overview;
  canonical=result.content;
  await revealManagerChat(result.display_content??(result.content||'未返回内容'),thinking,run);
  thinking.rag_references=result.rag_references||[];markManagerChatSessionSaved(run,result.message_count);
 }catch(error){thinking.content=run.cancelRequested||isManagerAbortError(error)?(thinking.content&&thinking.content!=='正在分析你的问题…'?thinking.content+'（已停止生成）':'已停止生成'):'请求失败：'+error.message;thinking.thinking=false;
 }finally{
  thinking.revealing=false;
  keepManagerChatResultContent(thinking,canonical);
  finishManagerChatRun(run,false);
 }
};

async function sendManagerChatStream(){
 const text=$('managerChatInput').value.trim(),session=managerChatCurrent();
 if(session&&managerChat.activeRuns.has(session.session_id)){stopManagerChat();return;}
 if(!text||!session)return;
 session.messages=session.messages||[];session.messages.push({role:'user',content:text});
 if(session.session_name==='新对话')session.session_name=text.slice(0,18);
 $('managerChatInput').value='';
 const thinking={role:'assistant',content:managerChat.mode==='search'?'':'正在分析你的问题…',thinking:true},startedAt=performance.now(),controller=new AbortController(),run={controller,cancelRequested:false,startedAt,mode:managerChat.mode,sqlMode:managerChat.sqlMode,message:thinking,session,userCode:managerChat.userCode};
 run.freezeScroll=true;run.userMessageIndex=session.messages.length-1;managerChat.activeRuns.set(session.session_id,run);session.messages.push(thinking);renderManagerChat();scrollManagerChatToMessage(session,run.userMessageIndex);
 let pendingUnits=[],pendingIndex=0,receivedText='',queuedLength=0,revealTask,receivedAt,canonical;
 function queueText(content,complete=false){
  receivedText+=content;
  const plan=managerChatUsesMarkdownTables(run)?managerChatTableRevealPlan(receivedText,complete):null;
  const limit=plan?.limit??receivedText.length;
  if(limit>queuedLength){
   const units=plan?managerChatRevealUnits(receivedText,plan,queuedLength):Array.from(receivedText.slice(queuedLength));
   pendingUnits=pendingUnits.slice(pendingIndex).concat(units);
   pendingIndex=0;
   queuedLength=limit;
  }
  if(revealTask||pendingIndex===pendingUnits.length)return;
  const interval=50;
  const speed=managerChatRevealSpeed();
  let characterBudget=0;
  revealTask=(async()=>{
   while(pendingIndex<pendingUnits.length&&!run.cancelRequested){
    await new Promise(resolve=>setTimeout(resolve,interval));
    if(pendingIndex===pendingUnits.length||run.cancelRequested)break;
    characterBudget+=speed*interval/1000;
    const batchSize=Math.floor(characterBudget);
    if(batchSize<1)continue;
    characterBudget-=batchSize;
    const end=Math.min(pendingUnits.length,pendingIndex+batchSize);
    thinking.content+=pendingUnits.slice(pendingIndex,end).join('');
    pendingIndex=end;
    scheduleManagerChatStreamRender(run);
   }
   revealTask=null;
  })();
 }
 try{
  const response=await fetch('/myai/apijson/sessions/chat/stream',{method:'POST',credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({name_code:managerChat.userCode,session_id:session.session_id,session_name:session.session_name,mode:run.mode,...managerChatTurnSettings(run),content:text})});

  if(!response.ok||!response.body)throw new Error(`HTTP ${response.status}`);
  const reader=response.body.getReader(),decoder=new TextDecoder(),bufferState={text:''};
  const consume=raw=>{
   const type=(raw.match(/^event:\s*(.+)$/m)||[])[1]||'message',line=(raw.match(/^data:\s*(.+)$/m)||[])[1];
   if(!line)return;
   const payload=JSON.parse(line);
   if(type==='delta'||type==='replace'){
    const content=payload.content||'';
    if(type==='delta'&&!content)return;
    if(run.mode==='search'&&!run.answerStarted)clearManagerChatProgress(run);
    if(run.firstTokenAt==null&&content)run.firstTokenAt=performance.now();
    if(thinking.thinking)thinking.content='';
    thinking.thinking=false;
    if(type==='delta'){
     if(thinking.result_tables?.length){
      thinking.content+=content;
      scheduleManagerChatStreamRender(run);
     }else queueText(content);
    }else{
     pendingUnits=[];
     pendingIndex=0;
     receivedText=thinking.content;
     queuedLength=receivedText.length;
     thinking.rag_references=payload.rag_references||[];
     if(content.startsWith(thinking.content)){
      queueText(content.slice(thinking.content.length));
     }else{
      thinking.content=receivedText=content;
      queuedLength=content.length;
      scheduleManagerChatStreamRender(run);
     }
    }
   }else if(type==='result_tables'&&payload.tables?.length){
    if(!run.answerStarted)clearManagerChatProgress(run);
    thinking.thinking=false;
    thinking.result_tables=payload.tables;
    thinking.result_overview=payload.overview;
    renderManagerChatStreamAnswer(run);
   }else if(type==='progress'){appendManagerChatProgress(run,payload);}
   else if(type==='usage'){thinking.token_usage=payload;syncManagerChatMetrics(thinking);}
   else if(type==='error')throw new Error(payload.message||'流式请求失败');
   else if(type==='done'){canonical=payload.content;if(run.mode==='search'&&!run.answerStarted)clearManagerChatProgress(run);thinking.rag_references=payload.rag_references||[];thinking.sql_stats=payload.sql_stats;thinking.rag_stats=payload.rag_stats;thinking.token_usage=payload.token_usage||thinking.token_usage;thinking.generation_seconds=payload.generation_seconds;thinking.mode=run.mode;markManagerChatSessionSaved(run,payload.message_count);syncManagerChatMetrics(thinking);}
  };
  while(true){const part=await reader.read();if(part.done)break;bufferState.text+=decoder.decode(part.value,{stream:true});const events=bufferState.text.replace(/\r\n/g,'\n').split('\n\n');bufferState.text=events.pop()||'';events.forEach(consume);}
  bufferState.text+=decoder.decode();if(bufferState.text.trim())consume(bufferState.text.replace(/\r\n/g,'\n'));
  receivedAt=performance.now();
  if(!thinking.result_tables?.length)queueText('',true);
  if(!run.cancelRequested)await revealTask;
  if(run.cancelRequested)throw new DOMException('Aborted','AbortError');
  thinking.thinking=false;
 }catch(error){pendingUnits=[];pendingIndex=0;if(run.mode==='search'&&!run.answerStarted)clearManagerChatProgress(run);thinking.content=run.cancelRequested||isManagerAbortError(error)?(thinking.content&&thinking.content!=='正在分析你的问题…'?thinking.content+'（已停止生成）':'已停止生成'):'请求失败：'+error.message;thinking.thinking=false;
 }finally{
  if(run.renderTimer){clearTimeout(run.renderTimer);run.renderTimer=0;}
  if(thinking.generation_seconds==null&&run.firstTokenAt!=null){
   thinking.generation_seconds=(((receivedAt??performance.now())-run.firstTokenAt)/1000).toFixed(3);
  }
  keepManagerChatResultContent(thinking,canonical);
  finishManagerChatRun(run,true);
 }
 }
