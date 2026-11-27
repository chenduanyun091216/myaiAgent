const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/manager/navigation-controller.js','utf8');
const navButtons=['dashboard','chat','data-distribution','common-tools','users'].map(view=>({dataset:{view},hidden:true,attributes:{},classList:{remove(name){if(name==='hidden')this.hidden=false;},toggle(){}},setAttribute(name,value){this.attributes[name]=value;}}));
const navGroups=[{hidden:true,classList:{remove(name){if(name==='hidden')this.hidden=false;}}}];
const pet={hidden:true,attributes:{},classList:{remove(name){if(name==='hidden')pet.hidden=false;}},setAttribute(name,value){this.attributes[name]=value;}};
const dataWorkbenchButton={dataset:{open:'database-workbench'},attributes:{},classList:{toggle(){}},getAttribute(){return null;},setAttribute(name,value){this.attributes[name]=value;},removeAttribute(name){delete this.attributes[name];}};
let roleTabClicks=0,loadUsersCalls=0,activeCommonTool='database';
const rolesTab={id:'manageRoles',hidden:true,attributes:{},dataset:{},classList:{toggle(){}},getAttribute(name){return this.attributes[name]||null;},setAttribute(name,value){this.attributes[name]=value;},removeAttribute(name){delete this.attributes[name];},click(){roleTabClicks++;}};
const jsonToolTab={click(){activeCommonTool='json';}};
const pageTitle={textContent:''};
const toasts=[];
const toastEvents=[];
let clickHandler, delegatedClickHandler;
let selectedDocTab;
const location = new URL('https://manager.test/jxai/manager');
const context=vm.createContext({
 URL, URLSearchParams,
 history:{pushState(_state,_title,url){location.href=url.href;}},
 managerCurrentUser:{username:'reader',is_admin:false,allowed_menus:['dashboard','common-tools:json','system:runtime-logs','system:roles']},
 expandManagerRolePermissions:values=>new Set(values),
 document:{
  addEventListener(type,handler){if(type==='click'){if(clickHandler)delegatedClickHandler=handler;else clickHandler=handler;}},
  querySelector(selector){return selector==='[data-common-tool-tab="json"]'?jsonToolTab:null;},
  querySelectorAll(selector){if(selector==='#managerNav button[data-view]')return navButtons;if(selector==='#managerNav .nav-group[data-nav-group]')return navGroups;if(selector.includes('#view-data-distribution [data-open]'))return [dataWorkbenchButton];return [];},
 },
 window:{location,selectManagerDocumentationTab:tab=>{selectedDocTab=tab;},addEventListener(){},showManagerPermissionToast:(message,event)=>{toasts.push(message);toastEvents.push(event);},fadeManagerView(){}},
 $:id=>id==='wichat-pet'?pet:id==='manageRoles'?rolesTab:id==='pageTitle'?pageTitle:null,
 api:()=>Promise.resolve({}),
 loadCommonTools:()=>{activeCommonTool='database';},
 loadUsers:()=>{loadUsersCalls++;},
});
vm.runInContext(source,context);

const roleSource=fs.readFileSync('static/manager/users/roles.js','utf8');
const legacyPermissionSource=roleSource.split('const managerRoleCardIcons')[0]
  +'globalThis.expandLegacyPermissions=expandManagerRolePermissions;globalThis.roleGroups=managerRolePermissionGroups;';
const legacyPermissionContext=vm.createContext({});
vm.runInContext(legacyPermissionSource,legacyPermissionContext);
context.expandManagerRolePermissions=legacyPermissionContext.expandLegacyPermissions;
const legacyCommonToolsUser={username:'legacy-reader',is_admin:false,allowed_menus:['dashboard','common-tools']};
const workbenchUser={username:'workbench-reader',is_admin:false,allowed_menus:['dashboard','common-tools:database-workbench']};
assert.deepEqual({...context.managerResolveRoleView('common-tools',legacyCommonToolsUser)},
 {view:'common-tools',tab:'common-tools:aes'},
 'legacy Common Tools access opens Common Tools instead of the Data Workbench');
assert.equal(context.managerCanAccessPermission('common-tools:database-workbench',legacyCommonToolsUser),false,
 'legacy Common Tools access does not grant the separately permissioned Data Workbench');
assert.deepEqual({...context.managerResolveRoleView('data-distribution',legacyCommonToolsUser)},
 {view:'data-distribution',tab:'data-distribution:query'},
 'the legacy database-query permission follows the moved query panel into Data Management');
