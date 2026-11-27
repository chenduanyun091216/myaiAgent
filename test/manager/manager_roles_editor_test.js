const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const roleCss=fs.readFileSync('static/manager/users/roles.css','utf8');
assert.match(roleCss,/\.manager-role-sidebar \{[^}]*border:1px solid color-mix\(in srgb,var\(--role-selected-border\) 45%,transparent\)[^}]*background:rgba\(255,255,255,\.24\);/,'role cards should sit inside a softly outlined translucent group');
assert.match(roleCss,/\.manager-role-item \{[^}]*background:rgba\(255,255,255,\.62\);/,'role cards should keep a translucent surface');

async function main(){
 const handlers={},requests=[],alerts=[];
 const elements=new Map();
 let inputs=[],roles=[
  {id:1,name:'系统管理员',kind:'system',menus:[]},
  {id:2,name:'管理员',kind:'admin',menus:[]},
  {id:3,name:'普通用户',kind:'regular',menus:['dashboard','chat','wichat','users']},
 ];
 const get=id=>{
  if(!elements.has(id))elements.set(id,{hidden:true,dataset:{},value:'',readOnly:false,classList:{toggle(){}},
   setAttribute(name,value){this[name]=value;},
   addEventListener(type,callback){handlers[`${id}:${type}`]=callback;},
   querySelectorAll(selector){return selector.includes(':checked')?inputs.filter(input=>input.checked):inputs;},
   focus(){},
   set innerHTML(value){this.markup=value;if(id==='managerRoleMenus')inputs=[...value.matchAll(/<input\b[^>]*>/g)].map(match=>({value:match[0].match(/value="([^"]+)"/)?.[1]||'',checked:/\schecked(?:\s|>)/.test(match[0]),disabled:/\sdisabled(?:\s|>)/.test(match[0])}));},
   get innerHTML(){return this.markup||'';},
  });
  return elements.get(id);
 };
 let rejectSave=false,refreshes=0,promptValue='报表角色',confirmValue=true;
 const confirmations=[];
 const context={
  $:get,document:{querySelector:()=>get('toolbar')},managerRoles:[],managerCurrentUser:{is_admin:true},escapeHtml:value=>String(value).replaceAll('<','&lt;'),
  uiConfirm:async message=>{confirmations.push(message);return confirmValue;},loadUsers:async()=>{refreshes++;},uiPrompt:async()=>promptValue,uiAlert:message=>alerts.push(message),
  api:async(path,options)=>{
   requests.push({path,options});
   if(path.endsWith('/roles')&&options?.method==='POST'){
    if(rejectSave)throw new Error('角色名称重复');
    const body=JSON.parse(options.body);
    const existing=roles.find(role=>role.id===body.id);
    if(existing){existing.name=body.name;existing.menus=body.menus;}
    else roles.push({id:4,name:body.name,kind:'regular',menus:body.menus});
    return {success:true};
   }
   return {roles};
  },
 };
 vm.createContext(context);
 vm.runInContext(fs.readFileSync('static/manager/users/roles.js','utf8'),context);
 await get('manageRoles').onclick();
 assert.equal(get('managerRoleForm').hidden,false);
 assert.equal(get('managerUsersPanel').hidden,true);
 assert.equal(get('manageRoles')['aria-selected'],'true');
 assert.match(get('managerRoleList').innerHTML,/系统管理员/);
 assert.match(get('managerRoleList').innerHTML,/全部菜单与管理权限/);
 assert.match(get('managerRoleList').innerHTML,/manager-role-card-icon/);
 assert.doesNotMatch(get('managerRoleList').innerHTML,/data-delete-role="1"/);
 assert.match(get('managerRoleList').innerHTML,/data-delete-role="2"/);
 assert.match(get('managerRoleList').innerHTML,/data-delete-role="3"/);
 assert.doesNotMatch(get('managerRoleList').innerHTML,/data-rename-role="1"|data-rename-role="2"/);
 assert.match(get('managerRoleList').innerHTML,/data-rename-role="3"/);
 assert.equal(inputs.find(input=>input.value==='dashboard').checked,true);
 assert.equal(inputs.find(input=>input.value==='dashboard').disabled,true);
 assert.match(get('managerRoleMenus').innerHTML,/数据分发/);
 assert.match(get('managerRoleMenus').innerHTML,/系统管理/);
 assert.match(get('managerRoleMenus').innerHTML,/manager-role-menu-group/);
 assert.match(get('managerRoleMenus').innerHTML,/manager-role-menu-icon/);
 assert.match(get('managerRoleMenus').innerHTML,/quick-access-pool-icon/);
 assert.doesNotMatch(get('managerRoleMenus').innerHTML,/<svg class="manager-role-menu-icon"/);
 assert.deepEqual([...get('managerRoleMenus').innerHTML.matchAll(/<h4>(.*?)<\/h4>/g)].map(match=>match[1]),['工作空间','AI工作区','知识资产','数据管理','常用工具','文档手册','系统管理']);
 await handlers['managerRoleList:click']({target:{closest:selector=>selector==='[data-role-id]'?{dataset:{roleId:'3'}}:null}});
 const usersTemplate=fs.readFileSync('templates/manager/users.html','utf8');
 assert.doesNotMatch(usersTemplate,/id="managerRoleName"|manager-role-heading/);
 assert.match(usersTemplate,/<h3 class="manager-role-title">角色配置<\/h3>\s*<div id="managerRoleList" class="manager-role-list"><\/div>/);
 assert.match(usersTemplate,/manager-role-list-actions/);
 assert.match(usersTemplate,/id="managerRoleIntro" class="manager-role-intro"/);
 assert.match(usersTemplate,/id="newManagerRole"[^>]*>[\s\S]*manager-button-icon/);
 assert.match(get('managerRoleList').innerHTML,/class="manager-role-item is-selected" data-role-id="3"/);
 assert.match(get('managerRoleIntro').textContent,/正在编辑“普通用户”/,'selected role must be named as the current edit target');
 assert.deepEqual(inputs.filter(input=>input.checked).map(input=>input.value),['dashboard','wichat','chat','system:user-list']);
 await get('newManagerRole').onclick();
 assert.match(get('managerRoleList').innerHTML,/报表角色/);
 assert.match(get('managerRoleList').innerHTML,/class="manager-role-item is-selected" data-role-id="4"/);
 assert.equal(get('managerRoleForm').dataset.roleId,'4');
 assert.equal(inputs.find(input=>input.value==='dashboard').checked,true);
 inputs.find(input=>input.value==='chat').checked=true;
 const beforeCancel=requests.length;
 confirmValue=false;
 await handlers['managerRoleForm:submit']({preventDefault(){}});
 assert.equal(requests.length,beforeCancel,'cancel must not save or reload');
 assert.equal(inputs.find(input=>input.value==='chat').checked,true);
 confirmValue=true;
 await handlers['managerRoleForm:submit']({preventDefault(){}});
 const saved=JSON.parse(requests.filter(request=>request.path.endsWith('/roles')&&request.options?.method==='POST').at(-1).options.body);
 assert.deepEqual(saved,{id:4,name:'报表角色',menus:['dashboard','chat']});
 assert.equal(refreshes,1);
 assert.equal(alerts.length,0,'confirmed save must not open a success dialog');
 promptValue='分析角色';
 await handlers['managerRoleList:click']({target:{closest:selector=>selector==='[data-role-id]'?{dataset:{roleId:'4'}}:selector==='[data-rename-role]'?{dataset:{renameRole:'4'}}:null}});
 assert.match(get('managerRoleList').innerHTML,/分析角色/);
 assert.equal(get('managerRoleForm').dataset.roleId,'4');
 assert.equal(refreshes,2);
 const renamed=JSON.parse(requests.filter(request=>request.path.endsWith('/roles')&&request.options?.method==='POST').at(-1).options.body);
 assert.deepEqual(renamed,{id:4,name:'分析角色',menus:['dashboard','chat']});
 rejectSave=true;
 inputs.find(input=>input.value==='system:user-list').checked=true;
 await handlers['managerRoleForm:submit']({preventDefault(){}});
 assert.equal(get('managerRoleForm').dataset.roleId,'4');
 assert.equal(inputs.find(input=>input.value==='system:user-list').checked,true);
 assert.equal(alerts.at(-1),'角色名称重复');
 assert.equal(elements.has('cancelManagerRole'),false);
 get('managerUsersTab').onclick();
 assert.equal(get('managerRoleForm').hidden,true);
 assert.equal(get('managerUsersPanel').hidden,false);
 assert.equal(get('managerUsersTab')['aria-selected'],'true');
 console.log('PASS role editor defaults, prompt creation, selection and failure retention');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
