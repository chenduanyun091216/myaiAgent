function normalizeDataTime(value){const match=String(value||'02:00').match(/^([01]\d|2[0-3]):([0-5]\d)/);return match?`${match[1]}:${match[2]}`:'02:00';}
function setDataTimeValue(prefix,value){const input=$(`${prefix}DailyTime`);if(!input)return;const normalized=normalizeDataTime(value);input.value=normalized;const [hour,minute]=normalized.split(':');document.querySelectorAll(`#${prefix}HourOptions [data-time-value]`).forEach(button=>button.classList.toggle('is-selected',button.dataset.timeValue===hour));document.querySelectorAll(`#${prefix}MinuteOptions [data-time-value]`).forEach(button=>button.classList.toggle('is-selected',button.dataset.timeValue===minute));}
function positionDataTimeMenu(prefix){const menu=$(`${prefix}TimeMenu`),picker=$(`${prefix}TimePicker`);if(!menu||!picker)return;const apply=()=>{const anchor=picker.getBoundingClientRect(),size=menu.getBoundingClientRect(),gap=7,sideEdge=8,bottomEdge=80,menuH=Math.max(size.height,250),vh=window.visualViewport?.height||window.innerHeight,vw=window.visualViewport?.width||window.innerWidth,below=anchor.bottom+gap,above=anchor.top-menuH-gap,flipUp=below+menuH>vh-bottomEdge&&above>=sideEdge,top=flipUp?above:Math.max(sideEdge,Math.min(below,vh-menuH-bottomEdge)),left=Math.max(sideEdge,Math.min(anchor.left,vw-size.width-sideEdge));menu.style.position='fixed';menu.style.top=`${top}px`;menu.style.left=`${left}px`;};setTimeout(apply,20);}
function toggleDataTimeMenu(prefix,open){const menu=$(`${prefix}TimeMenu`),toggle=$(`${prefix}TimeToggle`);if(!menu||!toggle)return;toggle.setAttribute('aria-expanded',String(open));if(open){menu.classList.remove('hidden');setDataTimeValue(prefix,$(`${prefix}DailyTime`)?.value);if(typeof menu.showPopover==='function'&&!menu.matches(':popover-open'))menu.showPopover();positionDataTimeMenu(prefix);}else{if(typeof menu.hidePopover==='function'&&menu.matches(':popover-open'))menu.hidePopover();menu.classList.add('hidden');}}
function initDataTimePicker(prefix){const picker=$(`${prefix}TimePicker`),input=$(`${prefix}DailyTime`),menu=$(`${prefix}TimeMenu`),toggle=$(`${prefix}TimeToggle`),close=$(`${prefix}TimeClose`),hourContainer=$(`${prefix}HourOptions`),minuteContainer=$(`${prefix}MinuteOptions`);if(!picker||!input||!menu||!toggle||!close||!hourContainer||!minuteContainer||picker.dataset.ready)return;picker.dataset.ready='1';const build=(container,count,closeAfterSelect)=>{for(let index=0;index<count;index+=1){const value=String(index).padStart(2,'0'),button=document.createElement('button');button.type='button';button.className='data-time-option';button.dataset.timeValue=value;button.textContent=value;button.addEventListener('click',()=>{const parts=normalizeDataTime(input.value).split(':');if(container===hourContainer)parts[0]=value;else parts[1]=value;setDataTimeValue(prefix,parts.join(':'));if(closeAfterSelect)toggleDataTimeMenu(prefix,false);});container.appendChild(button);}};build(hourContainer,24,false);build(minuteContainer,60,true);toggle.addEventListener('click',event=>{event.stopPropagation();toggleDataTimeMenu(prefix,menu.classList.contains('hidden'));});input.addEventListener('click',()=>toggleDataTimeMenu(prefix,true));close.addEventListener('click',()=>toggleDataTimeMenu(prefix,false));document.addEventListener('click',event=>{if(!picker.contains(event.target))toggleDataTimeMenu(prefix,false);});const reposition=()=>{if(menu.matches?.(':popover-open'))positionDataTimeMenu(prefix);};window.addEventListener('resize',reposition);document.addEventListener('scroll',reposition,true);setDataTimeValue(prefix,input.value);}
function formatDataRunTime(value){return value?String(value).replace('T',' ').slice(0,19):'—';}
function renderDataStrategyRunTime(item){
  const time=formatDataRunTime(item.last_run_at);
  if(!item.last_run_at)return time;
  const ms=item.last_run_duration_ms;
  const duration=ms==null?'—':ms<1000?`${Number(ms)} ms`:`${(ms/1000).toFixed(1)}秒`;
  return `${time}<small>耗时 ${duration}</small>`;
}
function dataRunStatusLabel(value){return ({idle:'未执行',running:'执行中',stopping:'停止中',cancelled:'已停止',success:'成功',failed:'失败'}[value]||value||'未执行');}
const dataActionProgressState={};
function startDataActionProgress(prefix,message){const node=$(`${prefix}Progress`);if(!node)return;const label=node.querySelector('.data-action-progress-label'),time=node.querySelector('.data-action-progress-time'),startedAt=performance.now();const state={timer:setInterval(()=>{if(time)time.textContent=`${((performance.now()-startedAt)/1000).toFixed(1)}秒`;},100)};dataActionProgressState[prefix]=state;if(label)label.textContent=message;node.setAttribute('aria-busy','true');node.classList.remove('hidden');}
function stopDataActionProgress(prefix){const state=dataActionProgressState[prefix],node=$(`${prefix}Progress`);if(state?.timer)clearInterval(state.timer);delete dataActionProgressState[prefix];if(node){node.setAttribute('aria-busy','false');node.classList.add('hidden');}}
async function finishDataAction(setResult,result,refresh,progressPrefix){stopDataActionProgress(progressPrefix);setResult(JSON.stringify(result,null,2),!result.success);if(!result.success){await uiAlert(result.message||result.error||'执行失败');return;}if(refresh)await refresh();}
function failDataAction(setResult,error,progressPrefix){stopDataActionProgress(progressPrefix);setResult(error.message,true);uiAlert(error.message);}
let dataIntegrationEditingId=null;
let dataIntegrationStrategies=[];
let dataIntegrationRequest=0;
const dataIntegrationSubmitting=new Set();
const integrationSourceNames = new Map();
function restrictForeignStrategyActions(){for(const [rootId,items,selector] of [['dataIntegrationStrategyRows',dataIntegrationStrategies,'[data-integration-edit]']]){const root=$(rootId);if(!root)continue;for(const row of root.querySelectorAll('tr')){const edit=row.querySelector(selector);if(!edit)continue;const item=items.find(value=>String(value.id)===String(edit.getAttribute(selector.slice(1,-1).split('=')[0])));if(item&&!managerCanManageResource(item)){const actions=row.querySelector('.data-row-actions');if(actions)actions.querySelectorAll('button').forEach(button=>setManagerPermission(button,false,'无权操作该策略，仅创建者或管理员可编辑、执行或删除'));}}}}
const dataStrategyPermissionObserver=new MutationObserver(restrictForeignStrategyActions);
['dataIntegrationStrategyRows'].forEach(id=>{const root=$(id);if(root)dataStrategyPermissionObserver.observe(root,{childList:true,subtree:true});});
function setDataIntegrationDailyTime(value){setDataTimeValue('dataIntegration',value);}
function toggleDataIntegrationTimeMenu(open){toggleDataTimeMenu('dataIntegration',open);}
function setDataIntegrationResult(message,isError=false){const result=$('dataIntegrationResult');if(!result)return;result.textContent=message;result.classList.toggle('is-error',isError);}
function syncDataIntegrationFields(){const scheduleType=$('dataIntegrationScheduleType')?.value,scheduleEnabled=$('dataIntegrationEnabled')?.checked!==false,deleteEnabled=$('dataIntegrationDeleteBeforeWrite')?.checked,usesTime=['daily','monthly'].includes(scheduleType);['dataIntegrationScheduleTypeField','dataIntegrationPollingField','dataIntegrationMonthDayField','dataIntegrationDailyField'].forEach(id=>$(id)?.classList.toggle('is-disabled',!scheduleEnabled));$('dataIntegrationScheduleType')?.toggleAttribute('disabled',!scheduleEnabled);$('dataIntegrationPollInterval')?.toggleAttribute('disabled',!scheduleEnabled);$('dataIntegrationMonthDay')?.toggleAttribute('disabled',!scheduleEnabled||scheduleType!=='monthly');$('dataIntegrationDailyTime')?.toggleAttribute('disabled',!scheduleEnabled);$('dataIntegrationTimeToggle')?.toggleAttribute('disabled',!scheduleEnabled);$('dataIntegrationScheduleTypeField')?.classList.toggle('hidden',!scheduleEnabled);$('dataIntegrationPollingField')?.classList.toggle('hidden',!scheduleEnabled||scheduleType!=='polling');$('dataIntegrationMonthDayField')?.classList.toggle('hidden',!scheduleEnabled||scheduleType!=='monthly');$('dataIntegrationDailyField')?.classList.toggle('hidden',!scheduleEnabled||!usesTime);$('dataIntegrationTimeLabel').textContent=scheduleType==='monthly'?'每月执行时间':'每天执行时间';$('dataIntegrationDailyTime').setAttribute('aria-label',scheduleType==='monthly'?'每月执行时间':'每天执行时间');$('dataIntegrationDeleteFields')?.classList.toggle('hidden',!deleteEnabled);if(!scheduleEnabled||!usesTime)toggleDataIntegrationTimeMenu(false);else if($('dataIntegrationTimeMenu').matches?.(':popover-open'))positionDataTimeMenu('dataIntegration');}
async function loadIntegrationSourceOptions() {
  await Promise.all([['dataIntegrationSourceId', 'integration-read'], ['dataIntegrationTargetId', 'integration-write']]
    .map(async ([id, purpose]) => {
      const selector = $(id), selected = selector.value;
      const result = await api('/myai/apijson/manager/connections/data-source/options',
        {method: 'POST', body: JSON.stringify({purpose})});
      for (const item of result.items) integrationSourceNames.set(item.id, item.name);
      selector.replaceChildren(new Option('请选择', ''), ...result.items.map(item => new Option(item.name, item.id)));
      selector.value = result.items.some(item => item.id === selected) ? selected : '';
    }));
}
function setDataIntegrationDatabases(sourceId,targetId) {
  $('dataIntegrationSourceId').value = sourceId || '';
  $('dataIntegrationTargetId').value = targetId || '';
}
function dataIntegrationPayload(){return {source_data_source_id:$('dataIntegrationSourceId').value,target_data_source_id:$('dataIntegrationTargetId').value,strategy_name:$('dataIntegrationName').value.trim(),source_db:'mysql',source_table:$('dataIntegrationSourceTable').value,target_db:'mysql',target_table:$('dataIntegrationTargetTable').value,source_where:$('dataIntegrationSourceWhere').value.trim(),delete_before_write:$('dataIntegrationDeleteBeforeWrite').checked,delete_where:$('dataIntegrationDeleteWhere').value.trim(),schedule_type:$('dataIntegrationScheduleType').value,poll_interval_minutes:$('dataIntegrationPollInterval').value,daily_time:$('dataIntegrationDailyTime').value,month_day:$('dataIntegrationMonthDay').value,enabled:$('dataIntegrationEnabled').checked};}
function integrationScheduleLabel(item){return item.schedule_type==='daily'?`每天${String(item.daily_time||'').slice(0,5)}`:item.schedule_type==='monthly'?`每月${item.month_day}日${String(item.daily_time||'').slice(0,5)}`:`轮询${item.poll_interval_minutes||60}分钟`;}
function renderDataIntegrationStrategies(){const rows=$('dataIntegrationStrategyRows'),count=$('dataIntegrationStrategyCount');if(!rows)return;count.textContent=`${dataIntegrationStrategies.length}条`;if(!dataIntegrationStrategies.length){rows.innerHTML='<tr><td colspan="7" class="data-table-empty">暂无定时策略</td></tr>';return;}rows.innerHTML=dataIntegrationStrategies.map(item=>{const running=item.last_run_status==='running'||dataIntegrationSubmitting.has(String(item.id)),status=dataRunStatusLabel(running?'running':item.last_run_status);return `<tr><td><strong>${escapeHtml(item.strategy_name)}</strong><small>创建：${escapeHtml(managerUserDisplayName(item.created_by||'—'))}</small><span class="data-status ${item.last_run_status==='failed'?'is-failed':item.enabled?'is-enabled':'is-disabled'}">${item.enabled?'已启用':'已停用'} · ${escapeHtml(status)}</span></td><td><code>${escapeHtml(integrationSourceNames.get(item.source_data_source_id) || '未绑定或不可用')} / ${escapeHtml(item.source_table)}</code><span class="data-arrow">→</span><code>${escapeHtml(integrationSourceNames.get(item.target_data_source_id) || '未绑定或不可用')} / ${escapeHtml(item.target_table)}</code></td><td>${escapeHtml(item.source_where||'无过滤条件')}<small>${item.delete_before_write?`执行前删：${item.delete_where?'按条件':'全部'}`:'不删除'} · ${item.last_run_message?escapeHtml(item.last_run_message):'—'}</small></td><td>${escapeHtml(integrationScheduleLabel(item))}</td><td>${renderDataStrategyRunTime(item)}<small>读取${item.last_selected_rows||0} · 写入${item.last_written_rows||0} · 删除${item.last_deleted_rows||0}</small></td><td>${formatDataRunTime(item.next_run_at)}</td><td class="data-row-actions"><button class="scheduler-mini-btn" data-integration-edit="${item.id}"${running?' disabled':''}>编辑</button><button class="scheduler-mini-btn" data-integration-run="${item.id}"${running?' disabled':''}>执行</button><button class="scheduler-mini-btn is-danger" data-integration-delete="${item.id}"${running?' disabled':''}>删除</button></td></tr>`;}).join('');}
async function loadDataIntegration(silent=false){
  const request=++dataIntegrationRequest;
  try{
    if (!silent) {
      integrationSourceNames.clear();
      await loadIntegrationSourceOptions();
    }
    const strategies=await api('/myai/apijson/manager/data-integration/strategies',{headers:{'X-Manager-Activity':silent?'0':'1'}});
    if(request!==dataIntegrationRequest)return;
    const items=Array.isArray(strategies.strategies)?strategies.strategies:[];
    if(silent&&JSON.stringify(items)===JSON.stringify(dataIntegrationStrategies))return;
    dataIntegrationStrategies=items;
    renderDataIntegrationStrategies();
  }catch(error){
    if(!silent&&request===dataIntegrationRequest)setDataIntegrationResult(error.message,true);
  }
}
function fillDataIntegrationForm(item){dataIntegrationEditingId=item.id;setDataIntegrationDatabases(item.source_data_source_id,item.target_data_source_id);$('dataIntegrationName').value=item.strategy_name||'';$('dataIntegrationSourceTable').value=item.source_table||'';$('dataIntegrationTargetTable').value=item.target_table||'';$('dataIntegrationSourceWhere').value=item.source_where||'';$('dataIntegrationDeleteBeforeWrite').checked=!!item.delete_before_write;$('dataIntegrationDeleteWhere').value=item.delete_where||'';$('dataIntegrationScheduleType').value=item.schedule_type||'polling';$('dataIntegrationPollInterval').value=item.poll_interval_minutes||60;$('dataIntegrationMonthDay').value=item.month_day||1;setDataIntegrationDailyTime(String(item.daily_time||'02:00').slice(0,5));$('dataIntegrationEnabled').checked=item.enabled!==false;syncDataIntegrationFields();$('saveDataIntegration').querySelector('span').textContent='保存修改';$('cancelDataIntegrationEdit').classList.remove('hidden');$('dataIntegrationSourceTable').focus();}
function resetDataIntegrationForm(){dataIntegrationEditingId=null;setDataIntegrationDatabases('','');$('dataIntegrationName').value='';$('dataIntegrationSourceTable').value='';$('dataIntegrationTargetTable').value='';$('dataIntegrationSourceWhere').value='';$('dataIntegrationDeleteBeforeWrite').checked=false;$('dataIntegrationDeleteWhere').value='';$('dataIntegrationScheduleType').value='polling';$('dataIntegrationPollInterval').value=60;$('dataIntegrationMonthDay').value='1';setDataIntegrationDailyTime('02:00');$('dataIntegrationEnabled').checked=true;syncDataIntegrationFields();$('saveDataIntegration').querySelector('span').textContent='保存为定时策略';$('cancelDataIntegrationEdit').classList.add('hidden');}
let dataQueryEntryRequest = 0;
function clearDataQueryEntry() {
  dataQueryEntryRequest++;
  $('dataQueryEntryDialog')?.close();
  document.querySelector('[data-data-query-panel]')?.classList.remove('is-active');
  const tab = document.querySelector('[data-data-management-tab="query"]');
  tab?.classList.remove('is-active');
  tab?.setAttribute('aria-selected', 'false');
}

