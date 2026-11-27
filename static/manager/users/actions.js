async function resetUserPassword(username){const admin=!!managerCurrentUser?.is_admin,requiresCurrentPassword=!admin||username===managerCurrentUser?.username,backdrop=$('modal'),card=backdrop.querySelector('.modal-card'),message=$('modalMessage'),input=$('modalInput'),actions=card.querySelector('.modal-actions'),form=document.createElement('form');form.className='user-password-form';form.innerHTML=`${requiresCurrentPassword?'<label>原密码<input name="current_password" type="password" required autocomplete="current-password"></label>':''}<label>新密码<input name="password" type="password" minlength="8" maxlength="64" required autocomplete="new-password"></label><label>确认新密码<input name="password_confirm" type="password" minlength="8" maxlength="64" required autocomplete="new-password"></label>`;card.querySelector('.user-edit-form,.user-create-form,.user-password-form')?.remove();card.insertBefore(form,actions);$('modalTitle').textContent='修改密码';message.textContent=requiresCurrentPassword?'请输入原密码，再输入两次新密码。':'请输入新密码并再次确认。';input.classList.add('hidden');$('modalCancel').classList.remove('hidden');$('modalOk').textContent='保存密码';$('modalOk').disabled=false;openUserDialog(backdrop);const close=()=>closeUserDialog(backdrop,()=>form.remove());$('modalCancel').onclick=close;$('modalOk').onclick=async()=>{if(!(typeof managerReportValidity==='function'?managerReportValidity(form):form.reportValidity()))return;const values=Object.fromEntries(new FormData(form));if(values.password!==values.password_confirm){message.textContent='两次新密码不一致';return;}$('modalOk').disabled=true;try{const payload={credentials:await encryptManagerCredentials(username,values.password,values.password_confirm)};if(requiresCurrentPassword)payload.current_credentials=await encryptManagerCredentials(username,values.current_password);await api(`/myai/apijson/manager/users/${encodeURIComponent(username)}`,{method:'PUT',body:JSON.stringify(payload)});$('modalOk').disabled=false;await close();await uiAlert('密码已更新');}catch(error){message.textContent=error.message;}finally{$('modalOk').disabled=false;}};form.querySelector('input').focus();}
function openUserDialog(backdrop){backdrop.classList.add('modal-confirm-dialog');backdrop.classList.remove('modal-confirm-closing');backdrop.classList.remove('hidden');}
function closeUserDialog(backdrop,cleanup){return new Promise(resolve=>{const done=()=>{cleanup?.();backdrop.classList.add('hidden');backdrop.classList.remove('modal-confirm-closing','modal-confirm-dialog');resolve();};if(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)return done();backdrop.classList.add('modal-confirm-closing');setTimeout(done,220);});}
async function userAction(username,action){if(action==='promote-admin'&&!await uiConfirm(`将用户“${username}”设为管理员后，该账号将获得全部管理员权限。继续吗？`))return;if(action==='demote-admin'&&!await uiConfirm(`确定取消用户“${username}”的管理员权限吗？`))return;try{await api(`/myai/apijson/manager/users/${encodeURIComponent(username)}/${action}`,{method:'POST'});loadUsers();}catch(e){uiAlert(e.message);}}
async function editUser(username){
 try{
  const data=await api('/myai/apijson/manager/users'),user=(data.users||[]).find(item=>item.username===username)||{},isAdmin=!!managerCurrentUser?.is_admin;
  const backdrop=$('modal'),card=backdrop.querySelector('.modal-card'),message=$('modalMessage'),input=$('modalInput'),actions=card.querySelector('.modal-actions'),form=document.createElement('div');
  form.className=`user-edit-form${isAdmin?' has-abao-config':''}`;
  form.innerHTML='<div class="user-edit-main"><label>用户名<input data-field="username" maxlength="64" disabled></label><label>姓名（最多100字符）<input data-field="full_name" maxlength="100"></label><label>角色<select data-field="role_id" aria-label="角色"></select></label><label>单位（最多255字符）<input data-field="organization" maxlength="255"></label><label>申请说明（最多1000字符）<textarea data-field="application_reason" maxlength="1000" rows="3"></textarea></label></div>';
  if(isAdmin)form.innerHTML+='<section class="user-edit-abao"><h4>A宝个性化配置</h4><label>A宝用户画像（最多1000字符）<textarea data-field="abao_profile" maxlength="1000" rows="4" placeholder="例如：负责财务数据核对，偏好简明分步说明"></textarea></label><label>A宝表达偏好（最多1000字符）<textarea data-field="abao_style" maxlength="1000" rows="4" placeholder="例如：称呼我为小林，先给结论，再列步骤"></textarea></label><small>A宝只使用这些资料调整回答方式，不会据此改变用户权限；留空时使用默认风格。</small></section>';
  form.querySelector('[data-field="username"]').value=username;
  const roleInput=form.querySelector('[data-field="role_id"]'),canEditRole=isAdmin&&user.role_kind!=='system'&&!!user.role_id;
  if(canEditRole){const roles=(await api('/myai/apijson/manager/roles/query',{method:'POST',body:'{}'})).roles||[];roleInput.innerHTML=roles.filter(role=>role.kind!=='system').map(role=>`<option value="${role.id}">${escapeHtml(role.name)}</option>`).join('');roleInput.value=String(user.role_id||'');}
  else{roleInput.innerHTML=`<option>${escapeHtml(user.role_name||'系统管理员')}</option>`;roleInput.disabled=true;}
  form.querySelector('[data-field="full_name"]').value=user.full_name||'';
  form.querySelector('[data-field="organization"]').value=user.organization||'';
  form.querySelector('[data-field="application_reason"]').value=user.application_reason||'';
  if(isAdmin){form.querySelector('[data-field="abao_profile"]').value=user.abao_profile||'';form.querySelector('[data-field="abao_style"]').value=user.abao_style||'';}
  const detailsPayload = isAdmin && user.id ? addEmployeeDetails(form, user, data.users) : () => ({});
  card.querySelector('.user-edit-form')?.remove();
  card.querySelector('.user-edit-close')?.remove();
  card.insertBefore(form,actions);
  const closeButton=document.createElement('button');
  closeButton.type='button';
  closeButton.className='user-edit-close';
  closeButton.setAttribute('aria-label','关闭用户信息编辑');
  closeButton.textContent='×';
  card.insertBefore(closeButton,form);
  const close=()=>closeUserDialog(backdrop,()=>{form.remove();closeButton.remove();});
  $('modalTitle').textContent='编辑信息';message.textContent='修改用户资料与角色，用户名不可修改';input.classList.add('hidden');$('modalCancel').classList.remove('hidden');$('modalOk').textContent='保存';$('modalOk').classList.remove('danger');$('modalOk').disabled=false;openUserDialog(backdrop);
  $('modalCancel').onclick=close;
  closeButton.onclick=close;
  $('modalOk').onclick=async()=>{if(canEditRole&&!roleInput.value){uiAlert('请选择有效角色');return;}try{const details=detailsPayload(),hasDetails=!!details.employee_details,target=encodeURIComponent(username);
   await api(hasDetails ? `/myai/apijson/manager/employee-profiles/${target}/upsert` : `/myai/apijson/manager/users/${target}`,
    {method:hasDetails?'POST':'PUT',body:JSON.stringify({...details,...(canEditRole?{role_id:Number(roleInput.value)}:{}),full_name:form.querySelector('[data-field="full_name"]').value,organization:form.querySelector('[data-field="organization"]').value,application_reason:form.querySelector('[data-field="application_reason"]').value,...(isAdmin?{abao_profile:form.querySelector('[data-field="abao_profile"]').value,abao_style:form.querySelector('[data-field="abao_style"]').value}:{})})});await close();loadUsers();}catch(error){message.textContent=error.message;}};
  form.querySelector('[data-field="full_name"]').focus();
 }catch(error){uiAlert(error.message);}
}

