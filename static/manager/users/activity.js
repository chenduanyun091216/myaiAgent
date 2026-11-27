let userActivityUsername = '';
let userActivityPage = 1;
let userActivityRequest = 0;
function openUserActivity(username) {
  userActivityUsername = username;
  userActivityPage = 1;
  $('userListContent').hidden = true;
  $('userActivityContent').hidden = false;
  $('userActivityTitle').textContent = '使用记录';
  $('userActivityStart').value = '';
  $('userActivityEnd').value = '';
  updateUserActivityRangeText();
  $('userActivityModule').value = '';
  $('userActivityFilterError').textContent = '';
  $('userActivityUser').innerHTML = (managerCurrentUser?.is_admin ? '<option value="">全部用户</option>' : '') + `<option value="${escapeHtml(username)}">${escapeHtml(username)}</option>`;
  $('userActivityUser').value = username;
  $('userActivityUser').disabled = !managerCurrentUser?.is_admin;
  loadUserActivity();
}
async function loadUserActivity() {
  const requestId = ++userActivityRequest;
  const startDate = $('userActivityStart').value, endDate = $('userActivityEnd').value;
  if (startDate && endDate && startDate > endDate) {
    $('userActivityFilterError').textContent = '开始日期不能晚于结束日期';
    $('userActivityRows').innerHTML = '<tr><td colspan="8" class="data-table-empty">请修正日期范围后查询</td></tr>';
    $('userActivityPrev').disabled = true;
    $('userActivityNext').disabled = true;
    $('userActivityPageInfo').textContent = '';
    return;
  }
  $('userActivityFilterError').textContent = '';
  $('userActivityRows').innerHTML = '<tr><td colspan="8" class="data-table-empty">正在加载…</td></tr>';
  $('userActivityPrev').disabled = true;
  $('userActivityNext').disabled = true;
  $('userActivityPageInfo').textContent = '';
  try {
    const data = await api('/myai/apijson/manager/user-activity/query', {method:'POST', body:JSON.stringify({username:userActivityUsername, page:userActivityPage, module:$('userActivityModule').value, start_date:startDate, end_date:endDate})});
    if (requestId !== userActivityRequest) return;
    $('userActivityUser').innerHTML = (managerCurrentUser?.is_admin ? '<option value="">全部用户</option>' : '') + data.users.map(user => `<option value="${escapeHtml(user.username)}">${escapeHtml(user.full_name ? `${user.username} · ${user.full_name}` : user.username)}</option>`).join('');
    $('userActivityUser').value = userActivityUsername;
    const module = $('userActivityModule').value;
    $('userActivityModule').innerHTML = '<option value="">全部模块</option>' + data.modules.map(item => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join('');
    $('userActivityModule').value = module;
    $('userActivityRows').innerHTML = data.records.map(row => `<tr><td>${escapeHtml(row.username)}</td><td>${escapeHtml(row.full_name || '—')}</td><td>${row.event_type === 'login' ? '登录系统' : '使用模块'}</td><td>${row.event_type === 'login' ? escapeHtml(row.client_ip || '—') : '—'}</td><td>${escapeHtml(row.module_name || '—')}</td><td>${escapeHtml(String(row.visit_count ?? 1))}</td><td>${escapeHtml(row.created_at)}</td><td>${escapeHtml(row.last_visited_at || row.created_at)}</td></tr>`).join('') || '<tr><td colspan="8" class="data-table-empty">暂无使用记录</td></tr>';
    userActivityPage = data.page;
    const pages = Math.max(1, Math.ceil(data.total / data.page_size));
    $('userActivityPageInfo').textContent = `第${data.page} / ${pages}页（共${data.total}条）`;
    $('userActivityPrev').disabled = data.page <= 1;
    $('userActivityNext').disabled = data.page >= pages;
  } catch (error) {
    if (requestId !== userActivityRequest) return;
    $('userActivityRows').innerHTML = `<tr><td colspan="8" class="data-table-empty">${escapeHtml(error.message)}</td></tr>`;
  }
}
window.resetManagerUserActivity = () => { ++userActivityRequest; userActivityUsername = ''; $('userActivityRows').innerHTML = ''; $('userActivityContent').hidden = true; $('userListContent').hidden = false; };
$('userActivityBack').onclick = window.resetManagerUserActivity;
$('userActivityRefresh').onclick = loadUserActivity;
$('userActivityPrev').onclick = () => { userActivityPage -= 1; loadUserActivity(); };
$('userActivityNext').onclick = () => { userActivityPage += 1; loadUserActivity(); };

$('userActivityFilters').onsubmit = event => { event.preventDefault(); userActivityUsername = $('userActivityUser').value; userActivityPage = 1; loadUserActivity(); };
for (const id of ['userActivityUser', 'userActivityModule', 'userActivityStart', 'userActivityEnd']) {
  $(id).onchange = () => { userActivityUsername = $('userActivityUser').value; userActivityPage = 1; loadUserActivity(); };
}
$('userActivityReset').onclick = () => {
  $('userActivityStart').value = '';
  $('userActivityEnd').value = '';
  updateUserActivityRangeText();
  $('userActivityModule').value = '';
  userActivityUsername = managerCurrentUser?.is_admin ? '' : managerCurrentUser.username;
  $('userActivityUser').value = userActivityUsername;
  userActivityPage = 1;
  loadUserActivity();
};
