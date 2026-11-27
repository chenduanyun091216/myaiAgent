(() => {
  const pending = new Set();
  const entering = new Map();
  function report(module) {
    const owner = managerCurrentUser;
    if (!owner) return;
    if (pending.size >= 100) { console.warn('使用记录待上报数量已达上限'); return; }
    const item = {module, owner, attempts: 0};
    pending.add(item);
    async function send() {
      if (managerCurrentUser !== owner) { pending.delete(item); return; }
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 10000);
      let retry = true;
      try {
        const response = await fetch('/myai/apijson/manager/user-activity/record', {
          method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({module}), signal: controller.signal,
        });
        retry = response.status === 408 || response.status === 429 || response.status >= 500;
        if (response.ok) retry = (await response.json()).success !== true;
        if (!retry && !response.ok) console.warn('使用记录上报被拒绝', response.status);
      } catch (_) { retry = true; }
      finally { clearTimeout(timeout); }
      item.attempts += 1;
      if (retry && item.attempts < 4 && managerCurrentUser === owner) {
        setTimeout(send, 1000 * 2 ** (item.attempts - 1));
      } else {
        pending.delete(item);
        if (retry) console.warn('使用记录后台重试未成功');
      }
    }
    setTimeout(send, 0);
  }
  window.recordManagerActivity = report;
  // Navigation and its default-tab initialization describe one entry, not two visits.
  window.recordManagerActivityView = function(name) {
    if (name !== 'data-distribution' && name !== 'common-tools') { report(name); return; }
    if (entering.has(name)) return;
    const owner = managerCurrentUser;
    entering.set(name, true);
    setTimeout(() => {
      entering.delete(name);
      if (managerCurrentUser !== owner) return;
      const data = name === 'data-distribution';
      const tab = document.querySelector(data ? '[data-data-management-tab].is-active' : '[data-common-tool-tab].is-active');
      const value = data ? tab?.dataset.dataManagementTab : tab?.dataset.commonToolTab;
      if (value) report(`${name}:${value}`);
    }, 0);
  };
})();