async function switchDataManagementTab(tab) {
  const request = ++dataQueryEntryRequest;
  if (tab !== 'query') {
    $('dataQueryEntryDialog')?.close();
    activateDataManagementTab(tab);
    return;
  }
  const user = managerCurrentUser;
  const dialog = $('dataQueryEntryDialog');
  if (!user || !managerCanAccessPermission('data:query') || dialog.open) return;
  const stillEntering = () => request === dataQueryEntryRequest && managerCurrentUser === user &&
    !managerAuthExpired && $('view-data-distribution').classList.contains('active');
  try {
    const result = await api('/myai/apijson/manager/data-query/verify-password', {method: 'POST', body: '{}'});
    if (!stillEntering()) return;
    if (result.verified === true) {
      activateDataManagementTab(tab);
      return;
    }
  } catch (error) {
    if (stillEntering()) uiAlert(error.message);
    return;
  }
  const form = $('dataQueryEntryForm');
  const input = $('dataQueryEntryPassword');
  const toggle = $('toggleDataQueryPassword');
  const errorMessage = $('dataQueryEntryError');
  const verify = $('dataQueryEntryVerify');
  let typedPassword = '';
  let editing = false;
  const setPasswordVisible = visible => {
    input.type = visible ? 'text' : 'password';
    toggle.setAttribute('aria-pressed', String(visible));
    toggle.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码');
  };
  const clearPassword = () => {
    input.value = typedPassword = '';
    editing = false;
    setPasswordVisible(false);
  };
  const reset = () => {
    clearPassword();
    errorMessage.hidden = true;
    errorMessage.textContent = '';
    verify.disabled = false;
  };
  reset();
  toggle.onclick = () => setPasswordVisible(input.type === 'password');
  input.onbeforeinput = event => {
    editing = event.isTrusted && /^(insertText|insertCompositionText|deleteContentBackward|deleteContentForward|deleteWordBackward|deleteWordForward)$/.test(event.inputType);
    if (input.value !== typedPassword) input.value = typedPassword;
    if (!editing) event.preventDefault();
  };
  input.oninput = event => {
    if (editing && event.isTrusted) typedPassword = input.value;
    else input.value = typedPassword;
    editing = false;
  };
  $('dataQueryEntryCancel').onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    form.onsubmit = null;
    reset();
  };
  const submit = async event => {
    event.preventDefault();
    if (verify.disabled) return;
    if (!typedPassword || input.value !== typedPassword) {
      clearPassword();
      errorMessage.textContent = '请手工输入当前账号密码';
      errorMessage.hidden = false;
      input.focus();
      return;
    }
    verify.disabled = true;
    errorMessage.hidden = true;
    const isCurrent = () => dialog.open && form.onsubmit === submit &&
      managerCurrentUser === user && !managerAuthExpired &&
      $('view-data-distribution').classList.contains('active');
    try {
      const encrypted = encryptManagerCredentials(user.username, typedPassword);
      clearPassword();
      const credentials = await encrypted;
      if (!isCurrent()) return;
      const result = await api('/myai/apijson/manager/data-query/verify-password', {
        method: 'POST', body: JSON.stringify({credentials}),
      });
      if (!isCurrent()) return;
      if (result.success !== true) throw new Error(result.error || '密码验证失败');
      dialog.close();
      activateDataManagementTab(tab);
    } catch (error) {
      if (isCurrent()) {
        errorMessage.textContent = error.message;
        errorMessage.hidden = false;
        input.focus();
      }
    } finally {
      if (isCurrent()) verify.disabled = false;
    }
  };
  form.onsubmit = submit;
  dialog.showModal();
}

