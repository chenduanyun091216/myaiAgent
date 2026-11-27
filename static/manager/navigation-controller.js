const managerVisitedViews=new Set();
let managerDatabaseWorkbenchReturnView='data-distribution';
let managerDatabaseWorkbenchOpen=false;
const managerViewNames=new Set(['dashboard','chat','agent-studio','workflow','template','knowledge-base','vector','files','data-distribution','common-tools','database-workbench','tools','help','app-config','users','runtime-logs']);
let managerNavMotion=null;
function managerHasFullMenuAccess(user=managerCurrentUser){return Boolean(user?.is_admin);}
const managerPagePermissionTabs={
 'data-distribution':['data:scheduler','data:integration','data:import','data:query','data:sql2api'],
 'common-tools':['common-tools:aes','common-tools:json','common-tools:compare','common-tools:python'],
 tools:['help','tools:docs','tools:custom'],
 'app-config':['system:app-config','system:runtime-logs','system:announcements'],
 'runtime-logs':['system:app-config','system:runtime-logs','system:announcements'],
 users:['system:user-list','system:roles'],
};
function managerRolePermissions(user=managerCurrentUser){return typeof expandManagerRolePermissions==='function'?expandManagerRolePermissions(user?.allowed_menus||[]):new Set(user?.allowed_menus||[]);}
function managerCanAccessPermission(permission,user=managerCurrentUser){return permission==='knowledge-base'?Boolean(user):managerHasFullMenuAccess(user)||managerRolePermissions(user).has(permission);}
function managerDocumentationPermission(tab){return tab==='help'?'help':`tools:${tab}`;}
function managerResolveRoleView(name,user=managerCurrentUser){
 if(name==='help')return managerCanAccessPermission('help',user)?{view:'tools',tab:'help'}:null;
 if(name==='knowledge-base'&&user)return {view:name};
 if(managerHasFullMenuAccess(user))return {view:name};
 const permissions=managerRolePermissions(user),tabs=managerPagePermissionTabs[name];
 if(tabs){const tab=tabs.find(permission=>permissions.has(permission));if(!tab)return null;
  if(name==='app-config'||name==='runtime-logs'){const selected=name==='runtime-logs'&&permissions.has('system:runtime-logs')?'system:runtime-logs':name==='app-config'&&permissions.has('system:app-config')?'system:app-config':tab;return {view:selected==='system:runtime-logs'?'runtime-logs':'app-config',tab:selected};}
  return {view:name,tab};
 }
 const key=name==='database-workbench'?'data:query':name;
 return permissions.has(key)?{view:name}:null;
}
function managerInitialRoleView(initialView,user=managerCurrentUser){
 if(managerHasFullMenuAccess(user))return initialView;
 const requested=managerResolveRoleView(initialView,user);if(requested)return initialView==='help'?'help':requested.view;
 for(const view of ['dashboard','chat','wichat','workflow','agent-studio','template','knowledge-base','vector','files','data-distribution','common-tools','tools','app-config','users']){const resolved=managerResolveRoleView(view,user);if(resolved)return resolved.view;}
 return undefined;
}
function markManagerPermissionControl(control,allowed){
 const denied=!allowed,hint='当前角色用户无权访问此功能！';
 if(control.dataset.managerPermissionOriginalTitle===undefined)control.dataset.managerPermissionOriginalTitle=control.getAttribute?.('title')||'';
 control.dataset.managerPermissionDenied=String(denied);
 control.dataset.managerPermissionHint=denied?hint:'';
 control.classList.toggle('manager-permission-denied',denied);
 control.setAttribute('aria-disabled',String(denied));
 if(denied)control.removeAttribute?.('title');
 else if(control.dataset.managerPermissionOriginalTitle)control.setAttribute('title',control.dataset.managerPermissionOriginalTitle);
 else control.removeAttribute?.('title');
}
function applyManagerRoleMenus(){
 document.querySelectorAll('#managerNav button[data-view]').forEach(button=>{button.hidden=false;button.classList.remove('hidden');markManagerPermissionControl(button,Boolean(managerResolveRoleView(button.dataset.view)));});
 document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(group=>{group.hidden=false;group.classList.remove('hidden');});
 document.querySelectorAll('#view-dashboard-v2 [data-open],#view-dashboard-v2 [data-dashboard-open],#view-dashboard [data-open],#view-data-distribution [data-open]').forEach(control=>markManagerPermissionControl(control,Boolean(managerResolveRoleView(control.dataset.open||control.dataset.dashboardOpen))));
 const pet=$('wichat-pet');if(pet){pet.hidden=false;pet.classList.remove('hidden');pet.setAttribute('aria-disabled',String(!managerResolveRoleView('wichat')));}
 document.querySelectorAll('[data-api-tab]').forEach(tab=>markManagerPermissionControl(tab,managerCanAccessPermission(managerDocumentationPermission(tab.dataset.apiTab))));
 const rolesTab=$('manageRoles');if(rolesTab){rolesTab.hidden=false;markManagerPermissionControl(rolesTab,managerCanAccessPermission('system:roles'));}
}
function managerPermissionForTab(target){
 const tab=target.closest?.('[data-data-management-tab],[data-common-tool-tab],[data-api-tab],[data-manager-app-config-tab],#appConfigTab,#runtimeLogsTab,#managerUsersTab,#manageRoles');
 if(!tab)return null;
 if(tab.dataset.dataManagementTab)return tab.dataset.dataManagementTab==='query'?'data:query':`data:${tab.dataset.dataManagementTab}`;
 if(tab.dataset.commonToolTab)return `common-tools:${tab.dataset.commonToolTab}`;
 if(tab.dataset.apiTab)return managerDocumentationPermission(tab.dataset.apiTab);
 if(tab.dataset.managerAppConfigTab!==undefined||tab.id==='appConfigTab')return 'system:app-config';
 if(tab.id==='runtimeLogsTab')return 'system:runtime-logs';
 if(tab.id==='managerUsersTab')return 'system:user-list';
 if(tab.id==='manageRoles')return 'system:roles';
 return null;
}
document.addEventListener('click',event=>{if(event.target.closest?.('#wichat-pet')&&!managerCanAccessPermission('wichat')){event.preventDefault();event.stopImmediatePropagation();window.showManagerPermissionToast?.('当前角色无权访问WiChat',event);return;}const permission=managerPermissionForTab(event.target);if(permission&&!managerCanAccessPermission(permission)){event.preventDefault();event.stopImmediatePropagation();window.showManagerPermissionToast?.('当前角色无权访问此页签',event);}},true);
function selectManagerNavItem(name){
 const nav=$('managerNav'),previous=document.querySelector('#managerNav button[data-view].active');
 const from=(managerNavMotion?.indicator||previous)?.getBoundingClientRect();
 if(managerNavMotion){managerNavMotion.animation.cancel();managerNavMotion.clear();}
 document.querySelectorAll('.nav button').forEach(button=>button.classList.toggle('active',button.dataset.view===name));
 const selected=document.querySelector('#managerNav button[data-view].active');
 if(!nav||!selected||previous===selected||!from?.height||$('shell')?.dataset.layout==='topbar'||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 const to=selected.getBoundingClientRect();
 if(!to.height)return;
 const origin=nav.getBoundingClientRect(),style=getComputedStyle(selected),indicator=document.createElement('span');
 const clipTop=origin.top+nav.clientTop,clipBottom=clipTop+nav.clientHeight;
 indicator.className='nav-selection-motion';
 indicator.setAttribute('aria-hidden','true');
 Object.assign(indicator.style,{left:`${to.left-origin.left+nav.scrollLeft-nav.clientLeft}px`,top:`${to.top-origin.top+nav.scrollTop-nav.clientTop}px`,width:`${to.width}px`,height:`${to.height}px`,background:style.background,border:style.border,borderRadius:style.borderRadius,boxShadow:style.boxShadow});
 nav.append(indicator);
 selected.classList.add('nav-selection-moving');
 const x=from.left-to.left+(from.width-to.width)/2,y=from.top-to.top+(from.height-to.height)/2;
 const clearance=y>0?to.top-clipTop:clipBottom-to.top-to.height;
 const overshoot=-Math.sign(y)*Math.min(5,Math.abs(y)*.08,Math.max(0,clearance));
 const animation=indicator.animate([
  {transform:`translate(${x}px, ${y}px) scale(${from.width/to.width}, ${from.height/to.height})`,easing:'cubic-bezier(.2, .7, .3, 1)'},
  {offset:.74,transform:`translate(0, ${overshoot}px) scale(1, 1)`,easing:'ease-out'},
  {transform:'translate(0, 0) scale(1, 1)'}
 ],{duration:500});
 const clear=()=>{indicator.remove();selected.classList.remove('nav-selection-moving');managerNavMotion=null;};
 managerNavMotion={indicator,animation,clear};
 animation.onfinish=clear;
}
function managerViewFromUrl(){const name=new URLSearchParams(window.location.search).get('view');return managerViewNames.has(name)?name:'dashboard';}
function switchView(name, updateHistory=true, event=null, documentationTab=null) {
 const url=new URL(window.location.href);
 const originalUrl=url.href;
 const fromUrl=!updateHistory&&name===managerViewFromUrl();
 if(name==='tools'&&fromUrl){
  documentationTab=url.searchParams.get('docTab');
  if(!documentationTab)documentationTab=['docs','custom'].find(tab=>managerCanAccessPermission(managerDocumentationPermission(tab)));
 }
 if(name==='help')documentationTab='help';
 if(documentationTab&&!['help','docs','custom'].includes(documentationTab))documentationTab=null;
 if(managerDatabaseWorkbenchOpen&&name==='data-distribution')name='database-workbench';
 const roleTarget=managerCurrentUser?managerResolveRoleView(name):{view:name};
 if(managerCurrentUser&&(!roleTarget||(documentationTab&&!fromUrl&&!managerCanAccessPermission(managerDocumentationPermission(documentationTab))))){window.showManagerPermissionToast?.('当前角色用户无权访问此功能！',event);return false;}
 if(roleTarget)name=roleTarget.view;
 if(!managerViewNames.has(name))name='dashboard';
 if(name==='tools'){
  const fallback=roleTarget?.tab?.split(':').pop()||'help';
  if(!documentationTab||!managerCanAccessPermission(managerDocumentationPermission(documentationTab)))documentationTab=fallback;
 }
 if(updateHistory){
  url.searchParams.set('view',name);
  if(name==='tools')url.searchParams.set('docTab',documentationTab);
  else url.searchParams.delete('docTab');
  if(name!=='tools'||documentationTab!=='help')url.hash='';
  if(url.href!==originalUrl)history.pushState({managerView:name},'',url);
 }
 if(managerCurrentUser)window.recordManagerActivityView?.(name==='tools'&&documentationTab==='help'?'help':name);
 const previousView=document.querySelector('.view.active');
 if(previousView?.id==='view-data-distribution'&&name!=='data-distribution')window.clearDataQueryEntry?.();
 if(name==='database-workbench'&&!managerDatabaseWorkbenchOpen&&(previousView?.id==='view-data-distribution'||previousView?.id==='view-common-tools'))managerDatabaseWorkbenchReturnView=previousView?.id==='view-data-distribution'?'data-distribution':'common-tools';
 if(name==='database-workbench')managerDatabaseWorkbenchOpen=true;
 const firstVisit=!managerVisitedViews.has(name);
 const activeViewId=name==='dashboard'?'view-dashboard-v2':name==='runtime-logs'?'view-app-config':'view-'+name;
 const navName=name==='database-workbench'?'data-distribution':name==='runtime-logs'?'app-config':name;
 selectManagerNavItem(navName);
 document.querySelectorAll('.view').forEach(view=>view.classList.toggle('active',view.id===activeViewId));
 if(previousView?.id!==activeViewId)window.fadeManagerView?.($(activeViewId));
 if(name==='app-config'||name==='runtime-logs')window.selectSystemManagementTab?.(roleTarget?.tab==='system:announcements'?'announcements':name);
 if(name==='data-distribution'&&roleTarget?.tab)window.switchDataManagementTab?.(roleTarget.tab.split(':')[1]);
 if(name==='tools')window.selectManagerDocumentationTab?.(documentationTab);
 if(name==='users'&&roleTarget?.tab==='system:roles')$('manageRoles')?.click();
 const title=document.querySelector(`.nav button[data-view="${navName}"]`);
 $('pageTitle').textContent=name==='database-workbench'?'数据工坊':name==='app-config'||name==='runtime-logs'?'系统管理':title?.textContent.trim()||'工作台';
 if(name==='files'&&typeof loadFileManager==='function'&&(!managerVisitedViews.has(name)||window.managerFilesDirty||Date.now()-(window.managerFilesLoadedAt||0)>15000))loadFileManager();
 if(firstVisit&&name==='agent-studio'&&typeof loadAgentStudio==='function')loadAgentStudio();
 if(name==='knowledge-base'&&typeof loadKnowledgeBase==='function')loadKnowledgeBase();
 if(name==='workflow')window.loadManagerWorkflow?.().catch(error=>uiAlert(error.message));
 if(name==='vector'){fitMetadataToDocument();loadCollections(true);}
 if(name==='dashboard'&&activeViewId==='view-dashboard-v2'&&typeof loadDashboardV2==='function')loadDashboardV2();
 if(name==='dashboard'&&previousView?.id!==activeViewId)window.refreshAbaoInbox?.();
 if(name==='runtime-logs'&&!window.selectSystemManagementTab)loadRuntimeLogs();
 else if(name!=='runtime-logs'&&typeof stopRuntimeLogsAutoRefresh==='function')stopRuntimeLogsAutoRefresh();
 if(firstVisit&&name==='common-tools'&&typeof loadCommonTools==='function')loadCommonTools();
 if(name==='common-tools'&&roleTarget?.tab)document.querySelector(`[data-common-tool-tab="${roleTarget.tab.split(':')[1]}"]`)?.click();
 if(name==='chat'&&typeof initManagerChat==='function'&&managerCurrentUser)Promise.resolve(initManagerChat(managerCurrentUser.username)).catch(error=>console.warn('Manager chat initialization failed',error));
 if(name==='data-distribution'&&!roleTarget?.tab){
  const activeTab=document.querySelector('[data-data-management-tab].is-active')?.dataset.dataManagementTab;
  if(firstVisit) switchDataManagementTab('scheduler');
  else if(['scheduler','integration'].includes(activeTab)) switchDataManagementTab(activeTab);
 }
 if(!firstVisit)return;
 managerVisitedViews.add(name);
 if(name==='database-workbench'&&typeof window.loadDatabaseWorkbench==='function')window.loadDatabaseWorkbench();
 if(name==='template')loadTemplates();
 if(name==='users'&&managerCanAccessPermission('system:user-list'))loadUsers();
 if(name==='app-config'&&managerCanAccessPermission('system:app-config')&&typeof loadAppConfig==='function')loadAppConfig();
}
function closeDatabaseWorkbench(event){
 managerDatabaseWorkbenchOpen=false;
 if(managerCurrentUser&&!managerCanAccessPermission('data:query')){
  switchView(managerDatabaseWorkbenchReturnView,true,event);
  return;
 }
 const roleTarget=managerCurrentUser?managerResolveRoleView('data-distribution'):null;
 if(switchView('data-distribution',true,event)!==false&&roleTarget?.tab!=='data:query'){
  window.switchDataManagementTab?.('query');
 }
}
document.querySelectorAll('.nav button').forEach(button=>{button.dataset.managerNavigationBound='true';button.onclick=event=>switchView(button.dataset.view,true,event);}); document.querySelectorAll('.nav .nav-group-toggle').forEach(button=>button.onclick=null); document.querySelectorAll('[data-open]').forEach(button=>button.onclick=event=>switchView(button.dataset.open,true,event)); document.querySelectorAll('[data-close-workbench]').forEach(button=>{button.onclick=closeDatabaseWorkbench;}); document.addEventListener('click',event=>{const button=event.target.closest?.('#managerNav button[data-view]');if(!button||button.dataset.managerNavigationBound==='true')return;button.dataset.managerNavigationBound='true';switchView(button.dataset.view,true,event);});
window.addEventListener('popstate',()=>{if(managerCurrentUser)switchView(managerViewFromUrl(),false);});