function addEmployeeDetails(form, user, users) {
 const details = document.createElement('details');
 details.className = 'user-employee-details';
 details.innerHTML = '<summary>更多信息</summary><div class="user-employee-content"><p role="status"></p></div>';
 form.append(details);
 const summary = details.querySelector('summary');
 const content = details.querySelector('.user-employee-content');
 const status = content.querySelector('p');
 let expanded = false;
 let motion;
 function updateContent(update) {
  const from = details.open ? content.getBoundingClientRect().height : 0;
  motion?.cancel();
  update();
  const to = expanded ? content.getBoundingClientRect().height : 0;
  content.inert = !expanded;
  const settle = () => {
   if (!expanded) details.open = false;
  };
  if (!content.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches || from === to) {
   settle();
   return;
  }
  motion = content.animate([{height: from + 'px'}, {height: to + 'px'}], {
   duration: 420, easing: 'ease-in-out', fill: 'both',
  });
  const animation = motion;
  animation.onfinish = () => {
   settle();
   animation.cancel();
  };
 }
 summary.addEventListener('click', event => {
  event.preventDefault();
  updateContent(() => {
   expanded = !expanded;
   if (expanded) {
    details.open = true;
    if (!fields && !loading) status.textContent = '正在读取扩展资料…';
   }
  });
  if (expanded) loadDetails();
 });
 let fields;
 let loading = false;
 const changed = new Set();
 async function loadDetails() {
  if (fields || loading) return;
  loading = true;
  try {
   const result = await api('/myai/apijson/manager/employee-profiles/query', {
    method: 'POST', body: JSON.stringify({username: user.username}),
   });
   const fieldset = document.createElement('div');
   const supervisorOptions = users.filter(item => item.id !== user.id).map(item =>
    `<option value="${escapeHtml(String(item.id))}">${escapeHtml(item.full_name || item.username)}（${escapeHtml(item.username)}）</option>`
   ).join('');
   fieldset.innerHTML = `
    <fieldset><legend>组织与岗位</legend>
     <label>所属公司<input name="company" maxlength="255"></label>
     <label>部门<input name="department" maxlength="255"></label>
     <label>团队<input name="team" maxlength="255"></label>
     <label>岗位<input name="position" maxlength="255"></label>
     <label>职称<input name="job_title" maxlength="255"></label>
     <label>直属领导<select name="supervisor_id"><option value="">未设置</option>${supervisorOptions}</select></label>
     <label>工作地点<input name="work_location" maxlength="255"></label>
     <label>入职日期<input name="hire_date" type="date"></label>
    </fieldset>
    <fieldset><legend>个人资料</legend>
     <label>性别<select name="gender"><option value="">未设置</option><option>女</option><option>男</option><option>其他</option></select></label>
     <label>出生日期<input name="birth_date" type="date"></label>
     <label>联系电话<input name="phone" type="tel" maxlength="64"></label>
     <label class="modal-toggle user-birthday-switch"><span>启用生日祝福</span><input name="birthday_enabled" type="checkbox" role="switch"><i aria-hidden="true"></i></label>
    </fieldset>
    <fieldset><legend>家庭与紧急联系</legend>
     <label>家庭住址<textarea name="home_address" maxlength="500" rows="2"></textarea></label>
     <label>紧急联系人<input name="emergency_contact" maxlength="100"></label>
     <label>紧急联系电话<input name="emergency_phone" type="tel" maxlength="64"></label>
    </fieldset>`;
   fields = [...fieldset.querySelectorAll('[name]')];
   for (const field of fields) {
    const value = result.details[field.name];
    if (field.type === 'checkbox') field.checked = value === true;
    else field.value = value ?? '';
   }
   fieldset.addEventListener('change', event => changed.add(event.target.name));
   fieldset.addEventListener('input', event => changed.add(event.target.name));
   updateContent(() => {
    content.append(fieldset);
    status.textContent = '';
   });
  } catch (error) {
   updateContent(() => {
    status.textContent = `读取失败：${error.message}。收起后重新展开可重试。`;
   });
  } finally {
   loading = false;
  }
 }
 return () => changed.size ? {employee_user_id: user.id, employee_details: Object.fromEntries(fields.filter(field => changed.has(field.name)).map(field => [
  field.name,
  field.type === 'checkbox' ? field.checked :
   field.name === 'supervisor_id' ? (field.value ? Number(field.value) : null) : field.value,
 ]))} : {};
}