let dataTaskRefreshTimer;
function scheduleDataTaskRefresh(){
  clearTimeout(dataTaskRefreshTimer);
  dataTaskRefreshTimer=setTimeout(async()=>{
    dataTaskRefreshTimer=null;
    if(!$('view-data-distribution')?.classList.contains('active'))return;
    if(!document.hidden){
      if(!$('data-scheduler-panel')?.classList.contains('hidden'))await window.loadSchedulerJobs?.({silent:true});
      else if(!$('data-integration-panel')?.classList.contains('hidden'))await loadDataIntegration(true);
    }
    if(!dataTaskRefreshTimer)scheduleDataTaskRefresh();
  },3000);
}
function activateDataManagementTab(tab){const integration=$('data-integration-panel'),dataImport=$('data-import-panel'),scheduler=$('data-scheduler-panel');if(!integration||!dataImport||!scheduler)return;const showIntegration=tab==='integration',showImport=tab==='import',showScheduler=tab==='scheduler';integration.classList.toggle('hidden',!showIntegration);dataImport.classList.toggle('hidden',!showImport);scheduler.classList.toggle('hidden',!showScheduler);document.querySelector('[data-data-query-panel]')?.classList.toggle('is-active',tab==='query');document.getElementById('data-sql2api-panel')?.classList.toggle('hidden',tab!=='sql2api');document.getElementById('s2a-actions')?.classList.toggle('hidden',tab!=='sql2api');$('refreshDataIntegration')?.classList.toggle('hidden',!showIntegration);$('refreshDataImport')?.classList.toggle('hidden',!showImport);$('refreshDataScheduler')?.classList.toggle('hidden',!showScheduler);document.querySelectorAll('[data-data-management-tab]').forEach(button=>{const active=button.dataset.dataManagementTab===tab;button.classList.toggle('is-active',active);button.setAttribute('role','tab');button.setAttribute('aria-selected',String(active));});window.recordManagerActivityView?.('data-distribution');if(tab==='query')void window.loadCommonToolsSources?.();if(showIntegration)loadDataIntegration();if(showImport&&typeof loadDataImportSources==='function')loadDataImportSources();if(showScheduler&&typeof loadSchedulerJobs==='function')loadSchedulerJobs();scheduleDataTaskRefresh();}
document.querySelectorAll('[data-data-management-tab]').forEach(button=>button.addEventListener('click',()=>switchDataManagementTab(button.dataset.dataManagementTab)));
document.querySelector('#refreshDataImport')?.addEventListener('click',resetDataImportForm);
document.querySelector('#refreshDataScheduler')?.addEventListener('click',()=>loadSchedulerJobs());
$('dataIntegrationScheduleType')?.addEventListener('change',syncDataIntegrationFields);
$('dataIntegrationEnabled')?.addEventListener('change',syncDataIntegrationFields);
$('dataIntegrationDeleteBeforeWrite')?.addEventListener('change',syncDataIntegrationFields);
$('refreshDataIntegration')?.addEventListener('click',()=>loadDataIntegration());
 $('runDataIntegration')?.addEventListener('click',async()=>{const button=$('runDataIntegration');if(!await uiConfirm('确认执行数据集成吗？将写入目标数据库；若勾选写入前删除，将先删除符合条件的数据。'))return;button.disabled=true;setDataIntegrationResult('正在校验连接和表结构…');startDataActionProgress('dataIntegration','正在分批抽取并写入…');try{const result=await api('/myai/apijson/manager/data-integration/run',{method:'POST',body:JSON.stringify(dataIntegrationPayload())});await finishDataAction(setDataIntegrationResult,result,loadDataIntegration,'dataIntegration');}catch(error){failDataAction(setDataIntegrationResult,error,'dataIntegration');}finally{button.disabled=false;}});
 $('saveDataIntegration')?.addEventListener('click',async()=>{const button=$('saveDataIntegration');if(!await uiConfirm('确认保存数据集成策略吗？启用的策略将按配置自动执行。'))return;button.disabled=true;setDataIntegrationResult('正在校验连接和表结构…');try{const url=dataIntegrationEditingId?`/myai/apijson/manager/data-integration/strategies/${dataIntegrationEditingId}`:'/myai/apijson/manager/data-integration/strategies';await api(url,{method:dataIntegrationEditingId?'PUT':'POST',body:JSON.stringify(dataIntegrationPayload())});setDataIntegrationResult(dataIntegrationEditingId?'策略已更新':'策略已保存');resetDataIntegrationForm();await loadDataIntegration();}catch(error){setDataIntegrationResult(error.message,true);}finally{button.disabled=false;}});
