const runtimeLogsWindowParams=new URLSearchParams(window.location.search);
if(runtimeLogsWindowParams.get('view')==='runtime-logs'&&runtimeLogsWindowParams.get('runtime_logs_auto')==='1'){
 $('shell').classList.add('runtime-logs-window');
 document.title='运行日志';
}

let runtimeMetricsPrevious=null;
function renderRuntimeMetrics(metrics){
 const output=$('runtimeLogsMetrics');
 if(!output)return;
 if(!metrics?.available){output.innerHTML='<span class="runtime-metric-pill runtime-metric-unavailable">资源指标不可用</span>';runtimeMetricsPrevious=null;return;}
 const previous=runtimeMetricsPrevious;
 const elapsed=previous?metrics.sampled_at-previous.sampled_at:0;
 const delta=previous?metrics.cpu_seconds-previous.cpu_seconds:-1;
 const cpu=previous&&previous.scope===metrics.scope&&previous.source===metrics.source&&elapsed>0&&delta>=0?`${(delta/elapsed*100).toFixed(1)}%`:'采样中';
 const memory=bytes=>bytes>=1073741824?`${(bytes/1073741824).toFixed(2)} GiB`:`${(bytes/1048576).toFixed(1)} MiB`;
 const limit=metrics.memory_limit_bytes;
 const scope=metrics.scope==='container'?'容器':'应用';
 const memText=`${memory(metrics.memory_bytes)}${limit?` / ${memory(limit)}（${(metrics.memory_bytes/limit*100).toFixed(1)}%）`:''}`;
 output.innerHTML=`<span class="runtime-metric-pill runtime-metric-scope">${scope}</span><span class="runtime-metric-pill runtime-metric-cpu">CPU <b>${cpu}</b></span><span class="runtime-metric-pill runtime-metric-memory">内存 <b>${memText}</b></span>`;
 output.title='CPU按两次刷新间隔计算，单核100%，多核可超过100%。容器内存扣除非活跃文件缓存；本机为进程树RSS合计，可能包含共享页重复计算。';
 runtimeMetricsPrevious=metrics;
}

