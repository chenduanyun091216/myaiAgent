const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/manager/manager-core-base.js','utf8');
const usersMarkup=fs.readFileSync('templates/manager/users.html','utf8');
const enterpriseStyles=fs.readFileSync('static/manager/shared/manager-enterprise.css','utf8');
const listingSource=fs.readFileSync('static/manager/users/listing.js','utf8');
const actionsSource=fs.readFileSync('static/manager/users/actions.js','utf8');
const start=source.indexOf('let managerDisplayUsers=');
const end=source.indexOf('\nlet managerAuthExpired',start);
const context={window:{},managerCurrentUser:{username:'me',full_name:'本人'}};
vm.createContext(context);
vm.runInContext(source.slice(start,end)+"managerDisplayUsers=[{username:'qsz',full_name:'丘石珍'}];",context);
assert.equal(context.managerUserDisplayName('qsz'),'qsz-丘石珍');
assert.equal(context.managerUserDisplayName('deleted'),'deleted');
assert.equal(context.managerUserDisplayName('me'),'me-本人');
assert.equal(context.managerUserDisplayName({username:'qsz',full_name:'丘石珍'}),'qsz-丘石珍');
assert.equal(context.managerUserDisplayName({sender:'qsz',full_name:'丘石珍'}),'qsz-丘石珍');
assert.equal(context.managerUserDisplayName('blank',' '),'blank');
assert.equal(context.managerUserDisplayName('qsz',''),'qsz-丘石珍');
assert.equal(context.managerUserDisplayName('same','same'),'same');
assert.equal(context.managerUserDisplayName('qsz','新姓名'),'qsz-新姓名');
const userOrderSource=listingSource.slice(listingSource.indexOf('function orderManagerUsers('),listingSource.indexOf('\n',listingSource.indexOf('function orderManagerUsers(')));
vm.runInContext(userOrderSource,context);
assert.deepEqual(Array.from(context.orderManagerUsers([{username:'alice'},{username:'bdaadm'},{username:'bob'}]),user=>user.username),['bdaadm','alice','bob']);
const permissionStart=source.indexOf('function managerCanManageResource(');
const permissionEnd=source.indexOf('\nlet managerAuthExpired',permissionStart);
assert.ok(permissionStart>=0&&permissionEnd>permissionStart);
vm.runInContext(source.slice(permissionStart,permissionEnd),context);
assert.equal(context.managerCanManageResource({created_by:'me'}),true);
assert.equal(context.managerCanManageResource({created_by:'other'}),false);
context.managerCurrentUser.is_admin=true;
assert.equal(context.managerCanManageResource({created_by:'other'}),true);
context.managerCurrentUser=null;
assert.equal(context.managerCanManageResource({created_by:'me'}),false);
assert.doesNotMatch(source,/onclick="[^"]*managerUserDisplayName/);
assert.match(listingSource,/userAction\('\$\{escapeHtml\(u\.username\)\}','demote-admin'\).*?取消管理员/);
assert.match(listingSource,/u\.username === 'bdaadm' \? '' :/);
assert.match(listingSource,/class="scheduler-mini-btn user-management-action is-danger"/);
assert.match(fs.readFileSync('static/manager/shared/manager-enterprise.css','utf8'),/#view-users table td:last-child \.scheduler-mini-btn \{[^}]*padding: 4px 8px;/);
assert.match(actionsSource,/action==='promote-admin'&&!await uiConfirm/);
assert.match(actionsSource,/action==='demote-admin'&&!await uiConfirm/);
assert.doesNotMatch(actionsSource,/\bconfirm\(/);
assert.match(usersMarkup,/<th>用户名<\/th>\s*<th>角色<\/th>\s*<th>姓名<\/th>\s*<th>单位<\/th>/);
assert.match(usersMarkup,/class="data-management-tabs manager-user-tabs"/);
assert.match(usersMarkup,/id="managerUsersTab" class="data-management-tab is-active"/);
assert.match(usersMarkup,/id="managerUsersTab"[^>]*>\s*<span class="data-management-tab-icon" aria-hidden="true"><svg viewBox="0 0 24 24">[\s\S]*?<\/svg><\/span><span>用户列表<\/span>/);
assert.match(usersMarkup,/id="manageRoles"[^>]*>\s*<span class="data-management-tab-icon" aria-hidden="true"><svg viewBox="0 0 24 24">[\s\S]*?<\/svg><\/span><span>角色列表<\/span>/);
assert.match(enterpriseStyles,/\.data-management-tab\.is-active \{\s*color: #e1251b;/);
const tableStart=listingSource.indexOf('function renderManagerUsersPage()');
const tableEnd=listingSource.indexOf('\n}',tableStart)+2;
assert.ok(tableStart>=0&&tableEnd>tableStart);
const userTableRenderer=listingSource.slice(tableStart,tableEnd);
const roleBadgeStart=listingSource.indexOf('function userRoleBadge(');
const roleBadgeEnd=listingSource.indexOf('\n',roleBadgeStart);
const userRoleBadgeSource=listingSource.slice(roleBadgeStart,roleBadgeEnd);
assert.match(userTableRenderer,/\$\{escapeHtml\(u\.username\)\}<\/td><td>\$\{userRoleBadge\(u\)\}<\/td><td>\$\{escapeHtml\(u\.full_name \|\| '-'\)\}<\/td><td>/);
const scriptsTemplate=fs.readFileSync('templates/manager/scripts.html','utf8');
assert.ok(scriptsTemplate.indexOf('account-avatar.js')<scriptsTemplate.indexOf('users/listing.js'));
assert.ok(scriptsTemplate.indexOf('manager-core.js')<scriptsTemplate.indexOf('users/listing.js'));
assert.ok(scriptsTemplate.indexOf('manager-core-base.js')<scriptsTemplate.indexOf('account-avatar.js'));
assert.ok(scriptsTemplate.indexOf('users/listing.js')<scriptsTemplate.indexOf('users/actions.js'));
assert.doesNotMatch(enterpriseStyles,/#view-users table \{ border-spacing:/);
assert.match(enterpriseStyles,/#view-users table th, #view-users table td \{ padding: 9px 14px; \}/);

const escapeHtml=value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const elements={userRows:{innerHTML:''},userPageInfo:{textContent:''},userPrevPage:{disabled:false},userNextPage:{disabled:false}};
const pagination={hidden:true};
const rows=Array.from({length:21},(_,index)=>({username:`user-${index}`,full_name:`User ${index}`,organization:'Unit',application_reason:'Reason',status:index===20?'pending':'approved',is_admin:false}));
rows[20].username="user-20<'script'>";
rows[20].organization='<img src=x onerror=alert(1)>';
const renderContext={
  managerUserRows:rows,
  managerUserPage:2,
  managerUsersPageSize:20,
  managerCurrentUser:{is_admin:false},
  escapeHtml,
  userAvatarMarkup:()=>'<span class="avatar"></span>',
  userStatusLabel:status=>({pending:'待审批',approved:'在用'}[status]||status),
  $:id=>elements[id],
  document:{querySelector:selector=>{assert.equal(selector,'#view-users .user-list-pagination');return pagination;}}
};
vm.createContext(renderContext);
vm.runInContext(userRoleBadgeSource,renderContext);
vm.runInContext(userTableRenderer,renderContext);
vm.runInContext('renderManagerUsersPage();',renderContext);
assert.match(elements.userRows.innerHTML,/user-20&lt;&#39;script&#39;&gt;/);
assert.match(elements.userRows.innerHTML,/&lt;img src=x onerror=alert\(1\)&gt;/);
assert.match(elements.userRows.innerHTML,/待审批/);
assert.match(elements.userRows.innerHTML,/user-role-regular/);
assert.match(elements.userRows.innerHTML,/onclick="editUser\(/);
assert.doesNotMatch(elements.userRows.innerHTML,/deleteManagerUser|onclick="userAction\([^\"]+,'approve'/);
assert.equal(elements.userPageInfo.textContent,'第2 / 2页（共21人）');
assert.equal(elements.userPrevPage.disabled,false);
assert.equal(elements.userNextPage.disabled,true);
assert.equal(pagination.hidden,false);
renderContext.managerUserPage=99;
vm.runInContext('renderManagerUsersPage();',renderContext);
assert.equal(renderContext.managerUserPage,2);
renderContext.managerCurrentUser.is_admin=true;
vm.runInContext('renderManagerUsersPage();',renderContext);
assert.match(elements.userRows.innerHTML,/deleteManagerUser\(/);
renderContext.managerUserRows=[{username:'admin-user',is_admin:true,status:'disabled'},{username:'bdaadm',is_admin:true,status:'disabled'}];
vm.runInContext('renderManagerUsersPage();',renderContext);
assert.match(elements.userRows.innerHTML,/user-role-admin">管理员/);
assert.match(elements.userRows.innerHTML,/user-role-system">系统管理员/);
assert.match(elements.userRows.innerHTML,/userAction\('admin-user','restore'\)/);
assert.doesNotMatch(elements.userRows.innerHTML,/userAction\('bdaadm','restore'\)/);
assert.match(listingSource,/data-edit-my-avatar/);
assert.match(listingSource,/button\.dataset\.editUserAvatar\|\|undefined/);
const avatarMarkupSource=listingSource.split(/\r?\n/).find(line=>line.startsWith('function userAvatarMarkup('));
const avatarContext={managerCurrentUser:{username:'me',is_admin:false},managerUserAvatarInitial:()=> 'M',managerUserAvatarSource:()=>'',managerAvatarImageMarkup:()=>'',escapeHtml:String};
vm.createContext(avatarContext);
vm.runInContext(avatarMarkupSource,avatarContext);
assert.match(avatarContext.userAvatarMarkup({username:'me'}),/data-edit-my-avatar/);
assert.doesNotMatch(avatarContext.userAvatarMarkup({username:'other'}),/data-edit-my-avatar|data-edit-user-avatar/);
renderContext.managerUserRows=[];
renderContext.managerUserPage=1;
vm.runInContext('renderManagerUsersPage();',renderContext);
assert.match(elements.userRows.innerHTML,/<td colspan="9" class="data-table-empty">没有符合条件的用户<\/td>/);
assert.equal(elements.userPageInfo.textContent,'第1 / 1页（共0人）');
assert.equal(elements.userPrevPage.disabled,true);
assert.equal(elements.userNextPage.disabled,true);
assert.equal(pagination.hidden,true);
console.log('PASS shared user display formatting and raw usernames in actions');

async function verifyUserListLoading() {
  const loadStart = listingSource.indexOf('let managerUserRows = [];');
  assert.ok(loadStart >= 0, 'user-list state and loader remain a page responsibility');
  const elements = {
    userRows: { innerHTML: '', addEventListener() {} },
    userPageInfo: { textContent: '' },
    userPrevPage: { disabled: false },
    userNextPage: { disabled: false },
    addUser: { hidden: true, onclick: null },
    refreshUsers: { onclick: null },
    userSearch: { value: '  Alice  ', oninput: null },
    userStatusFilter: { value: 'pending', onchange: null },
  };
  const pagination = { hidden: true };
  const requests = [];
  const permissions = [];
  const alerts = [];
  const runtime = {
    window: {},
    URLSearchParams,
    document: { querySelector: selector => {
      assert.equal(selector, '#view-users .user-list-pagination');
      return pagination;
    } },
    managerCurrentUser: { is_admin: true },
    managerUserAvatarInitial: () => 'A',
    managerUserAvatarSource: () => '',
    managerAvatarImageMarkup: () => '',
    escapeHtml,
    userAvatarMarkup: () => '<span class="avatar"></span>',
    userStatusLabel: status => status,
    renderManagerUsersPage: undefined,
    $: id => elements[id],
    setManagerPermission: (...args) => permissions.push(args),
    createManagerUser: () => {},
    uiAlert: message => alerts.push(message),
    api: async path => {
      requests.push(path);
      return { users: Array.from({length: 21}, (_, index) => ({
        username: index ? `user-${index}` : 'alice',
        status: index ? 'approved' : 'pending',
        full_name: 'Alice',
        organization: 'Ops',
      })) };
    },
  };
  vm.createContext(runtime);
  vm.runInContext(listingSource, runtime);
  await runtime.loadUsers();
  assert.equal(requests[0], '/jxai/apijson/manager/users?search=Alice&status=pending');
  assert.equal(vm.runInContext('managerUserRows[0].username', runtime), 'alice');
  assert.equal(vm.runInContext('managerUserPage', runtime), 1);
  assert.match(elements.userRows.innerHTML, /alice/);
  assert.equal(elements.userPageInfo.textContent, '第1 / 2页（共21人）');
  assert.equal(pagination.hidden, false);
  assert.equal(elements.addUser.hidden, false);
  assert.equal(elements.addUser.onclick, runtime.createManagerUser);
  assert.equal(permissions.length, 1);
  assert.equal(elements.refreshUsers.onclick, runtime.loadUsers);
  assert.equal(typeof elements.userSearch.oninput, 'function');
  assert.equal(typeof elements.userStatusFilter.onchange, 'function');
  assert.equal(typeof elements.userPrevPage.onclick, 'function');
  assert.equal(typeof elements.userNextPage.onclick, 'function');
  elements.userNextPage.onclick();
  assert.equal(vm.runInContext('managerUserPage', runtime), 2);
  assert.equal(elements.userNextPage.disabled, true);
  elements.userPrevPage.onclick();
  assert.equal(vm.runInContext('managerUserPage', runtime), 1);

  let resolveFirst;
  let resolveSecond;
  runtime.api = path => new Promise(resolve => {
    if (path.endsWith('/roles/query')) { resolve({roles: []}); return; }
    if (path.includes('first')) resolveFirst = resolve;
    else resolveSecond = resolve;
  });
  elements.userSearch.value = 'first';
  const first = runtime.loadUsers();
  elements.userSearch.value = 'second';
  const second = runtime.loadUsers();
  resolveSecond({ users: [{ username: 'second', status: 'approved' }] });
  await second;
  resolveFirst({ users: [{ username: 'first', status: 'approved' }] });
  await first;
  assert.equal(vm.runInContext('managerUserRows[0].username', runtime), 'second');

  runtime.api = async () => { throw new Error('list failed'); };
  await runtime.loadUsers();
  assert.deepEqual(alerts, ['list failed']);

  runtime.api = async path => {
    if(path.endsWith('/roles/query'))throw new Error('roles unavailable');
    return {users:[{username:'still-visible',status:'approved'}]};
  };
  await runtime.loadUsers();
  assert.match(elements.userRows.innerHTML,/still-visible/);
  assert.equal(alerts.at(-1),'角色列表加载失败：roles unavailable');
}

verifyUserListLoading().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
