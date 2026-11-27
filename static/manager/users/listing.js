function userAvatarMarkup(user){const initial=managerUserAvatarInitial(user),source=managerUserAvatarSource(user),avatar=`<span class="user-list-avatar${source?'':' manager-user-avatar-default'}" data-avatar-initial="${escapeHtml(initial)}">${source?managerAvatarImageMarkup(source,''):`<span class="manager-user-avatar-initial">${escapeHtml(initial)}</span>`}</span>`;if(!managerCurrentUser?.is_admin&&user.username!==managerCurrentUser?.username)return avatar;const target=managerCurrentUser?.is_admin?`data-edit-user-avatar="${escapeHtml(user.username)}"`:'data-edit-my-avatar';return `<button type="button" class="user-list-avatar-edit" ${target} aria-label="设置${escapeHtml(user.username)}的头像">${avatar}</button>`;}
function userRoleBadge(user){const role=user.role_kind==='system'?'system':user.is_admin?'admin':'regular',label=user.role_name||{system:'系统管理员',admin:'管理员',regular:'普通用户'}[role];return `<span class="user-role-badge user-role-${role}">${escapeHtml(label)}</span>`;}
let managerRoles=[];
function orderManagerUsers(users){return [...users].sort((left,right)=>Number(right.role_kind==='system')-Number(left.role_kind==='system'));}

function renderManagerUsersPage() {
  const totalPages = Math.max(1, Math.ceil(managerUserRows.length / managerUsersPageSize));
  managerUserPage = Math.min(managerUserPage, totalPages);
  const pageRows = managerUserRows.slice((managerUserPage - 1) * managerUsersPageSize, managerUserPage * managerUsersPageSize);
  $('userRows').innerHTML = pageRows.map(u => {
    const actions = managerCurrentUser?.is_admin ? `${u.status === 'pending' ? `<button class="scheduler-mini-btn user-management-action" onclick="userAction('${escapeHtml(u.username)}','approve')">通过</button> <button class="scheduler-mini-btn user-management-action is-danger" onclick="userAction('${escapeHtml(u.username)}','reject')">拒绝</button> ` : ''}<button class="scheduler-mini-btn user-management-action" onclick="editUser('${escapeHtml(u.username)}')">编辑信息</button> <button class="scheduler-mini-btn user-management-action" onclick="resetUserPassword('${escapeHtml(u.username)}')">修改密码</button> ${u.is_admin ? (u.role_kind==='system' ? '' : `${u.status === 'disabled' ? `<button class="scheduler-mini-btn user-management-action" onclick="userAction('${escapeHtml(u.username)}','restore')">恢复</button> ` : ''}<button class="scheduler-mini-btn user-management-action is-danger" onclick="userAction('${escapeHtml(u.username)}','demote-admin')">取消管理员</button>`) : `<button class="scheduler-mini-btn user-management-action" onclick="userAction('${escapeHtml(u.username)}','promote-admin')">设为管理员</button> ${u.status === 'disabled' ? `<button class="scheduler-mini-btn user-management-action" onclick="userAction('${escapeHtml(u.username)}','restore')">恢复</button>` : `<button class="scheduler-mini-btn user-management-action is-danger" onclick="userAction('${escapeHtml(u.username)}','disable')">停用</button>`} <button class="scheduler-mini-btn user-management-action is-danger" onclick="deleteManagerUser('${escapeHtml(u.username)}')">删除</button>`}` : `<button class="scheduler-mini-btn user-management-action" onclick="editUser('${escapeHtml(u.username)}')">编辑信息</button> <button class="scheduler-mini-btn user-management-action" onclick="resetUserPassword('${escapeHtml(u.username)}')">修改密码</button>`;
    const statusClass = `user-status-${['approved', 'pending', 'rejected', 'disabled'].includes(u.status) ? u.status : 'unknown'}`;
    const organization = u.organization || '-';
    const applicationReason = u.application_reason || '-';
    return `<tr><td>${userAvatarMarkup(u)}</td><td>${escapeHtml(u.username)}</td><td>${userRoleBadge(u)}</td><td>${escapeHtml(u.full_name || '-')}</td><td><span class="user-list-truncate" data-manager-tooltip-text="${escapeHtml(organization)}" aria-description="${escapeHtml(organization)}">${escapeHtml(organization)}</span></td><td><span class="user-list-truncate" data-manager-tooltip-text="${escapeHtml(applicationReason)}" aria-description="${escapeHtml(applicationReason)}">${escapeHtml(applicationReason)}</span></td><td><span class="user-status-badge ${statusClass}">${escapeHtml(userStatusLabel(u.status))}</span></td><td><button type="button" class="user-activity-bubble" data-user-activity="${escapeHtml(u.username)}">查看记录</button></td><td>${actions}</td></tr>`;
  }).join('') || '<tr><td colspan="9" class="data-table-empty">没有符合条件的用户</td></tr>';
  $('userPageInfo').textContent = `第${managerUserPage} / ${totalPages}页（共${managerUserRows.length}人）`;
  $('userPrevPage').disabled = managerUserPage <= 1;
  $('userNextPage').disabled = managerUserPage >= totalPages;
  document.querySelector('#view-users .user-list-pagination').hidden = managerUserRows.length <= managerUsersPageSize;
}