assert.equal(context.managerResolveRoleView('common-tools',workbenchUser),null,
 'Data Workbench permission does not make the Common Tools menu available');
assert.equal(context.managerResolveRoleView('data-distribution',workbenchUser),null);
assert.equal(context.managerResolveRoleView('database-workbench',workbenchUser),null);
assert.equal(context.managerResolveRoleView('database-workbench',{
 allowed_menus:['dashboard','data-distribution:database-workbench'],
}),null,'a retired Workbench permission cannot open its route');
assert.equal(context.managerInitialRoleView('database-workbench',workbenchUser),'dashboard');
assert.deepEqual({...context.managerResolveRoleView('database-workbench',{
 allowed_menus:['dashboard','data-distribution:query'],
})},{view:'database-workbench'},'Data Query permission grants access to the Workbench');

const roleGroups=legacyPermissionContext.roleGroups;
const sidebarTemplate=fs.readFileSync('templates/manager/sidebar.html','utf8');
const commonToolsTemplate=fs.readFileSync('templates/manager/common-tools.html','utf8');
const dataManagementTemplate=fs.readFileSync('templates/manager/data-distribution.html','utf8');
const commonToolsPermissions=roleGroups.find(([name])=>name==='常用工具')[1].map(([permission])=>permission);
const dataManagementPermissions=roleGroups.find(([name])=>name==='数据管理')[1].map(([permission])=>permission);
assert.ok(!commonToolsPermissions.includes('data-distribution:database-workbench'));
assert.ok(!dataManagementPermissions.includes('data-distribution:database-workbench'));
assert.ok(dataManagementPermissions.includes('data-distribution:query'));
assert.match(sidebarTemplate,/data-view="data-distribution"[\s\S]*?数据管理/,
 'the actual sidebar keeps Data Management as its own navigation entry');
assert.match(sidebarTemplate,/data-view="common-tools"[\s\S]*?常用工具/,
 'the actual sidebar keeps Common Tools as its own navigation entry');
assert.doesNotMatch(commonToolsTemplate,/data-common-tool-(?:tab|panel)="database"/,
 'the moved database query no longer exists in the Common Tools page');
assert.match(dataManagementTemplate,/data-data-management-tab="query"/,
 'the database query has a real tab in the Data Management page');

assert.equal(context.managerHasFullMenuAccess({is_admin:true}),true);
assert.equal(context.managerHasFullMenuAccess({is_admin:false,role_name:'管理员'}),false);
assert.equal(context.managerResolveRoleView('chat'),null);
assert.deepEqual({...context.managerResolveRoleView('common-tools')},{view:'common-tools',tab:'common-tools:json'});
assert.deepEqual({...context.managerResolveRoleView('users')},{view:'users',tab:'system:roles'});
assert.equal(context.managerInitialRoleView('app-config'),'runtime-logs');

context.applyManagerRoleMenus();
assert.ok(navButtons.every(button=>button.hidden===false),'unassigned menus stay visible');
const deniedMenu=navButtons.find(button=>button.dataset.view==='chat');
const allowedMenu=navButtons.find(button=>button.dataset.view==='common-tools');
assert.equal(deniedMenu.attributes['aria-disabled'],'true');
assert.equal(deniedMenu.dataset.managerPermissionDenied,'true');
assert.equal(deniedMenu.dataset.managerPermissionHint,'当前角色用户无权访问此功能！');
assert.equal(allowedMenu.attributes['aria-disabled'],'false');
assert.equal(allowedMenu.dataset.managerPermissionDenied,'false');
assert.equal(dataWorkbenchButton.attributes['aria-disabled'],'true','the Data Workbench entry requires Data Query');
const reader=context.managerCurrentUser;
context.managerCurrentUser={...reader,allowed_menus:['dashboard','data-distribution:query']};
context.applyManagerRoleMenus();
assert.equal(dataWorkbenchButton.attributes['aria-disabled'],'false','Data Query enables the Workbench entry');
context.managerCurrentUser=reader;
context.applyManagerRoleMenus();
assert.equal(navGroups[0].hidden,false);
assert.equal(pet.hidden,false);
assert.equal(rolesTab.hidden,false,'role-only permission exposes the roles tab');
assert.match(source,/if\(name==='users'&&managerCanAccessPermission\('system:user-list'\)\)loadUsers\(\);/);
assert.doesNotMatch(source,/refreshPermissionTitles|setAttribute\('title',hint\)/,'denied navigation does not add a hover or native permission popup');

