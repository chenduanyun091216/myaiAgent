const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
async function verify(admin,targetAdmin,closeOnly=false){
 const fields=new Map(),calls=[];
 const field=key=>{if(!fields.has(key))fields.set(key,{value:'',focus(){}});return fields.get(key);};
 const closeButton={setAttribute(name,value){this[name]=value;},remove(){this.removed=true;}};
 const form={querySelector:field,remove(){this.removed=true;}};
 const card={querySelector:()=>null,insertBefore(node){if(node===closeButton)this.closeButton=node;}};
 const elements=new Map();
 const get=id=>{if(!elements.has(id))elements.set(id,{classList:{hidden:false,add(name){if(name==='hidden')this.hidden=true;},remove(name){if(name==='hidden')this.hidden=false;}},querySelector:()=>card});return elements.get(id);};
 let reject=false;
 const context={$:get,document:{createElement:tag=>tag==='button'?closeButton:form},managerCurrentUser:{is_admin:admin},escapeHtml:String,loadUsers(){},uiAlert:assert.fail,openUserDialog:b=>{b.classList.remove('hidden');},closeUserDialog:(b,cleanup)=>{cleanup?.();b.classList.add('hidden');return Promise.resolve();},api:async(path,options)=>{
  calls.push({path,options});
  if(options?.method==='PUT'){if(reject)throw Error('保存失败');return {success:true};}
  if(path.includes('roles'))return {roles:[{id:3,name:'普通用户',kind:'regular'},{id:4,name:'分析员',kind:'regular'},{id:2,name:'管理员',kind:'admin'}]};
  return {users:[{username:'alice',role_id:3,role_name:targetAdmin?'管理员':'普通用户',is_admin:targetAdmin,full_name:'姓名',abao_profile:'测试画像',abao_style:'测试表达'}]};
 }};
 vm.createContext(context);
 const source=fs.readFileSync('static/manager/users/actions.js','utf8'),start=source.indexOf('async function editUser('),end=source.indexOf('\nasync function createManagerUser(',start);
 vm.runInContext(source.slice(start,end),context);
 await context.editUser('alice');
 assert.match(form.innerHTML,/full_name[\s\S]*角色<select[\s\S]*organization/);
 if(admin){assert.match(form.className,/has-abao-config/);assert.match(form.innerHTML,/user-edit-main[\s\S]*user-edit-abao/);assert.match(form.innerHTML,/data-field="abao_profile"/);assert.match(form.innerHTML,/data-field="abao_style"/);assert.equal(field('[data-field="abao_profile"]').value,'测试画像');assert.equal(field('[data-field="abao_style"]').value,'测试表达');}else{assert.doesNotMatch(form.innerHTML,/data-field="abao_profile"/);}
 assert.equal(card.closeButton,closeButton);assert.equal(closeButton.type,'button');assert.equal(closeButton['aria-label'],'关闭用户信息编辑');assert.equal(typeof closeButton.onclick,'function');
 if(closeOnly){closeButton.onclick();assert.equal(form.removed,true);assert.equal(closeButton.removed,true);assert.equal(get('modal').classList.hidden,true);return;}
 const role=field('[data-field="role_id"]');
 assert.equal(!!role.disabled,!admin);
 if(admin){assert.match(role.innerHTML,/>管理员</);assert.doesNotMatch(role.innerHTML,/系统管理员/);role.value='4';}
 reject=true;await get('modalOk').onclick();assert.equal(get('modalMessage').textContent,'保存失败');assert.equal(form.removed,undefined);
 reject=false;await get('modalOk').onclick();
 const body=JSON.parse(calls.at(-1).options.body);
 assert.equal(body.full_name,'姓名');
 if(admin){assert.equal(body.abao_profile,'测试画像');assert.equal(body.abao_style,'测试表达');}else{assert.equal('abao_profile' in body,false);}
 if(admin)assert.equal(body.role_id,4);else assert.equal('role_id' in body,false);
 assert.equal(form.removed,true);assert.equal(closeButton.removed,true);
}
(async()=>{await verify(true,false);await verify(true,true);await verify(false,false);await verify(true,false,true);console.log('PASS edit profile role placement, permission, close button, payload and failure retention');})().catch(error=>{console.error(error);process.exitCode=1;});
