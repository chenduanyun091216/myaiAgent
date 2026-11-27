function initManagerChatControls(){const sessions=$('managerChatSessions');if(!sessions||$('managerChatBatchToggle'))return;const actions=document.createElement('div');actions.className='chat-session-actions';actions.innerHTML='<button id="managerChatBatchToggle" class="chat-batch-btn chat-new" type="button">批量操作</button>';sessions.after(actions);const selectAll=document.createElement('button');selectAll.type='button';selectAll.className='chat-select-all';selectAll.hidden=true;selectAll.style.cssText='display:block;margin:8px 0 0 auto;padding:5px 10px;border:1px solid #d3e1f5;border-radius:8px;color:#537098;background:#fff;font-size:11px;font-weight:700;cursor:pointer';selectAll.onclick=event=>{event.preventDefault();event.stopPropagation();const ids=managerChat.sessions.map(item=>item.session_id),allSelected=ids.length>0&&ids.every(id=>managerChat.selectedIds.includes(id));managerChat.selectedIds=allSelected?[]:ids;renderManagerChat();};sessions.append(selectAll);const syncSelectAll=()=>{const ids=managerChat.sessions.map(item=>item.session_id),allSelected=ids.length>0&&ids.every(id=>managerChat.selectedIds.includes(id));selectAll.hidden=!managerChat.batchMode||!ids.length;selectAll.textContent=allSelected?'取消全选':'全选';selectAll.setAttribute('aria-pressed',String(allSelected));if(selectAll.hidden)selectAll.style.display='none';else selectAll.style.display='block';if(!selectAll.isConnected)sessions.append(selectAll);};new MutationObserver(syncSelectAll).observe(sessions,{childList:true});syncSelectAll();}
const managerChatId=()=>`manager_${Date.now()}_${Math.random().toString(36).slice(2,8)}`;
function managerChatCurrent(){return managerChat.sessions.find(item=>item.session_id===managerChat.currentId);}
function applyManagerChatMode(session) {
  const defaultMode = managerChat.embedded ? document.body.dataset.defaultChatMode : managerChat.mode;
  const mode = session?.mode || (defaultMode === 'search_sql' && managerChat.embedded ? 'search' : defaultMode);
  managerChat.mode = mode === 'search' || (mode === 'agent' && !managerChat.embedded) ? mode : 'llm';
  managerChat.sqlMode = managerChatSqlMode;
  const databaseSearch = session?.database_search ?? (defaultMode === 'search_sql');
  const toggle = $('managerChatDatabaseSearch');
  if (toggle) toggle.checked = databaseSearch;
  if (session?.isDraft) {
    session.mode = managerChat.mode;
    session.database_search = databaseSearch;
  }
  void updateManagerChatSources();
}

let managerChatSourcesRequest = 0;
async function updateManagerChatSources() {
  const select = $('managerChatSource');
  if (!select || managerChat.embedded) return;
  const stamp = ++managerChatSourcesRequest;
  const session = managerChatCurrent();
  const mode = managerChat.mode;
  const purpose = mode === 'agent' ? 'agent' : mode === 'search' && $('managerChatDatabaseSearch').checked ? 'nl2sql' : '';
  select.hidden = !purpose;
  select.replaceChildren(new Option('选择业务数据源', ''));
  select.disabled = !purpose;
  if (!purpose || !session || !managerChat.userCode) return;
  try {
    const result = await api('/myai/apijson/manager/connections/data-source/options', {
      method: 'POST', body: JSON.stringify({purpose}),
    });
    if (stamp !== managerChatSourcesRequest) return;
    select.append(...result.items.map(item => new Option(item.name, item.id)));
    select.value = session.data_source_id || '';
    select.disabled = false;
  } catch (error) {
    if (stamp === managerChatSourcesRequest) select.options[0].text = '数据源加载失败';
  }
}