const deniedMenuEvent={clientX:321,clientY:654,target:{closest:selector=>selector==='#managerNav button[data-view]'?{}:null}};
context.switchView('chat',true,deniedMenuEvent);
assert.equal(toasts.length,1,'a denied sidebar click shows exactly one permission message');
assert.equal(toastEvents.at(-1),deniedMenuEvent,'sidebar permission feedback receives the click event');
const contentDeniedEvent={clientX:321,clientY:654,target:{closest:()=>null}};
context.switchView('chat',true,contentDeniedEvent);
assert.equal(toasts.at(-1),'当前角色用户无权访问此功能！');
assert.equal(toastEvents.at(-1),contentDeniedEvent,'content-area denied entry keeps the permission bubble');
assert.equal(context.switchView('database-workbench',false),false,'a direct route cannot bypass Data Query permission');
function clickTab(tab){
 const event={target:{closest:selector=>selector==='#wichat-pet'?null:selector.includes('#manageRoles')||selector.includes('data-common-tool-tab')?tab:null},prevented:false,stopped:false,preventDefault(){this.prevented=true;},stopImmediatePropagation(){this.stopped=true;}};
 clickHandler(event);
 return event;
}
assert.equal(context.managerCanAccessPermission(context.managerPermissionForTab({closest:()=>({id:'',dataset:{commonToolTab:'json'}})})),true);
const deniedTab=clickTab({id:'',dataset:{commonToolTab:'aes'}});
assert.equal(deniedTab.prevented,true);
assert.equal(deniedTab.stopped,true);
assert.equal(toasts.at(-1),'当前角色无权访问此页签');
const allowedTab=clickTab({id:'',dataset:{commonToolTab:'json'}});
assert.equal(allowedTab.prevented,false);
assert.equal(allowedTab.stopped,false);
context.switchView('users',false);
assert.equal(roleTabClicks,1,'role-only users menu opens the permitted roles tab');
assert.equal(loadUsersCalls,0,'role-only users menu does not request user records');
vm.runInContext('managerDatabaseWorkbenchOpen=true;',context);
context.switchView('common-tools',false);
assert.equal(activeCommonTool,'json','Common Tools stays on its granted tab while a workbench view is open');
context.managerCurrentUser.allowed_menus=['dashboard','system:user-list'];
rolesTab.hidden=true;
context.applyManagerRoleMenus();
assert.equal(rolesTab.hidden,false,'user-list-only permission keeps the roles tab visible');
assert.equal(rolesTab.attributes['aria-disabled'],'true');
const deniedRoleTab=clickTab(rolesTab);
assert.equal(deniedRoleTab.prevented,true);
assert.equal(deniedRoleTab.stopped,true);
assert.equal(toasts.at(-1),'当前角色无权访问此页签');
console.log('PASS role menus remain visible, denied clicks explain access, and allowed tabs resolve by permission');

const helpOnly={status:'approved',allowed_menus:['help']};
const oldApiRole={status:'approved',allowed_menus:['tools']};
const customOnly={status:'approved',allowed_menus:['tools:custom']};
assert.equal(context.managerResolveRoleView('tools',helpOnly).tab,'help');
assert.equal(context.managerResolveRoleView('tools',oldApiRole).tab,'tools:docs');
assert.equal(context.managerResolveRoleView('help',oldApiRole),null);
assert.equal(context.managerCanAccessPermission('tools:docs',helpOnly),false);
context.managerCurrentUser=helpOnly;
location.href='https://manager.test/jxai/manager?view=help&helpDoc=01-readme.md#intro';
context.switchView(context.managerInitialRoleView(context.managerViewFromUrl()),false);
assert.equal(selectedDocTab,'help');
assert.equal(location.hash,'#intro');
assert.equal(context.switchView('tools',true,null,'custom'),false);
assert.equal(selectedDocTab,'help');
context.managerCurrentUser=oldApiRole;
context.switchView('tools',true,null,'custom');
assert.equal(selectedDocTab,'custom');
assert.equal(location.searchParams.get('docTab'),'custom');
context.switchView(context.managerViewFromUrl(),false);
assert.equal(selectedDocTab,'custom');
context.managerCurrentUser=customOnly;
location.href='https://manager.test/jxai/manager?view=tools';
context.switchView(context.managerViewFromUrl(),false);
assert.equal(selectedDocTab,'custom');
