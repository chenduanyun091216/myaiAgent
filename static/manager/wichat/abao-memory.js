(() => {
  const $ = id => document.getElementById(id);
  const panel = $('abao-memory-panel');
  const open = $('abao-memory-open');
  if (!panel || !open) return;
  const card = panel.querySelector('.abao-memory-card');
  let closeTimer, knowledgeTimer, knowledgeRequest = 0, knowledgeOffset = 0, knowledgeSnapshot;
  const finishClose = () => {
    clearTimeout(closeTimer);
    if (!panel.classList.contains('is-closing')) return;
    if (panel.matches(':popover-open')) panel.hidePopover();
    panel.hidden = true;
    panel.classList.remove('is-closing');
    open.focus({preventScroll:true});
  };
  const closePanel = () => {
    if (panel.hidden || panel.classList.contains('is-closing')) return;
    clearTimeout(knowledgeTimer);
    knowledgeRequest++;
    panel.dispatchEvent(new Event('abao-memory-closing', {bubbles:true}));
    panel.querySelectorAll('.data-time-menu:popover-open').forEach(menu=>menu.hidePopover());
    panel.classList.add('is-closing');
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) finishClose();
    else closeTimer = setTimeout(finishClose, 620);
  };
  card.addEventListener('animationend',event=>{if(event.target===card&&event.animationName==='abao-memory-drawer-out')finishClose();});
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const icon = name => `<svg class="abao-memory-icon" aria-hidden="true"><use href="#abao-icon-${name}"/></svg>`;
  const empty = (name, text) => `<p class="abao-memory-empty">${icon(name)}<span>${text}</span></p>`;
  const endpoint = '/myai/apijson/manager/wichat/abao/memory/';
  const post = async (path, body={}) => {
    const response = await fetch(endpoint + path, {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const data = await response.json().catch(()=>({}));
    if (!response.ok || data.success === false) throw new Error(data.error || 'A宝记忆操作失败');
    return data;
  };
  const flash = text => { const node=document.createElement('div'); node.className='abao-memory-flash'; node.textContent=text; panel.querySelector('.abao-memory-card').prepend(node); setTimeout(()=>node.remove(),2600); };
  const timePicker = (prefix, value) => {const [hour,minute]=String(value||'00:00').split(':');const options=(length,selected)=>Array.from({length},(_,index)=>{const option=String(index).padStart(2,'0');return `<button type="button" class="data-time-option${option===selected?' is-selected':''}" data-time-value="${option}">${option}</button>`;}).join('');return `<div id="${prefix}TimePicker" class="data-time-picker"><div class="data-time-control"><input id="${prefix}DailyTime" type="text" value="${esc(value)}" readonly aria-label="静默时段" aria-haspopup="dialog" aria-expanded="false" aria-controls="${prefix}TimeMenu"></div><div id="${prefix}TimeMenu" class="data-time-menu hidden" popover="manual" role="dialog" aria-label="选择时间"><div class="data-time-menu-head"><span>选择时间</span><button id="${prefix}TimeClose" type="button" class="data-time-close" aria-label="关闭时间选择器">×</button></div><div class="data-time-columns"><div class="data-time-column"><span class="data-time-label">小时</span><div id="${prefix}HourOptions" class="data-time-options">${options(24,hour)}</div></div><div class="data-time-column"><span class="data-time-label">分钟</span><div id="${prefix}MinuteOptions" class="data-time-options">${options(60,minute)}</div></div></div></div></div>`;};
  function toggleQuietTimeMenu(prefix, visible) {
    const menu=$(`${prefix}TimeMenu`),input=$(`${prefix}DailyTime`);
    if(!menu||!input)return;
    input.setAttribute('aria-expanded',String(visible));
    if(visible){
      toggleQuietTimeMenu(prefix==='abaoQuietStart'?'abaoQuietEnd':'abaoQuietStart',false);
      menu.classList.remove('hidden');
      setDataTimeValue(prefix,input.value);
      if(typeof menu.showPopover==='function'&&!menu.matches(':popover-open'))menu.showPopover();
      positionDataTimeMenu(prefix);
    }else{
      if(typeof menu.hidePopover==='function'&&menu.matches(':popover-open'))menu.hidePopover();
      menu.classList.add('hidden');
    }
  }
  panel.addEventListener('keydown',event=>{
    if(event.target.matches('.data-time-control input')&&['Enter',' ','ArrowDown'].includes(event.key)){
      event.preventDefault();
      toggleQuietTimeMenu(event.target.id.replace('DailyTime',''),true);
    }
  });
  const category = {work:'工作事项',preference:'表达偏好',profile:'个人背景',project:'项目',reference:'资料说明'};
  const source = {manual:'手动添加',abao:'A宝私聊',activity:'常用功能统计',chat:'智能对话',wichat:'WiChat讨论',knowledge:'知识库检索',workflow:'工作流状态',scheduler:'调度任务状态'};
  const followStatus = {draft:'待确认时间',scheduled:'待跟进',waiting:'等待回复',sending:'发送中',sent:'本轮跟进结束',resolved:'已解决',paused:'已暂停',dismissed:'不再提醒'};
  const knowledgeStatus = {queued:'等待导入',processing:'知识消化中',completed:'可引用',failed:'导入失败',unknown:'状态已过期'};
  let conversationId='';
  document.addEventListener('wichat-conversation-change',event=>{
    const nextId=String(event.detail?.id||'');
    if(conversationId!==nextId)closePanel();
    conversationId=nextId;
  });
  function setTab(name) {
    clearTimeout(knowledgeTimer);
    knowledgeRequest++;
    panel.querySelectorAll('[data-memory-tab]').forEach(button=>{
      const active=button.dataset.memoryTab===name;
      button.classList.toggle('is-active',active);
      button.setAttribute('aria-selected',String(active));
    });
    panel.querySelectorAll('[data-memory-pane]').forEach(pane=>{pane.hidden=pane.dataset.memoryPane!==name;});
    if(name==='knowledge')loadKnowledge(0);
  }
  async function loadKnowledge(offset=knowledgeOffset) {
    clearTimeout(knowledgeTimer);
    knowledgeOffset=offset;
    const request=++knowledgeRequest, items=$('abao-knowledge-items');
    if(!items.textContent.trim())items.textContent='正在读取投喂资料…';
    try {
      const data=await post('../knowledge/list',{offset});
      if(request!==knowledgeRequest)return;
      if(!data.files.length&&offset>0)return loadKnowledge(Math.max(0,offset-20));
      const snapshot=JSON.stringify([offset,data.files,data.total]);
      if(knowledgeSnapshot!==snapshot){
        items.innerHTML=data.files.map(item=>{
        const active=['queued','processing'].includes(item.status);
        const retry=['failed','unknown'].includes(item.status);
        return `<article class="abao-memory-row"><small><span class="abao-memory-chip">${esc(knowledgeStatus[item.status]||item.status)}</span><span>${esc(item.created_at)}</span></small>
          <p>${esc(item.original_name)}</p>${item.error?`<span class="abao-memory-meta">${esc(item.error)}</span>`:''}
          ${active?'':`<div><button type="button" data-abao-knowledge-action="withdraw" data-file-id="${esc(item.file_id)}">撤回</button>${retry?`<button type="button" data-abao-knowledge-action="retry" data-file-id="${esc(item.file_id)}">重试导入</button>`:''}</div>`}
        </article>`;
        }).join('')||empty('memory','还没有投喂资料。');
        if(data.total>20)items.insertAdjacentHTML('beforeend',`<div class="abao-knowledge-pagination">
          <button type="button" data-abao-knowledge-page="${Math.max(0,offset-20)}" ${offset?'':'disabled'}>上一页</button>
          <button type="button" data-abao-knowledge-page="${offset+20}" ${offset+20<data.total?'':'disabled'}>下一页</button></div>`);
        knowledgeSnapshot=snapshot;
      }
      if(data.files.some(item=>['queued','processing'].includes(item.status)))knowledgeTimer=setTimeout(()=>loadKnowledge(),3000);
    } catch(error) {
      if(request===knowledgeRequest){knowledgeSnapshot=undefined;items.textContent=error.message;}
    }
  }
  document.addEventListener('abao-knowledge-changed',()=>{
    if(!panel.hidden&&!panel.classList.contains('is-closing')&&!$('abao-memory-pane-knowledge').hidden)loadKnowledge(0);
  });
  async function load() {
    const data = await post('list',{query:$('abao-memory-search').value,source_type:$('abao-memory-source').value});
    const activeFollowUp = item => ['scheduled','waiting','sending'].includes(item.status);
    $('abao-memory-items').innerHTML = `<h3>记忆内容</h3>${data.items.length ? data.items.map(item=>{
      const inactive=item.status==='inactive';
      return `<article class="abao-memory-row">
        <small><span class="abao-memory-chip" data-tone="accent">${icon('memory')}${esc(category[item.category]||item.category)}</span><span class="abao-memory-chip" data-tone="${inactive?'neutral':'accent'}">${inactive?'已暂停':'使用中'}</span></small>
        <p>${esc(item.content)}</p>
        <span class="abao-memory-meta">来源 ${esc(source[item.source_type]||item.source_type)}${item.file_name?` · 资料 ${esc(item.file_name)}`:''}${item.updated_at?` · 更新 ${esc(item.updated_at)}`:''}</span>
        ${item.source_excerpt?`<details><summary>来源说明</summary><p>${esc(item.source_excerpt)}</p></details>`:''}
        <div><button data-edit="${esc(item.id)}" data-version="${esc(item.version)}">编辑</button><button data-memory-status="${inactive?'active':'inactive'}" data-memory-id="${esc(item.id)}">${inactive?'恢复':'暂停使用'}</button><button data-delete="${esc(item.id)}">删除</button></div>
      </article>`;
    }).join('') : empty('memory','还没有记忆。你可以手动添加，或在对话中让A宝记住重要信息。')}`;
    $('abao-follow-up-items').innerHTML=data.follow_ups.length ? data.follow_ups.map(item=>`<article class="abao-memory-row">
      <small><span class="abao-memory-chip">${icon('followups')}${item.kind==='help_offer'?'常用功能帮助':'问题解决跟进'}</span><span class="abao-memory-chip" data-tone="${activeFollowUp(item)?'accent':'neutral'}">${esc(followStatus[item.status]||item.status)}</span></small>
      <p>${esc(item.topic)}</p>
      ${item.status==='draft'?'':`<span class="abao-memory-meta">下次检查（北京时间）${esc(item.remind_at?.replace('T',' ')||'—')}</span>`}
      <details ${item.status==='draft'?'open':''}><summary>${item.status==='draft'?'选择提醒时间':'重新安排'}</summary>
        <form class="abao-follow-up-time" data-follow-time="${esc(item.id)}"><label>北京时间<input name="remind_at" type="datetime-local" value="${esc(item.remind_at||'')}" required></label><button type="submit">确认时间</button></form>
      </details>
      <div>${item.status==='draft'?'':`<button data-follow-status="resolved" data-follow-id="${esc(item.id)}">已解决</button><button data-follow-status="paused" data-follow-id="${esc(item.id)}">暂停</button>`}<button data-follow-status="dismissed" data-follow-id="${esc(item.id)}">不再提醒</button></div>
    </article>`).join('') : empty('followups','还没有安排跟进。可在A宝对话中发送“跟进：要跟进的事情”。');
    $('abao-notification-items').innerHTML=data.notifications.length ? data.notifications.map(item=>`<article class="abao-memory-row" data-kind="failure">
      <small><span class="abao-memory-chip" data-tone="alert">${icon('notifications')}重试 ${esc(item.attempts)} 次</span><span>${esc(item.created_at||'')}</span></small>
      <p><strong>${esc(item.title)}</strong><br>${esc(item.reason)}</p>
      ${item.retryable===false?'':`<button data-retry-notification="${esc(item.id)}">重新发送</button>`}
    </article>`).join('') : empty('check','目前没有需要重试的通知。');
    const prefs=data.preferences, sources=prefs.sources;
    const labels={abao:'A宝私聊',activity:'常用功能统计',chat:'智能对话问题',wichat:'WiChat讨论',knowledge:'知识库检索',workflow:'工作流状态',scheduler:'调度任务状态'};
    $('abao-memory-preferences').innerHTML=`
      <section><h3>${icon('memory')}记忆来源</h3><p>默认启用所有记忆来源。关闭某来源后，A宝会停止新增采集并停止召回该来源的记忆；已保存内容可在“记忆”页签中单独删除。</p><div class="abao-memory-switches">${Object.entries(labels).map(([key,label])=>`<label><input type="checkbox" role="switch" data-source="${key}" ${sources[key]?'checked':''}><span class="textured-switch" aria-hidden="true"></span><span>${esc(label)}</span></label>`).join('')}</div></section>
      <section><h3>${icon('notifications')}提醒范围</h3><label class="abao-memory-reminders"><input type="checkbox" role="switch" data-reminders ${prefs.reminders_enabled?'checked':''}><span class="textured-switch" aria-hidden="true"></span><span>允许问题跟进和常用功能帮助邀约</span></label><label class="abao-memory-reminders"><input type="checkbox" role="switch" data-task-alerts ${prefs.task_alerts_enabled?'checked':''}><span class="textured-switch" aria-hidden="true"></span><span>接收工作流/调度失败通知</span></label></section>
      <section><h3>${icon('followups')}跟进时间与频率</h3><div class="abao-memory-quiet"><span>静默时段</span>${timePicker('abaoQuietStart',prefs.quiet_start)}<span>至</span>${timePicker('abaoQuietEnd',prefs.quiet_end)}</div><div class="abao-memory-frequency"><label><span>每天最多主动跟进</span><input type="number" min="1" max="10" data-daily-limit value="${esc(prefs.proactive_daily_limit)}"><span>条</span></label><label><span>同类问题间隔</span><input type="number" min="1" max="30" data-topic-gap value="${esc(prefs.topic_gap_days)}"><span>天</span></label><label><span>无回应最多跟进</span><input type="number" min="1" max="5" data-max-followups value="${esc(prefs.max_follow_ups)}"><span>次</span></label></div></section>
      <button type="button" data-save-preferences>保存设置</button>`;
  }
  async function openPanel(tab) {
    clearTimeout(closeTimer);panel.classList.remove('is-closing');panel.hidden=false;
    if(typeof panel.showPopover==='function'&&!panel.matches(':popover-open'))panel.showPopover();
    setTab(tab);
    try{await load();}catch(error){flash(error.message);}
  }
  open.addEventListener('click',()=>openPanel('memory'));
  document.addEventListener('click',event=>{if(event.target.closest('[data-abao-followups]'))openPanel('followups');});
  $('abao-memory-search').addEventListener('input',()=>{clearTimeout(panel.searchTimer);panel.searchTimer=setTimeout(()=>load().catch(error=>flash(error.message)),250);});
  $('abao-memory-source').addEventListener('change',()=>load().catch(error=>flash(error.message)));
  panel.addEventListener('click', async event=>{
    const timePicker=event.target.closest('.abao-memory-quiet .data-time-picker');
    if(timePicker){
      const prefix=timePicker.id.startsWith('abaoQuietStart')?'abaoQuietStart':'abaoQuietEnd';
      const option=event.target.closest('[data-time-value]');
      if(option){const parts=$(`${prefix}DailyTime`).value.split(':');parts[timePicker.querySelector('.data-time-column:nth-child(1) .data-time-options').contains(option)?0:1]=option.dataset.timeValue;setDataTimeValue(prefix,parts.join(':'));if(option.parentElement.id===`${prefix}MinuteOptions`)toggleQuietTimeMenu(prefix,false);return;}
      if(event.target.closest(`#${prefix}TimeClose`)){toggleQuietTimeMenu(prefix,false);return;}
      if(event.target.closest(`#${prefix}DailyTime`)){toggleQuietTimeMenu(prefix,true);return;}
    } else { toggleQuietTimeMenu('abaoQuietStart',false);toggleQuietTimeMenu('abaoQuietEnd',false); }
    if(event.target.closest('[data-abao-memory-close]') || event.target===panel){closePanel();return;}
    const memoryTab=event.target.closest('[data-memory-tab]');
    if(memoryTab){setTab(memoryTab.dataset.memoryTab);return;}
    const button=event.target.closest('button'); if(!button||button.type==='submit')return;
    if(button.hasAttribute('data-abao-upload')){$('abao-knowledge-file').click();return;}
    if(button.hasAttribute('data-abao-knowledge-refresh')){await loadKnowledge();return;}
    if(button.hasAttribute('data-abao-knowledge-page')){await loadKnowledge(Number(button.dataset.abaoKnowledgePage));return;}
    if(button.dataset.abaoKnowledgeAction){
      const action=button.dataset.abaoKnowledgeAction;
      if(action==='withdraw'&&!await uiConfirm('撤回后 A宝将无法再检索这份资料。继续吗？',{danger:true}))return;
      button.disabled=true;
      try{
        await post('../knowledge/update',{action,file_id:button.dataset.fileId});
        flash(action==='withdraw'?'资料已撤回':'已创建重试任务');
        await loadKnowledge(action==='retry'?0:knowledgeOffset);
      }catch(error){flash(error.message);}finally{button.disabled=false;}
      return;
    }
    try {
      if(button.dataset.memoryStatus){await post('status',{id:button.dataset.memoryId,status:button.dataset.memoryStatus});flash('记忆状态已更新');}
      else if(button.dataset.edit){const row=button.closest('.abao-memory-row'),text=await uiPrompt('修改记忆内容',row.querySelector('p').textContent);if(text===false||text===null)return;await post('update',{id:button.dataset.edit,version:Number(button.dataset.version),content:text});flash('记忆已更新');}
      else if(button.dataset.delete){if(!await uiConfirm('删除后 A宝将不再检索这条记忆。是否继续？', {danger:true}))return;await post('delete',{id:button.dataset.delete});flash('记忆已删除');}
      else if(button.dataset.followId){await post('../follow-up/update',{id:button.dataset.followId,status:button.dataset.followStatus});flash('跟进状态已更新');}
      else if(button.dataset.retryNotification){await post('notifications/retry',{id:button.dataset.retryNotification});flash('已重新加入通知发送队列');}
      else if(button.hasAttribute('data-export-memories')){const result=await post('export'),blob=new Blob([JSON.stringify(result.items,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='abao-memories.json';link.click();URL.revokeObjectURL(url);flash('记忆已导出');}
      else if(button.hasAttribute('data-bulk-delete-memories')){if(!await uiConfirm('将清空所选类别的全部记忆；清空后 A宝无法再使用这些内容。继续吗？', {danger:true}))return;const result=await post('bulk-delete',{category:$('abao-memory-clean-category').value});flash(`已清理 ${result.deleted_count} 条记忆`);}
      else if(button.hasAttribute('data-save-preferences')){const sources={};panel.querySelectorAll('[data-source]').forEach(input=>sources[input.dataset.source]=input.checked);await post('preferences',{sources,reminders_enabled:panel.querySelector('[data-reminders]').checked,task_alerts_enabled:panel.querySelector('[data-task-alerts]').checked,quiet_start:$('abaoQuietStartDailyTime').value,quiet_end:$('abaoQuietEndDailyTime').value,proactive_daily_limit:Number(panel.querySelector('[data-daily-limit]').value),topic_gap_days:Number(panel.querySelector('[data-topic-gap]').value),max_follow_ups:Number(panel.querySelector('[data-max-followups]').value)});flash('设置已保存');}
      await load();
    } catch(error){flash(error.message);}
  });
  $('abao-follow-up-items').addEventListener('submit',async event=>{
    const form=event.target.closest('[data-follow-time]');
    if(!form)return;
    event.preventDefault();
    const button=form.querySelector('button[type="submit"]');button.disabled=true;
    try{
      await post('../follow-up/update',{id:form.dataset.followTime,status:'scheduled',remind_at:form.elements.remind_at.value});
      flash('提醒时间已确认');await load();
    }catch(error){flash(error.message);}finally{button.disabled=false;}
  });
  $('abao-memory-add').addEventListener('submit',async event=>{event.preventDefault();const form=event.currentTarget;try{await post('add',{content:form.content.value,category:form.category.value});form.reset();flash('记忆已保存');await load();}catch(error){flash(error.message);}});
  $('wichat-save-abao-memory')?.addEventListener('click',async()=>{
    const ids=[...document.querySelectorAll('#wichat-messages [data-select-message]:checked')].map(input=>Number(input.dataset.selectMessage)).filter(Number.isInteger);
    const sourceConversationId=conversationId;
    if(!sourceConversationId||!ids.length)return flash('请先选择聊天消息');
    if(!await uiConfirm('选中的消息会直接保存到你的 A宝记忆，并标注消息来源。继续吗？'))return;
    let success=0,failed=0;
    for(const message_id of ids){try{await post('from-wichat',{conversation_id:sourceConversationId,message_id});success++;}catch(error){failed++;}}
    flash(failed?`已保存 ${success} 条，${failed} 条未能保存`:`已保存 ${success} 条记忆`);await load().catch(error=>flash(error.message));
  });
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.defaultPrevented&&!panel.hidden){const timeMenu=panel.querySelector('.data-time-menu:popover-open');if(timeMenu){toggleQuietTimeMenu(timeMenu.id.replace('TimeMenu',''),false);return;}closePanel();}});
})();