function managerChatTurnSettings(run) {
  const wantsDatabase = run.mode === 'search' && $('managerChatDatabaseSearch').checked;
  return {
    model: $(run.mode === 'agent' ? 'managerChatAgentModel' : 'managerChatModel')?.value || undefined,
    data_source_id: !managerChat.embedded && (wantsDatabase || run.mode === 'agent') ? $('managerChatSource').value || undefined : undefined,
    database_search: run.mode === 'search' ? wantsDatabase : undefined,
    structured_results: run.mode === 'search' ? true : undefined,
  };
}

function saveManagerChatMode(session, userCode) {
  const body = JSON.stringify({
    name_code: userCode, session_id: session.session_id, mode: session.mode,
    sql_mode: 'agent_nl2sql', database_search: session.database_search,
    ...(!managerChat.embedded ? {data_source_id: session.data_source_id || ''} : {}),
  });
  session.modeSave = (session.modeSave || Promise.resolve()).then(async () => {
    try {
      const result = await api('/myai/apijson/sessions/user/mode', {method: 'POST', body});
      if (!result.success) throw new Error('保存对话模式失败');
    } catch (error) {
      if (managerChat.userCode === userCode) uiAlert(error.message);
    }
  });
  return session.modeSave;
}

function persistManagerChatMode() {
  if (!managerChat.embedded) localStorage.setItem(managerChatModeStorage, managerChat.mode);
  const session = managerChatCurrent();
  if (!session) return;
  session.mode = managerChat.mode;
  session.sql_mode = managerChat.sqlMode;
  session.database_search = $('managerChatDatabaseSearch').checked;
  if (!session.isDraft) return saveManagerChatMode(session, managerChat.userCode);
}
async function managerChatRead(url,payload,timeoutMessage){const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),15000);try{return await api(url,{method:'POST',body:JSON.stringify(payload),signal:controller.signal});}catch(error){if(controller.signal.aborted)throw new Error(timeoutMessage);throw error;}finally{clearTimeout(timeout);}}
async function managerChatReadWithRetry(url,payload,timeoutMessage,attempts=2){for(let attempt=1;;attempt++){try{return await managerChatRead(url,payload,timeoutMessage);}catch(error){if(attempt>=attempts)throw error;await new Promise(resolve=>setTimeout(resolve,700));}}}
async function loadManagerChatMessages(){const session=managerChatCurrent();if(!session||session.isDraft||managerChat.activeRuns.has(session.session_id)||session.messagesLoaded||session.messagesLoading)return renderManagerChat();session.messagesLoading=true;session.messagesLoadError=false;renderManagerChat();try{const result=await managerChatRead('/myai/apijson/sessions/get',{session_id:session.session_id},'对话记录加载超时，请重新加载');if(result.success===false||!Array.isArray(result.messages))throw new Error('对话记录响应无效，请重新加载');const expectedCount=Number(result.message_count??session.message_count)||0;if(expectedCount>result.messages.length)throw new Error('对话记录未完整返回，请重新加载');session.messages=result.messages;session.message_count=Number(result.message_count??result.messages.length);session.messagesLoaded=true;}catch(e){session.messagesLoadError=true;session.messagesLoading=false;renderManagerChat();await uiAlert(e.message);}finally{session.messagesLoading=false;renderManagerChat();}}
async function initManagerChat(userCode){const sameUser=managerChat.userCode===userCode;if(sameUser&&managerChat.sessionsLoading)return;if(sameUser&&managerChat.sessionsLoaded){const session=managerChatCurrent();if(session&&!session.isDraft&&!session.messagesLoaded)await loadManagerChatMessages();return;}const previousSessions=sameUser?managerChat.sessions:[],previousId=sameUser?managerChat.currentId:'';if(!sameUser){managerChat.userCode=userCode;managerChat.sessions=[];managerChat.selectedIds=[];managerChat.batchMode=false;managerChat.currentId='';managerChat.sessionsLoaded=false;}managerChat.sessionsLoading=true;managerChat.sessionsLoadError=false;renderManagerChat();try{let result=await managerChatReadWithRetry('/myai/apijson/sessions/user/list',{name_code:userCode},'对话列表加载超时，请重新加载');if(result.success===false||!Array.isArray(result.sessions))throw new Error('对话列表响应无效，请重新加载');if(!result.sessions.length){await new Promise(resolve=>setTimeout(resolve,350));result=await managerChatReadWithRetry('/myai/apijson/sessions/user/list',{name_code:userCode},'对话列表加载超时，请重新加载');if(result.success===false||!Array.isArray(result.sessions))throw new Error('对话列表响应无效，请重新加载');}const previousById=new Map(previousSessions.map(item=>[item.session_id,item]));managerChat.sessions=[...result.sessions.map(item=>{const previous=previousById.get(item.session_id);return{...item,messages:previous?.messages||[],messagesLoaded:previous?.messagesLoaded===true};}),...previousSessions.filter(item=>item.isDraft)];managerChat.sessionsLoaded=true;const previousCurrent=previousSessions.find(item=>item.session_id===previousId);if(previousCurrent?.isDraft&&result.sessions.length&&!String($('managerChatInput')?.value||'').trim())managerChat.currentId=result.sessions[0].session_id;}catch(e){managerChat.sessionsLoaded=false;managerChat.sessionsLoadError=true;managerChat.sessionsLoading=false;renderManagerChat();Promise.resolve(uiAlert(e.message)).catch(()=>{});}finally{managerChat.sessionsLoading=false;}if(!managerChat.sessions.length)managerChat.sessions=[{session_id:managerChatId(),session_name:'新对话',message_count:0,messages:[],isDraft:true}];managerChat.currentId=managerChat.sessions.some(item=>item.session_id===previousId)?managerChat.currentId||previousId:managerChat.sessions[0].session_id;applyManagerChatMode(managerChatCurrent());renderManagerChat();await loadManagerChatMessages();}
async function setManagerChatPinned(sessionId, pinned) {
  const session = managerChat.sessions.find(item => item.session_id === sessionId);
  if (!session || session.isDraft || session.pinSaving) return;
  const userCode = managerChat.userCode;
  session.pinSaving = true;
  try {
    const result = await api('/myai/apijson/sessions/user/pin', {method: 'POST', body: JSON.stringify({session_id: sessionId, is_pinned: pinned})});
    if (!result.success) throw new Error(result.error || '保存置顶状态失败');
    if (managerChat.userCode !== userCode) return;
    session.is_pinned = Boolean(result.is_pinned);
    renderManagerChat();
  } catch (error) { if (managerChat.userCode === userCode) await uiAlert(error.message); }
  finally { session.pinSaving = false; }
}