function runtimeLogEscape(text){return text.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function renderRuntimeLogs(output,text){
 if(output.textContent===text)return false;
 let continuation='';
 const html=text.split('\n').map(line=>{
  const match=line.match(/^(\d{4}-\d{2}-\d{2}[ T][\d:.,+\-]+\s+)?(\[(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\]|(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL):)/);
  if(match){
   const level=(match[3]||match[4]).toLowerCase(),kind=level==='warn'?'warning':level==='fatal'?'critical':level;
   continuation=['error','critical'].includes(kind)?kind:'';
   let body=line.slice(match[0].length);
   const module=body.match(/^(\s+)([\w.-]+)(: )/);
   let prefix='';
   if(module){
    prefix=`${runtimeLogEscape(module[1])}<span class="runtime-log-module">${runtimeLogEscape(module[2])}</span>${module[3]}`;
    body=body.slice(module[0].length);
   }
   const request=module?.[2]==='jxai.requests'?body.match(/^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (\S+) ([1-5]\d{2}) (\d+(?:\.\d+)?)ms$/):null;
   let message=runtimeLogEscape(body);
   if(request){
    const status=Number(request[3]),state=status>=500?'error':status>=400?'warning':'success';
    message=`<span class="runtime-log-method">${request[1]}</span> ${runtimeLogEscape(request[2])} <span class="runtime-log-status-${state}">${request[3]}</span> <span class="runtime-log-duration${Number(request[4])>=1000?' runtime-log-slow':''}">${request[4]}ms</span>`;
   }
   return `<span class="runtime-log-line runtime-log-${kind}"><span class="runtime-log-time">${runtimeLogEscape(match[1]||'')}</span><span class="runtime-log-level">${runtimeLogEscape(match[2])}</span>${prefix}${message}</span>`;
  }
  if(/^\d{4}-\d{2}-\d{2}[ T]/.test(line))continuation='';
  return `<span class="runtime-log-line${continuation?' runtime-log-'+continuation:''}">${runtimeLogEscape(line)}</span>`;
 }).join('\n');
 output.innerHTML=html;
 return true;
}

let runtimeLogsLoading=false;
let runtimeLogsAutoOpenHandled=false;
async function loadRuntimeLogs(){
 const output=$('runtimeLogsContent'),status=$('runtimeLogsStatus'),button=$('refreshRuntimeLogs');
 if(!managerCurrentUser?.is_admin){renderRuntimeMetrics(null);$('copyRuntimeLogs').disabled=true;output.textContent='';status.textContent='运行日志仅管理员可访问';return;}
 if(!runtimeLogsAutoOpenHandled){
  runtimeLogsAutoOpenHandled=true;
  if(new URLSearchParams(window.location.search).get('runtime_logs_auto')==='1'&&runtimeLogsTimer===null)$('autoRefreshRuntimeLogs').onclick();
 }
 if(runtimeLogsLoading)return;
 const username=managerCurrentUser.username;
 runtimeLogsLoading=true;button.disabled=true;status.textContent='正在读取日志…';
 try{
  const data=await api('/myai/apijson/manager/runtime-logs',{method:'POST',body:JSON.stringify({})});
  if(!managerCurrentUser?.is_admin||managerCurrentUser.username!==username)return;
  renderRuntimeMetrics(data.metrics);
  $('copyRuntimeLogs').disabled=!data.text;
  const changed=renderRuntimeLogs(output,data.text||'暂无应用日志，后续日志将在刷新后显示。');
  status.textContent=`更新于${new Date().toLocaleTimeString('zh-CN')}${data.truncated?' · 仅显示最近日志（最多1000行 / 256 KB）':''}`;
  if(changed)output.scrollTop=output.scrollHeight;
 }catch(error){renderRuntimeMetrics(null);$('copyRuntimeLogs').disabled=true;output.textContent='';status.textContent=`读取失败：${error.message}`;}
 finally{runtimeLogsLoading=false;button.disabled=false;}
}
$('refreshRuntimeLogs').onclick=loadRuntimeLogs;

let runtimeLogsTimer=null;
function stopRuntimeLogsAutoRefresh(){
 clearInterval(runtimeLogsTimer);runtimeLogsTimer=null;
 $('autoRefreshRuntimeLogs').textContent='自动刷新：关';
 $('autoRefreshRuntimeLogs').setAttribute('aria-pressed','false');
}
$('autoRefreshRuntimeLogs').onclick=()=>{
 if(runtimeLogsTimer!==null){stopRuntimeLogsAutoRefresh();return;}
 if(!managerCurrentUser?.is_admin)return;
 $('autoRefreshRuntimeLogs').textContent='自动刷新：开/3s';
 $('autoRefreshRuntimeLogs').setAttribute('aria-pressed','true');
 runtimeLogsTimer=setInterval(()=>{
  if(!managerCurrentUser?.is_admin||managerAuthExpired||!$('view-runtime-logs').classList.contains('active')){stopRuntimeLogsAutoRefresh();return;}
  if(!document.hidden)loadRuntimeLogs();
 },3000);
};

let runtimeLogsCopyTimer=null;
$('copyRuntimeLogs').onclick=async()=>{
 const button=$('copyRuntimeLogs');
 if(button.disabled||!managerCurrentUser?.is_admin)return;
 try{
  await copyManagerText($('runtimeLogsContent').textContent);
  clearTimeout(runtimeLogsCopyTimer);
  button.textContent='已复制';
  runtimeLogsCopyTimer=setTimeout(()=>{button.textContent='复制日志';},1500);
 }catch(error){uiAlert(`复制失败：${error.message}`);}
};

$('openRuntimeLogsWindow').onclick=()=>{
 const url=new URL(window.location.href);
 url.searchParams.set('view','runtime-logs');
 url.searchParams.set('runtime_logs_auto','1');
 url.hash='';
 window.open(url.href,'_blank','noopener');
};
