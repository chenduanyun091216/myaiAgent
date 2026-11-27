(() => {
  const entries = new Map();
  let generation = 0, identity = '';
  function scope() {
    const user = typeof managerCurrentUser === 'undefined' ? null : managerCurrentUser;
    return JSON.stringify(user && [user.username, user.is_admin, user.role_id, user.allowed_menus]);
  }
  function reset(clearViews = false) {
    generation++; entries.clear(); identity = scope();
    if (clearViews) window.dispatchEvent?.(new CustomEvent('manager-cache-reset'));
  }
  function load(key, ttl, loader, render, force = false) {
    if (identity !== scope()) reset(true);
    const current = generation;
    let entry = entries.get(key);
    if (entry?.pending) return entry.pending;
    if (!force && entry && Date.now() - entry.at < ttl) return Promise.resolve(entry.value);
    entry = entry || {at: 0};
    entries.set(key, entry);
    const valid = () => current === generation && identity === scope();
    entry.pending = Promise.resolve().then(loader).then(value => {
      if (valid()) {
        if (value == null || value.success === false) throw new Error(value?.error || '读取数据失败');
        render(value);
        entry.value = value;
        entry.at = Date.now();
      }
      return value;
    }).catch(error => { if (valid()) throw error; }).finally(() => { entry.pending = null; });
    return entry.pending;
  }
  function invalidateForRequest(url, options = {}) {
    const path = new URL(url, location.href).pathname;
    const method = String(options.method || 'GET').toUpperCase();
    if (method === 'GET' || method === 'HEAD') return;
    if (!/^\/myai\/apijson\/(?:chromadb(?:\/|$)|manager\/(?:knowledge|files|templates|users|roles|scheduler|data-integration|data-import|workflows)(?:\/|$))/.test(path)) return;
    if (method === 'POST' && /\/(?:query|list|get|count|collections|home|stats|options|tables|connection|tb-names|preview|node-types|published|runs)$/.test(path)) return;
    if (method === 'POST' && /^\/myai\/apijson\/(?:chromadb\/(?:check|import\/status)|manager\/(?:files\/[a-fA-F0-9]{32}\/text|workflows\/[0-9]+(?:\/runs\/[0-9]+)?|scheduler\/(?:tasks|runs)\/[0-9]+))$/.test(path)) return;
    reset();
  }
  function clearError(viewId) { document.getElementById(viewId)?.querySelector('.manager-cache-notice')?.remove(); }
  function showError(viewId) {
    const view = document.getElementById(viewId);
    if (!view) return;
    clearError(viewId);
    const notice = document.createElement('p');
    notice.className = 'manager-cache-notice';
    notice.setAttribute('role', 'status');
    const prefix = viewId === 'view-dashboard-v2' ? 'dashboard-' : 'knowledge-home';
    const updated = Math.max(0, ...[...entries].filter(([key]) => key.startsWith(prefix)).map(([, entry]) => entry.at));
    notice.textContent = updated ? `数据刷新失败，已保留上次显示的数据（更新于 ${new Date(updated).toLocaleTimeString()}），请稍后重试。` : '数据暂不可用，请稍后切换页面重试。';
    view.prepend(notice);
  }
  window.ManagerReadCache = {load, reset, invalidate: reset, invalidateForRequest, showError, clearError};
})();
