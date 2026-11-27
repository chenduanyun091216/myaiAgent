const renderManagerChatBase=renderManagerChat;
let managerChatProgressTimer=null;
function managerChatProgressMessage(){return managerChat.activeRuns.get(managerChat.currentId)?.message||null;}
function managerChatProgressDom(run){const current=managerChatCurrent(),index=current?.messages?.indexOf(run?.message),node=index==null||index<0?null:document.querySelectorAll('#managerChatMessages .chat-message')[index];return{node,content:node?.querySelector('.chat-message-content')};}
function updateManagerChatProgressDom(){const run=managerChat.activeRuns.get(managerChat.currentId),message=run?.message;if(!message)return;const {node}=managerChatProgressDom(run),bubble=node?.querySelector('.chat-bubble');if(run.mode==='search'){if(!run.answerStarted&&bubble)bubble.textContent=message.progressText||'';return;}const elapsed=((performance.now()-message.progressStartedAt)/1000).toFixed(1),phase=elapsed<2?'正在分析您的问题，获取用户意图':'正在组织答案';let progress=node?.querySelector('.chat-progress');if(node&&!progress){progress=document.createElement('div');progress.className='chat-progress';progress.innerHTML='<span class="chat-live-elapsed">用时'+elapsed+'秒</span>';node.querySelector('.chat-message-content')?.appendChild(progress);}if(message.thinking&&bubble)bubble.textContent=phase;if(progress){const timer=progress.querySelector('.chat-live-elapsed');if(timer)timer.textContent='用时'+elapsed+'秒';}message.progressText=phase;message.liveElapsed=elapsed;}
function appendManagerChatProgress(run,event){if(!run?.message||!event||!String(event.text||'').trim())return;run.message.progressText=String(event.text).trim().slice(0,240);if(managerChat.currentId===run.session?.session_id&&!run.answerStarted)updateManagerChatProgressDom();}
function clearManagerChatProgress(run){if(!run)return;run.answerStarted=true;run.message.progressText='';if(managerChat.currentId===run.session?.session_id){const {node}=managerChatProgressDom(run);const bubble=node?.querySelector('.chat-bubble');if(bubble)bubble.textContent='';stopManagerChatProgress();}}
function renderManagerChatProgress(){updateManagerChatProgressDom();}
function startManagerChatProgress(run){const message=run?.message;if(!message||run.progressStarted)return;run.progressStarted=true;if(!message.progressStartedAt)message.progressStartedAt=performance.now();message.progressText=run.mode==='search'?'':'正在分析您的问题，获取用户意图';message.liveElapsed='0.0';if(run.mode!=='search'&&!managerChatProgressTimer)managerChatProgressTimer=setInterval(()=>{if(managerChat.activeRuns.has(managerChat.currentId))updateManagerChatProgressDom();},250);}
function stopManagerChatProgress(){if(managerChatProgressTimer){clearInterval(managerChatProgressTimer);managerChatProgressTimer=null;}}
renderManagerChat=function(){const running=managerChat.activeRuns.has(managerChat.currentId),run=managerChat.activeRuns.get(managerChat.currentId);if(running&&!run?.answerStarted&&!run?.progressStarted)startManagerChatProgress(run);if((!running||run?.answerStarted)&&managerChatProgressTimer)stopManagerChatProgress();renderManagerChatBase();if(running&&!run?.answerStarted)updateManagerChatProgressDom();};
const managerChatBatchIcon='<svg class="chat-batch-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/></svg>',decorateManagerChatBatchButton=()=>{const button=$('managerChatBatchToggle');if(!button)return;const label=button.textContent.trim();button.innerHTML=managerChatBatchIcon+`<span>${label}</span>`;};
const renderManagerChatWithBatchIcon=renderManagerChat;renderManagerChat=function(){renderManagerChatWithBatchIcon();decorateManagerChatBatchButton();};decorateManagerChatBatchButton();
let managerChatStreamInteractionRun=null;
function beginManagerChatStreamInteraction(event){const target=event.target?.closest?.('.chat-table-scroll, .chat-code-copy, .chat-table-download'),messagesBox=$('managerChatMessages');if(!target||!messagesBox?.contains(event.target))return;const run=managerChat.activeRuns.get(managerChat.currentId);if(!run)return;run.deferRender=true;managerChatStreamInteractionRun=run;}
function endManagerChatStreamInteraction(){const run=managerChatStreamInteractionRun;managerChatStreamInteractionRun=null;if(!run)return;run.deferRender=false;scheduleManagerChatStreamRender(run);}
document.addEventListener?.('pointerdown',beginManagerChatStreamInteraction,true);
document.addEventListener?.('pointerup',endManagerChatStreamInteraction,true);
document.addEventListener?.('pointercancel',endManagerChatStreamInteraction,true);
function managerChatRevealBubble(run){
 if(!run.revealNode?.isConnected){
  run.revealNode=managerChatProgressDom(run).node;
  run.revealBubble=run.revealNode?.querySelector('.chat-bubble');
  run.revealText=null;
 }
 run.revealNode?.classList.remove('thinking');
 run.revealNode?.querySelector('.chat-progress')?.remove();
 return run.revealBubble;
}
function updateManagerChatRevealDom(run,chunk){
 const bubble=managerChatRevealBubble(run);if(!bubble)return;
 if(run.revealText){run.revealText.appendData(chunk);return;}
 bubble.classList.add('chat-revealing');
 bubble.textContent=run.message.content;
 run.revealText=bubble.firstChild;
}
function finishManagerChatReveal(run){
 stopManagerChatProgress();
 const bubble=managerChatRevealBubble(run);
 if(bubble){
  const selectionInBubble=()=>{const selection=document.getSelection();return selection?.rangeCount&&!selection.isCollapsed&&selection.getRangeAt(0).intersectsNode(bubble);};
  const renderAnswer=()=>{
   if(bubble.isConnected&&selectionInBubble())return;
   document.removeEventListener('selectionchange',renderAnswer);
   if(!bubble.isConnected)return;
   bubble.classList.remove('chat-revealing');
   bubble.classList.add('chat-markdown');
   bubble.innerHTML=renderManagerMarkdown(run.message.content,true);
  };
  if(selectionInBubble())document.addEventListener('selectionchange',renderAnswer);
  else renderAnswer();
  syncManagerChatMetrics(run.message);
 }
 renderManagerChatSessions();
 updateManagerChatSendButton(managerChatCurrent());
}
// Keep the browser's scroll anchors and existing selection in unchanged Markdown.
function updateManagerChatStreamChildren(parent,nextParent){
 const nextChildren=Array.from(nextParent.childNodes);
 nextChildren.forEach((next,index)=>{
  const current=parent.childNodes[index];
  if(!current)parent.appendChild(next);
  else if(!current.isEqualNode(next)){
   if(current.nodeType===3&&next.nodeType===3&&next.data.startsWith(current.data))current.appendData(next.data.slice(current.data.length));
   else if(current.nodeType===1&&next.nodeType===1&&current.cloneNode(false).isEqualNode(next.cloneNode(false)))updateManagerChatStreamChildren(current,next);
   else parent.replaceChild(next,current);
  }
 });
 while(parent.childNodes.length>nextChildren.length)parent.removeChild(parent.lastChild);
}
function renderManagerChatStreamBubble(bubble,content){
 const template=document.createElement('template');
 template.innerHTML=renderManagerMarkdown(content,true);
 updateManagerChatStreamChildren(bubble,template.content);
}
function renderManagerChatStreamAnswer(run){
 if(managerChat.currentId!==run.session.session_id)return;
 const messagesBox=$('managerChatMessages');
 let node=run.messageNode;
 if(!node?.isConnected){
  const index=run.session.messages.indexOf(run.message);
  node=index<0?null:messagesBox.querySelectorAll('.chat-message')[index];
  run.messageNode=node;
  run.messageBubble=node?.querySelector('.chat-bubble');
 }
 const bubble=run.messageBubble;
 if(!bubble)return;
 const followChatScroll=!run.freezeScroll&&messagesBox.scrollHeight-messagesBox.scrollTop-messagesBox.clientHeight<=24;
 node.classList.remove('thinking');
 bubble.classList.add('chat-markdown');
 const message=run.message;
 if(message.result_tables?.length){
  let text=bubble.querySelector(':scope > .chat-result-text');
  if(!text){
   bubble.innerHTML=renderManagerMarkdown(message.result_overview,true)+renderManagerChatResultTables(message.result_tables)+'<div class="chat-result-text"></div>';
   text=bubble.lastElementChild;
  }
  renderManagerChatStreamBubble(text,message.display_content??message.content);
 }else renderManagerChatStreamBubble(bubble,message.content);
 syncManagerChatMetrics(message);
 if(followChatScroll)messagesBox.scrollTop=messagesBox.scrollHeight;
}
function scheduleManagerChatStreamRender(run){
 if(run.renderTimer||run.deferRender)return;
 run.renderTimer=setTimeout(()=>{
  run.renderTimer=0;
  if(!run.deferRender)renderManagerChatStreamAnswer(run);
 },String(run.message.content||'').length>=8000?100:50);
}
function renderManagerChatWithoutAutoFollow(){const previous=managerChat.suppressAutoFollowOnce;managerChat.suppressAutoFollowOnce=true;try{renderManagerChat();}finally{managerChat.suppressAutoFollowOnce=previous;}}
function scrollManagerChatToMessage(session,index){requestAnimationFrame(()=>{if(managerChat.currentId!==session.session_id)return;const messagesBox=$('managerChatMessages'),message=messagesBox?.querySelectorAll('.chat-message')[index];if(!messagesBox||!message)return;messagesBox.scrollTop+=message.getBoundingClientRect().top-messagesBox.getBoundingClientRect().top;});}
function syncManagerChatMetrics(message){const session=managerChatCurrent();if(!session)return;const index=session.messages.indexOf(message),node=$('managerChatMessages')?.querySelectorAll('.chat-message')[index];if(index<0||!node)return;let metrics=node.querySelector('.chat-message-metrics');const markup=managerChatMetricMarkup(message);if(!markup){metrics?.remove();return;}if(!metrics){metrics=document.createElement('div');node.querySelector('.chat-message-content')?.appendChild(metrics);}metrics.outerHTML=markup;}
