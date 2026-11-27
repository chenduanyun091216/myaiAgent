let managerAuthFormSwitching = false;
async function transitionManagerAuthForm(register) {
  if (managerAuthFormSwitching) return;
  managerAuthFormSwitching = true;
  const animations = [];
  let card, overflow;
  try {
    const from = $(register ? 'loginView' : 'registerView');
    const to = $(register ? 'registerView' : 'loginView');
    const before = from.querySelector('.auth-card').getBoundingClientRect();
    const introBefore = from.querySelector('.login-intro').getBoundingClientRect();
    if (register) showRegister();
    else { $('loginView').style.display = 'grid'; $('registerView').classList.add('hidden'); }
    card = to.querySelector('.auth-card');
    if (!card.animate || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const after = card.getBoundingClientRect();
    const intro = to.querySelector('.login-intro');
    const introAfter = intro.getBoundingClientRect();
    overflow = card.style.overflow;
    card.style.overflow = 'hidden';
    const options = {duration: 500, easing: 'cubic-bezier(.4, 0, .2, 1)'};
    animations.push(card.animate([
      {height: `${before.height}px`, translate: `${before.left - after.left}px ${before.top - after.top}px`},
      {height: `${after.height}px`, translate: '0px 0px'},
    ], options));
    animations.push(intro.animate([
      {translate: `${introBefore.left - introAfter.left}px ${introBefore.top - introAfter.top}px`},
      {translate: '0px 0px'},
    ], options));
    await Promise.allSettled(animations.map(animation => animation.finished));
  } catch (_) {
    // Keep both forms accessible if the browser cannot animate the resize.
  } finally {
    animations.forEach(animation => animation.cancel());
    if (overflow !== undefined) card.style.overflow = overflow;
    managerAuthFormSwitching = false;
  }
}

window.animateManagerAuthTransition = async (surface, entering) => {
  if (!surface?.animate || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
  const login = surface.id === 'loginView';
  const targets = login ? [...surface.querySelectorAll('.login-intro, .auth-card')] : [surface];
  const animations = [];
  try {
    if (!login && entering) {
      const desktopRail = surface.dataset?.layout === 'rail' && window.innerWidth > 760;
      const sidebar = desktopRail ? surface.querySelector(':scope > .sidebar') : null;
      const content = sidebar?.animate ? surface.querySelector(':scope > .content') : null;
      window.fadeManagerView?.(content || surface);
      if (content) {
        const distance = Math.ceil(sidebar.getBoundingClientRect().right);
        const slide = sidebar.animate([
          {translate: `-${distance}px 0px`, easing: 'cubic-bezier(.18, .86, .3, 1)'},
          {translate: '10px 0px', offset: .72, easing: 'ease-in-out'},
          {translate: '0px 0px'},
        ], {duration: 560});
        animations.push(slide);
        await slide.finished;
      }
      return;
    }
    for (const target of targets) {
      const direction = target.classList.contains('login-intro') ? -1 : 1;
      const distance = login ? Math.min(window.innerWidth * .32, 360) * direction : 0;
      const frames = entering
        ? [{opacity: 0, translate: `${direction * 28}px 0px`}, {opacity: 1, translate: '0px 0px'}]
        : login
          ? [{opacity: 1, translate: '0px 0px'}, {opacity: 0, translate: `${distance}px 0px`}]
          : [{opacity: 1, transform: 'scale(1)'}, {opacity: 0, transform: 'scale(.99)'}];
      animations.push(target.animate(frames, {duration: login ? 600 : 250, easing: 'cubic-bezier(.4, 0, .2, 1)'}));
    }
    await Promise.allSettled(animations.map(animation => animation.finished));
  } catch (_) {
    // Animation failures must not interrupt authentication or logout cleanup.
  } finally {
    animations.forEach(animation => animation.cancel());
  }
};
async function showShell(user) { managerDisplayUsers=[user];api('/myai/apijson/manager/user-display-names').then(data=>{if(managerCurrentUser?.username===user.username)managerDisplayUsers=data.users||[user];}).catch(()=>{}); window.resetPersonalFavorites?.(); managerVisitedViews.clear(); managerDatabaseWorkbenchOpen=false; managerDatabaseWorkbenchReturnView='data-distribution'; window.clearDataQueryEntry?.(); managerCurrentUser=user; window.ManagerReadCache?.reset(true); applyManagerRoleMenus(); window.initQuickAccess?.(user); window.initDatabaseWorkbenchWorkspace?.(user); window.initSql2ApiWorkspace?.(user); resetManagerNavGroupState(); $('loginBgSwitcher').classList.add('hidden'); $('loginView').style.display='none'; $('registerView').classList.add('hidden'); $('shell').style.display='grid'; applyManagerTheme(localStorage.getItem(managerThemeStorage)||'ocean'); applyManagerLayout(localStorage.getItem(managerLayoutStorage)||'rail'); $('compactToggle').checked=localStorage.getItem(managerCompactStorage)!=='0'; $('shell').classList.toggle('compact',$('compactToggle').checked); renderManagerAccount(user); const displayName=String(user.full_name||'').trim()||user.username; $('dashboardV2WelcomeName').textContent=displayName;  stopRuntimeLogsAutoRefresh(); $('runtimeLogsContent').textContent=''; const initialView=managerInitialRoleView(managerViewFromUrl(),user);if(initialView)switchView(initialView,false);else{document.querySelectorAll('.view').forEach(view=>view.classList.remove('active'));uiAlert('当前角色未配置可访问页面，请联系管理员');} applyManagerNavCollapsed(localStorage.getItem(managerNavCollapsedStorage)==='1'); void window.animateManagerAuthTransition?.($('shell'),true); window.initWiChat?.(user); await window.maybeWarnPasswordExpiry?.(user); }
async function checkLogin() {
  const root = document.documentElement;
  const animate = !root.dataset.runtimeLogsPending;
  const form = $('loginForm');
  const username = $('loginUsername');
  const password = $('loginPassword');
  const status = $('loginSessionStatus');
  let previousUsername;
  if (animate) {
    form.inert = true;
    username.placeholder = '正在检查登录状态…';
    password.placeholder = '••••••••';
    status.textContent = username.placeholder;
  }
  delete root.dataset.managerBooting;
  try {
    const restored = await enterManagerSession(async () => {
      if (!await window.JxaiResponseCrypto.loadSessionKey()) return null;
      const data = await api('/myai/apijson/manager/me');
      if (animate && data.user?.username) {
        previousUsername = username.value;
        username.value = data.user.username;
        status.textContent = `当前登录用户：${data.user.username}`;
      }
      return data.user;
    }, animate);
    if (!restored) showLogin();
  } catch (_) {
    window.JxaiResponseCrypto.clearKey();
    showLogin();
  } finally {
    if (animate) {
      if (previousUsername !== undefined) username.value = previousUsername;
      username.placeholder = '';
      password.placeholder = '';
      status.textContent = '';
      form.inert = false;
    }
    delete root.dataset.runtimeLogsPending;
  }
}

async function enterManagerSession(loadUser, animate = true) {
  const button = animate ? $('loginSubmit') : null;
  const registerButton = animate ? $('showRegister') : null;
  const status = animate ? $('loginSubmitStatus') : null;
  const startedAt = animate ? performance.now() : 0;
  if (button) {
    // Establish the full-width button style before starting the transition on a fresh page.
    button.getBoundingClientRect();
    button.dataset.state = 'loading';
    button.setAttribute('aria-disabled', 'true');
    registerButton.disabled = true;
    status.textContent = '正在登录';
  }
  try {
    const user = await loadUser();
    if (!user) return false;
    managerAuthExpired = false;
    if (button) {
      const remaining = 1000 - (performance.now() - startedAt);
      if (remaining > 0) await new Promise(resolve => setTimeout(resolve, remaining));
      button.dataset.state = 'success';
      status.textContent = '登录成功';
      await new Promise(resolve => setTimeout(resolve, 300));
    }
    if (user.password_expired) showRequiredPasswordChange(user);
    else {
      if (button) await window.animateManagerAuthTransition?.($('loginView'), false);
      await showShell(user);
    }
    return true;
  } finally {
    if (button) {
      delete button.dataset.state;
      button.removeAttribute('aria-disabled');
      registerButton.disabled = false;
      status.textContent = '';
    }
  }
}

$('loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  if ($('loginSubmit').dataset.state || managerAuthFormSwitching) return;
  try {
    await enterManagerSession(async () => {
      const credentials = await encryptManagerCredentials($('loginUsername').value, $('loginPassword').value);
      const data = await api('/myai/apijson/manager/login', {method: 'POST', body: JSON.stringify({credentials})});
      if (!await window.JxaiResponseCrypto.loadSessionKey(undefined, true)) {
        throw new Error('登录成功，但会话加密初始化失败，请重新登录');
      }
      return data.user;
    });
  } catch (err) {
    $('loginMessage').textContent = '';
    await modal('登录失败', err.message);
  }
});
$('toggleLoginPassword').onclick=()=>{const input=$('loginPassword'),visible=input.type==='text';input.type=visible?'password':'text';$('toggleLoginPassword').setAttribute('aria-label',visible?'显示密码':'隐藏密码');$('toggleLoginPassword').setAttribute('aria-pressed',String(!visible));}; $('showRegister').onclick=()=>transitionManagerAuthForm(true); $('backLogin').onclick=()=>transitionManagerAuthForm(false);
$('registerForm').addEventListener('submit',async(e)=>{e.preventDefault();try{const {username,password,...profile}=Object.fromEntries(new FormData(e.target));await api('/myai/apijson/manager/register',{method:'POST',body:JSON.stringify({credentials:await encryptManagerCredentials(username,password),...profile})});e.target.reset();await transitionManagerAuthForm(false);$('loginMessage').textContent='注册成功，请等待管理员审批';}catch(err){$('registerMessage').textContent=err.message;if(/用户名已存在/.test(err.message))await showDuplicateUsernameAlert();}}); $('logoutBtn').onclick=async()=>{if(!await modal('请确认','确定退出登录吗？',{confirm:true,danger:true,okLabel:'确认退出'}))return;if(await window.confirmSql2ApiLogout?.()===false)return;if(await window.flushDatabaseWorkbenchWorkspace?.()===false){await modal('查询草稿未保存','自动保存失败，请等待网络恢复后再退出登录。');return;}managerAuthExpired=true;stopRuntimeLogsAutoRefresh();window.pauseWiChatPolling?.();try{await api('/myai/apijson/manager/logout',{method:'POST'});}finally{window.resetDatabaseWorkbenchWorkspace?.();window.JxaiResponseCrypto.clearKey();managerChat.activeRuns.forEach(run=>run.controller.abort());managerChat.activeRuns.clear();managerChat.userCode='';managerChat.sessions=[];managerChat.currentId='';window.WiChatAuthExpired?.();managerCurrentUser=null;await window.animateManagerAuthTransition?.($('shell'),false);showLogin();void window.animateManagerAuthTransition?.($('loginView'),true);}};
checkLogin();