let managerUserRows = [];
let managerUserPage = 1;
let managerUsersRequest = 0;
const managerUsersPageSize = 20;
$('userPrevPage').onclick = () => { if (managerUserPage > 1) { managerUserPage -= 1; renderManagerUsersPage(); } };
$('userNextPage').onclick = () => { if (managerUserPage * managerUsersPageSize < managerUserRows.length) { managerUserPage += 1; renderManagerUsersPage(); } };
loadUsers = async function() {
  window.resetManagerUserActivity?.();
  const requestId = ++managerUsersRequest;
  try {
    const params = new URLSearchParams();
    const search = $('userSearch')?.value.trim();
    const status = $('userStatusFilter')?.value;
    if (search) params.set('search', search);
    if (status) params.set('status', status);
    const data = await api(`/myai/apijson/manager/users${params.toString() ? `?${params}` : ''}`);
    if (requestId !== managerUsersRequest) return;
    const admin = !!managerCurrentUser?.is_admin;
    const canViewRoles=admin||managerCanAccessPermission?.('system:roles');
    if($('manageRoles'))$('manageRoles').hidden=false;
    if(canViewRoles){try{const roleData=await api('/myai/apijson/manager/roles/query',{method:'POST',body:'{}'});if(requestId!==managerUsersRequest)return;managerRoles=roleData?.roles||[];}catch(error){if(requestId!==managerUsersRequest)return;managerRoles=[];uiAlert('角色列表加载失败：'+error.message);}}
    else{if(typeof showManagerUsersTab==='function')showManagerUsersTab();managerRoles=[];if($('managerRoleForm'))$('managerRoleForm').hidden=true;}
    $('addUser').hidden=false;setManagerPermission($('addUser'),admin,'无权新增用户，仅管理员可操作');
    $('addUser').onclick = admin ? createManagerUser : null;
    managerUserRows = orderManagerUsers(data.users || []);
    managerUserPage = 1;
    renderManagerUsersPage();
  } catch (e) {
    if (requestId === managerUsersRequest) uiAlert(e.message);
  }
};
$('refreshUsers').onclick = loadUsers;
$('userSearch').oninput = () => loadUsers();
$('userStatusFilter').onchange = () => loadUsers();

function userStatusLabel(status){return ({approved:'在用',pending:'待审批',rejected:'已拒绝',disabled:'停用'}[status]||status);}
$('userRows').addEventListener('click',event=>{const button=event.target.closest('[data-edit-user-avatar],[data-edit-my-avatar]');if(button)Promise.resolve(window.editUserAvatar?.(button.dataset.editUserAvatar||undefined)).then(()=>loadUsers());});

$('userRows').addEventListener('click', event => {
  const button = event.target.closest('[data-user-activity]');
  if (button) openUserActivity(button.dataset.userActivity);
});