let managerChatContextMenuCleanup = null;
function closeManagerChatContextMenu() { managerChatContextMenuCleanup?.(); managerChatContextMenuCleanup = null; }
function showManagerChatContextMenu(row, x, y) {
  closeManagerChatContextMenu();
  const session = managerChat.sessions.find(item => item.session_id === row.dataset.session);
  if (!session) return;
  const menu = document.createElement('div');
  menu.className = 'manager-chat-context-menu';
  menu.setAttribute('role', 'menu');
  menu.setAttribute('aria-label', '对话操作');
  if (menu.showPopover) menu.setAttribute('popover', 'manual');
  const entries = [
    [session.is_pinned ? '取消置顶' : '置顶', () => setManagerChatPinned(session.session_id, !session.is_pinned)],
    ['重命名', () => renameManagerChat(session.session_id)],
    ['删除', () => deleteManagerChat(session.session_id)],
  ];
  entries.forEach(([label, action], index) => {
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = label; button.setAttribute('role', 'menuitem');
    if (index === 0 && (session.isDraft || session.pinSaving)) { button.disabled = true; button.title = session.isDraft ? '发送消息后可置顶' : '正在保存置顶状态'; }
    if (index === 2) button.className = 'is-danger';
    button.onclick = () => { closeManagerChatContextMenu(); void action(); };
    menu.append(button);
  });
  $('shell').append(menu);
  menu.showPopover?.();
  const bounds = menu.getBoundingClientRect();
  menu.style.left = `${Math.max(4, Math.min(x, window.innerWidth - bounds.width - 4))}px`;
  menu.style.top = `${Math.max(4, Math.min(y, window.innerHeight - bounds.height - 4))}px`;
  const items = [...menu.querySelectorAll('button:not(:disabled)')];
  const dismiss = event => {
    if (event.type === 'pointerdown' && menu.contains(event.target)) return;
    if (event.type === 'keydown') {
      if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
        event.preventDefault();
        const index = items.indexOf(document.activeElement);
        items[event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus();
        return;
      }
      if (!['Escape', 'Tab'].includes(event.key)) return;
      if (event.key === 'Escape') event.preventDefault();
    }
    closeManagerChatContextMenu();
    if (event.type === 'keydown') row.focus();
  };
  managerChatContextMenuCleanup = () => {
    menu.remove();
    document.removeEventListener('pointerdown', dismiss);
    document.removeEventListener('keydown', dismiss);
    document.removeEventListener('scroll', dismiss, true);
    window.removeEventListener('resize', dismiss);
    window.removeEventListener('manager-cache-reset', dismiss);
  };
  document.addEventListener('pointerdown', dismiss);
  document.addEventListener('keydown', dismiss);
  document.addEventListener('scroll', dismiss, true);
  window.addEventListener('resize', dismiss);
  window.addEventListener('manager-cache-reset', dismiss);
  items[0]?.focus({preventScroll: true});
}