$('cancelDataIntegrationEdit')?.addEventListener('click',resetDataIntegrationForm);
 $('dataIntegrationStrategyRows')?.addEventListener('click',async event=>{const edit=event.target.closest('[data-integration-edit]'),run=event.target.closest('[data-integration-run]'),remove=event.target.closest('[data-integration-delete]');if(edit){const item=dataIntegrationStrategies.find(value=>String(value.id)===edit.dataset.integrationEdit);if(item&&!edit.disabled)fillDataIntegrationForm(item);return;}if(run){
    const strategyId=run.dataset.integrationRun;
    if(run.disabled||dataIntegrationSubmitting.has(strategyId))return;
    if(!await uiConfirm('确认执行这条数据集成策略吗？将按策略配置写入或删除目标数据库中的数据。'))return;
    const item=dataIntegrationStrategies.find(value=>String(value.id)===strategyId);
    if(!item||item.last_run_status==='running'||dataIntegrationSubmitting.has(strategyId))return;
    dataIntegrationSubmitting.add(strategyId);
    renderDataIntegrationStrategies();
    startDataActionProgress('dataIntegration','正在执行定时抽取策略…');
    try{
      const result=await api(`/myai/apijson/manager/data-integration/strategies/${strategyId}/run`,{method:'POST'});
      await finishDataAction(setDataIntegrationResult,result,null,'dataIntegration');
    }catch(error){failDataAction(setDataIntegrationResult,error,'dataIntegration');}
    finally{
      await loadDataIntegration(true);
      dataIntegrationSubmitting.delete(strategyId);
      renderDataIntegrationStrategies();
    }
    return;
  }if(remove&&!remove.disabled&&await uiConfirm('确认删除这条数据集成策略吗？')){try{await api(`/myai/apijson/manager/data-integration/strategies/${remove.dataset.integrationDelete}`,{method:'DELETE'});if(String(dataIntegrationEditingId)===remove.dataset.integrationDelete)resetDataIntegrationForm();await loadDataIntegration();}catch(error){setDataIntegrationResult(error.message,true);}}});
syncDataIntegrationFields();
initDataTimePicker('dataIntegration');
