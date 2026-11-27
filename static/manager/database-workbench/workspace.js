/* Serialize autosaves so an older request cannot replace a newer edit. */
window.DatabaseWorkbenchWorkspace = {
  create({post, snapshot, restore, lock, status}) {
    let owner = null;
    let ready = false;
    let loading = null;
    let idleTimer = null;
    let maxTimer = null;
    let retryTimer = null;
    let pending = Promise.resolve(true);
    let saved = '';
    function clearSaveTimers() {
      clearTimeout(idleTimer);
      clearTimeout(maxTimer);
      idleTimer = null;
      maxTimer = null;
    }
    function changed() {
      if (!ready) return;
      if (JSON.stringify(snapshot()) === saved) {
        clearSaveTimers();
        flush().then(success => {
          if (success && JSON.stringify(snapshot()) === saved) status('已保存到账号');
        });
        return;
      }
      status('尚未保存');
      clearTimeout(idleTimer);
      idleTimer = setTimeout(flush, 5000);
      if (maxTimer === null) maxTimer = setTimeout(flush, 60000);
    }
    function flush() {
      clearSaveTimers();
      clearTimeout(retryTimer);
      retryTimer = null;
      if (!ready) return pending;
      const user = owner;
      pending = pending.then(async () => {
        if (!ready || user !== owner) return false;
        const value = snapshot();
        const serialized = JSON.stringify(value);
        if (!value.database || serialized === saved) return true;
        status('保存中…');
        try {
          await post('/myai/apijson/manager/r/12', value, {keepalive: new TextEncoder().encode(serialized).length < 40000});
          if (user === owner) {
            saved = serialized;
            status(JSON.stringify(snapshot()) === saved ? '已保存到账号' : '尚未保存');
          }
          return true;
        } catch (error) {
          if (user === owner) {
            status('保存失败，将自动重试');
            retryTimer = setTimeout(flush, 3000);
          }
          return false;
        }
      });
      return pending;
    }
    async function init(username, database) {
      if (owner === username && (ready || loading)) return loading;
      clearSaveTimers();
      clearTimeout(retryTimer);
      retryTimer = null;
      owner = username;
      ready = false;
      saved = '';
      lock(true);
      restore(null);
      status('正在恢复查询…');
      const request = (async () => {
        try {
          const data = await post('/myai/apijson/manager/r/11', database ? {database} : {});
          if (owner !== username) return;
          restore(data.workspace || {database: data.database || '', queries: [{id: 1, name: '查询1', sql: ''}], activeId: 1});
          saved = JSON.stringify(snapshot());
          ready = true;
          lock(false);
          status(data.workspace ? '已恢复账号草稿' : '编辑后自动保存到账号');
        } catch (error) {
          if (owner === username) {
            status('恢复失败，将自动重试');
            retryTimer = setTimeout(() => init(username), 3000);
          }
        } finally {
          if (owner === username) loading = null;
        }
      })();
      loading = request;
      return request;
    }
    async function switchDatabase(database) {
      if (!ready || !owner || snapshot().database === database) return false;
      const user = owner;
      const current = snapshot();
      lock(true);
      try {
        const savedCurrent = await flush();
        if (owner !== user) return false;
        if (!savedCurrent) {
          restore(current);
          return false;
        }
        const data = await post('/myai/apijson/manager/r/11', {database});
        if (owner !== user) return false;
        restore(data.workspace || {database, queries: [{id: 1, name: '查询1', sql: ''}], activeId: 1});
        saved = JSON.stringify(snapshot());
        status(data.workspace ? '已恢复该数据库的账号草稿' : '该数据库暂无草稿，编辑后自动保存');
        return true;
      } catch (error) {
        if (owner === user) {
          restore(current);
          status('数据库草稿切换失败，已恢复原数据库');
        }
        return false;
      } finally {
        if (owner === user) lock(false);
      }
    }
    function reset() {
      clearSaveTimers();
      clearTimeout(retryTimer);
      retryTimer = null;
      owner = null;
      ready = false;
      loading = null;
      saved = '';
      lock(true);
      restore(null);
    }
    return {init, switchDatabase, changed, flush, reset};
  },
};