async function createManagerUser(){let roles;try{roles=(await api('/myai/apijson/manager/roles/query',{method:'POST',body:'{}'})).roles||[];}catch(error){return uiAlert('角色列表加载失败：'+error.message);}const assignableRoles=roles.filter(role=>role.kind!=='system');if(!assignableRoles.length)return uiAlert('暂无可分配角色');const defaultRole=assignableRoles.find(role=>role.kind==='regular'&&role.name==='普通用户')||assignableRoles.find(role=>role.kind==='regular')||assignableRoles[0],roleOptions=assignableRoles.map(role=>`<option value="${escapeHtml(role.id)}"${role.id===defaultRole.id?' selected':''}>${escapeHtml(role.name)}</option>`).join(''),backdrop=$('modal'),card=backdrop.querySelector('.modal-card'),message=$('modalMessage'),input=$('modalInput'),actions=card.querySelector('.modal-actions'),form=document.createElement('form');form.className='user-create-form';form.innerHTML=`<label>用户名（最多64字符）<input name="username" pattern="[A-Za-z][A-Za-z0-9_]*" title="只能包含字母、下划线和数字，且必须以字母开头" maxlength="64" required autocomplete="off"></label><label>密码<input name="password" type="password" minlength="8" maxlength="64" required autocomplete="new-password"></label><label>姓名（可选，最多100字符）<input name="full_name" maxlength="100"></label><label>角色<select name="role_id" required>${roleOptions}</select></label><label>单位（可选，最多255字符）<input name="organization" maxlength="255"></label><label>申请说明（可选，最多1000字符）<textarea name="application_reason" maxlength="1000"></textarea></label>`;card.querySelector('.user-edit-form,.user-create-form')?.remove();card.insertBefore(form,actions);$('modalTitle').textContent='新增用户';message.textContent='用户名和密码要求与注册页面一致；创建后账号立即生效';input.classList.add('hidden');$('modalCancel').classList.remove('hidden');$('modalOk').textContent='创建用户';openUserDialog(backdrop);const close=()=>closeUserDialog(backdrop,()=>form.remove());$('modalCancel').onclick=close;$('modalOk').onclick=async()=>{if(!(typeof managerReportValidity==='function'?managerReportValidity(form):form.reportValidity()))return;const values=Object.fromEntries(new FormData(form));$('modalOk').disabled=true;try{await api('/myai/apijson/manager/users',{method:'POST',body:JSON.stringify({credentials:await encryptManagerCredentials(values.username,values.password),role_id:Number(values.role_id),full_name:values.full_name,organization:values.organization,application_reason:values.application_reason})});await close();await loadUsers();uiAlert('用户创建成功，可立即登录');}catch(error){message.textContent=error.message;$('modalOk').disabled=false;if(/用户名已存在/.test(error.message))await showDuplicateUsernameAlert();}finally{$('modalOk').disabled=false;}};form.querySelector('[name="username"]').focus();}
async function deleteManagerUser(username){if(!await uiConfirm(`确认彻底删除用户“${username}”？删除后该用户及其登录账号将无法恢复。`))return;try{await api(`/myai/apijson/manager/users/${encodeURIComponent(username)}`,{method:'DELETE'});await loadUsers();}catch(error){uiAlert(error.message);}}
const userEditStyle=document.createElement('style');userEditStyle.textContent=".user-edit-form,.user-create-form{display:grid;gap:10px;margin:8px 0 14px}.user-edit-form{grid-template-columns:minmax(0,1fr);gap:8px;min-height:0;overflow:auto}.user-edit-form.has-abao-config{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;flex:1 1 auto}.user-edit-main,.user-edit-abao{display:grid;align-content:start;gap:8px;min-width:0}.user-edit-abao{padding:12px;border:1px solid #dce8e5;border-radius:14px;background:linear-gradient(155deg,#f4fbf9,#fff)}.user-edit-abao h4{margin:0 0 2px;color:var(--text,#26374d);font-size:14px}.user-edit-abao small{color:#718096;font-size:11px;line-height:1.5}.user-edit-form label,.user-create-form label{display:grid;gap:5px;color:#5d6d83;font-size:13px}.user-edit-form input,.user-edit-form textarea,.user-create-form input,.user-create-form textarea{box-sizing:border-box;width:100%;padding:9px 10px;border:1px solid #dce5f1;border-radius:9px;background:#fff;color:#243653}.user-edit-form input:disabled{color:#7b8798;background:#f3f6fa}.user-edit-form textarea,.user-create-form textarea{resize:vertical;min-height:68px}.user-edit-form label{gap:4px;font-size:12px;line-height:1.4}.user-edit-form input,.user-edit-form textarea{padding:8px 9px;font-size:13px}.user-edit-form textarea{min-height:60px}.user-edit-abao textarea{min-height:92px}#modal :is(.user-edit-form,.user-create-form) select{box-sizing:border-box;width:100%;min-width:0;min-height:36px;padding:0 34px 0 10px;font-size:13px}.user-edit-form select:disabled{opacity:.7}.user-edit-close{position:absolute;top:10px;right:10px;z-index:3;display:grid;place-items:center;box-sizing:border-box;width:28px;min-width:28px;height:28px;min-height:28px;padding:0;border:1px solid var(--line,#dce5f1);border-radius:9px;color:var(--text,#26374d);background:var(--panel,#fff);font-size:19px;line-height:1;cursor:pointer}.user-edit-close:hover{background:var(--panel-hover,#f3f6fa)}#modal .modal-card:has(> .user-edit-form){position:relative;box-sizing:border-box;width:min(560px,calc(100vw - 32px));max-width:calc(100vw - 32px);max-height:calc(100vh - 32px)}#modal .modal-card:has(> .user-edit-form.has-abao-config){width:min(1000px,calc(100vw - 32px))}#modal .modal-card:has(> .user-edit-form) h3{padding-right:42px;font-size:14px}#modal .modal-card:has(> .user-edit-form)>.user-edit-form{flex:1 1 auto;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:0 2px 2px 0}#modal .modal-card:has(> .user-edit-form)>:is(h3,.modal-message,.modal-actions){flex:none}@media(max-width:760px){.user-edit-form.has-abao-config{grid-template-columns:minmax(0,1fr);gap:12px}#modal .modal-card:has(> .user-edit-form.has-abao-config){width:min(620px,calc(100vw - 32px))}}#view-users .user-management-toolbar{display:flex;gap:8px}";userEditStyle.textContent += ".user-employee-details{grid-column:1/-1;border-top:1px solid var(--line);padding-top:10px}.user-employee-details summary{cursor:pointer;padding:8px 0;font-weight:600}.user-employee-details p:empty{display:none}.user-employee-details fieldset{border:0;border-top:1px solid var(--line);margin:12px 0;padding:10px 0;min-width:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.user-employee-details legend{font-weight:600;padding-right:8px}.user-employee-details .user-birthday-switch{display:flex;align-self:end;align-items:center;gap:10px;width:max-content;min-height:36px;margin-top:0}#modal .user-employee-details .user-birthday-switch input:focus-visible+i{outline:2px solid var(--brand,#087b72)!important;outline-offset:2px!important}.user-employee-details :is(textarea[name=home_address],input[name=emergency_contact]){height:60px;min-height:60px}.user-employee-details textarea[name=home_address]{resize:none}@media(max-width:560px){.user-employee-details fieldset{grid-template-columns:minmax(0,1fr)}}";userEditStyle.textContent += ".user-employee-content{overflow:clip;display:flow-root}";document.head.append(userEditStyle);
const usersHeading=$('view-users')?.querySelector('h2');if(usersHeading)usersHeading.textContent='用户管理';const usersHint=$('view-users')?.querySelector('.view-title p');if(usersHint)usersHint.textContent='管理员可管理所有账号，普通用户仅可维护自己的信息。';
