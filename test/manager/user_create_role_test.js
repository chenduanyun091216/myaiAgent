const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const createSource=fs.readFileSync('static/manager/users/actions.js','utf8').split(/\r?\n/)
 .filter(line=>/^(?:async )?function (?:createManagerUser|openUserDialog|closeUserDialog)\(/.test(line)).join('\n');
const calls=[];
const alerts=[];
const duplicateMessage='当前用户名已存在';
let duplicate=false;
let duplicateAlerts=0;
const values={username:'alice',password:'Good!River82',role_id:'4',full_name:'Alice',organization:'Ops',application_reason:'管理员添加'};
const classList={add(){},remove(){}};
const modalOk={classList,disabled:false,textContent:'',onclick:null};
const form={
 className:'',
 innerHTML:'',
 querySelector(selector){return selector==='[name="username"]'?{focus(){}}:null;},
 reportValidity(){return true;},
 remove(){this.removed=true;},
};
const actions={};
const card={querySelector:selector=>selector==='.modal-actions'?actions:null,insertBefore(node){this.form=node;}};
const elements={
 modal:{classList,querySelector:()=>card},
 modalMessage:{textContent:''},
 modalInput:{classList},
 modalTitle:{textContent:''},
 modalCancel:{classList,onclick:null},
 modalOk,
};
function FormDataMock(){return Object.entries(values)[Symbol.iterator]();}
const context={
 $:id=>elements[id],
 api:async(path,options)=>{calls.push({path,options});if(duplicate && path.endsWith('/users'))throw new Error(duplicateMessage);return path.endsWith('/roles/query')?{roles:[{id:1,name:'系统管理员',kind:'system'},{id:2,name:'普通用户',kind:'regular'},{id:4,name:'分析角色',kind:'regular'}]}:{success:true};},
 document:{createElement:()=>form},
 window:{matchMedia:()=>({matches:true})},
 FormData:FormDataMock,
 managerReportValidity:()=>true,
 encryptManagerCredentials:async(username,password)=>({username,password}),
 escapeHtml:value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char])),
 loadUsers:async()=>{},
 uiAlert:async message=>{alerts.push(message);},
 showDuplicateUsernameAlert:async()=>{duplicateAlerts++;},
};
vm.createContext(context);
vm.runInContext(createSource,context);

(async()=>{
 await context.createManagerUser();
 assert.match(form.innerHTML,/name="role_id"/);
 assert.ok(form.innerHTML.indexOf('name="full_name"')<form.innerHTML.indexOf('name="role_id"'),'创建用户表单应将角色放在姓名后面');
 assert.match(form.innerHTML,/>普通用户</);
 assert.match(form.innerHTML,/>分析角色</);
 assert.doesNotMatch(form.innerHTML,/>系统管理员</);
 await modalOk.onclick();
 assert.equal(calls[0].path,'/jxai/apijson/manager/roles/query');
 assert.deepEqual(JSON.parse(calls[1].options.body),{
  credentials:{username:'alice',password:'Good!River82'},
  role_id:4,
  full_name:'Alice',
  organization:'Ops',
  application_reason:'管理员添加',
 });
 assert.deepEqual(alerts,['用户创建成功，可立即登录']);
 form.removed=false;
 duplicate=true;
 await context.createManagerUser();
 await modalOk.onclick();
 assert.equal(duplicateAlerts,1,'duplicate username opens the separate alert');
 assert.equal(elements.modalMessage.textContent,duplicateMessage);
 assert.equal(form.removed,false,'the form remains open with the entered values');
 assert.equal(modalOk.disabled,false,'the user can correct the username and retry');
 console.log('PASS manager-created users select and submit an assignable role');
})().catch(error=>{console.error(error);process.exitCode=1;});