async function animateManagerChatInsert(sessionId) {
  const list = $('managerChatSessions');
  if (!list) return;
  list.scrollTop = 0;
  const row = [...list.querySelectorAll('[data-session]')].find(item => item.dataset.session === sessionId);
  if (!row?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  let animation;
  try {
    const style = getComputedStyle(row);
    const gap = parseFloat(getComputedStyle(list).rowGap) || 0;
    const margin = parseFloat(style.marginBottom) || 0;
    animation = row.animate([
      {height: '0px', minHeight: '0px', paddingTop: '0px', paddingBottom: '0px', marginBottom: `${margin - gap}px`, opacity: 0},
      {height: style.height, minHeight: '0px', paddingTop: style.paddingTop, paddingBottom: style.paddingBottom, marginBottom: `${margin}px`, opacity: 1},
    ], {duration: 400, easing: 'cubic-bezier(.22,1,.36,1)'});
    await animation.finished;
  } catch (_) {
    // The new conversation remains usable if its entrance animation is interrupted.
  } finally {
    animation?.cancel();
  }
}
function newManagerChat() {
  if (managerChat.embedded) applyManagerChatMode();
  const draft = {
    session_id: managerChatId(), session_name: '新对话', message_count: 0,
    messages: [], mode: managerChat.mode, sql_mode: managerChat.sqlMode, isDraft: true,
  };
  managerChat.sessions.unshift(draft);
  managerChat.currentId = draft.session_id;
  applyManagerChatMode(draft);
  renderManagerChat();
  void animateManagerChatInsert(draft.session_id);
  $('managerChatInput').focus();
}
async function renameManagerChat(sessionId){const session=managerChat.sessions.find(item=>item.session_id===sessionId);if(!session)return;const name=await uiPrompt('请输入新的对话名称',session.session_name||'新对话');if(name===false)return;const nextName=name.trim()||'未命名对话';try{if(!session.isDraft){const result=await api('/myai/apijson/sessions/user/rename',{method:'POST',body:JSON.stringify({name_code:managerChat.userCode,session_id:sessionId,session_name:nextName})});if(!result.success)throw new Error('重命名失败');}session.session_name=nextName;renderManagerChat();}catch(e){uiAlert(e.message);}}
async function animateManagerChatDelete(sessionId) {
  const list = $('managerChatSessions');
  const row = list && [...list.querySelectorAll('[data-session]')].find(item => item.dataset.session === sessionId);
  const collapseGap = row?.nextElementSibling?.matches?.('[data-session]') ? parseFloat(getComputedStyle(list).rowGap) || 0 : 0;
  await animateManagerCardDelete(row,{particleDuration:487.5,collapseGap});
}
async function deleteManagerChat(sessionId){const session=managerChat.sessions.find(item=>item.session_id===sessionId);if(!session||!await uiConfirm(`确认删除对话“${session.session_name||'新对话'}”吗？仅在没有其他对话引用时，该对话的上传附件也会从文件管理永久删除。`))return;try{const userCode=managerChat.userCode;let result;if(!session.isDraft)result=await api('/myai/apijson/sessions/user/delete',{method:'POST',body:JSON.stringify({name_code:userCode,session_id:sessionId})});if(result?.success===false)throw new Error(result.error||'删除失败');if(managerChat.userCode!==userCode)return;await animateManagerChatDelete(sessionId);if(managerChat.userCode!==userCode)return;managerChat.sessions=managerChat.sessions.filter(item=>item.session_id!==sessionId);managerChat.selectedIds=managerChat.selectedIds.filter(id=>id!==sessionId);if(!managerChat.sessions.length){newManagerChat();}else if(managerChat.currentId===sessionId){managerChat.currentId=managerChat.sessions[0].session_id;applyManagerChatMode(managerChatCurrent());renderManagerChat();loadManagerChatMessages();}else renderManagerChat();if(result?.attachment_delete_failures)await uiAlert(`对话已删除，但${result.attachment_delete_failures}个附件未能永久删除，请在文件管理中检查。`);}catch(e){uiAlert('删除对话失败：'+e.message);}}
async function deleteSelectedManagerChats(){
  const selected=managerChat.selectedIds.slice(),sessions=managerChat.sessions.filter(item=>selected.includes(item.session_id));
  if(!sessions.length)return;
  if(!await uiConfirm(`确认删除选中的${sessions.length}个对话吗？仅在没有其他对话引用时，上传附件也会从文件管理永久删除。`))return;
  const rows=[...$('managerChatSessions').querySelectorAll('[data-session]')].filter(row=>selected.includes(row.dataset.session));
  /* Each selected card dissolves independently; the delete requests run alongside the particles. */
  const motions=rows.map(row=>animateManagerCardDelete(row,{collapse:false}));
  const request=(async()=>{const results=[];for(const item of sessions.filter(item=>!item.isDraft)){const result=await api('/myai/apijson/sessions/user/delete',{method:'POST',body:JSON.stringify({name_code:managerChat.userCode,session_id:item.session_id})});if(result?.success===false)throw new Error(result.error||'删除失败');results.push(result);}return results;})().then(results=>({results}),error=>({error}));
  try{
    await Promise.all(motions);
    rows.forEach(row=>{row.style.display='none';});
    const outcome=await request;
    if(outcome.error)throw outcome.error;
    const results=outcome.results;
    managerChat.sessions=managerChat.sessions.filter(item=>!selected.includes(item.session_id));
    managerChat.selectedIds=[];managerChat.batchMode=false;
    if(!managerChat.sessions.length)newManagerChat();
    else{
      if(!managerChat.sessions.some(item=>item.session_id===managerChat.currentId)){
        managerChat.currentId=managerChat.sessions[0].session_id;
        applyManagerChatMode(managerChatCurrent());
      }
      renderManagerChat();
      loadManagerChatMessages();
    }
    const failures=results.reduce((total,result)=>total+(Number(result?.attachment_delete_failures)||0),0);
    if(failures)await uiAlert(`对话已删除，但${failures}个附件未能永久删除，请在文件管理中检查。`);
  }catch(e){
    rows.forEach(row=>{row.style.display='';});
    renderManagerChat();
    await uiAlert('批量删除失败：'+e.message);
  }finally{rows.forEach(row=>{row.style.display='';});}
}
