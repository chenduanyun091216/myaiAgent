(() => {
  function create({root, state, openObject, postApi, dialog, confirmAction, setStatus, loadObjects, clearObject, canExport}) {
    const menu = root.querySelector('#dbwTableMenu');
    const menuButtons = [...menu.querySelectorAll('[data-table-action]')];
    const exportButtons = [...root.querySelectorAll('[data-dbw-export]')];
    let target = null;
    let exporting = false;
    let changing = false;
    const exportPermissionMessage = '无权导出数据，仅管理员可操作';
    function exportDenied(event) {
      if (!canExport || canExport()) return false;
      window.showManagerPermissionToast?.(exportPermissionMessage, event);
      return true;
    }
    function hideMenu() { menu.hidden = true; }
    function busy() { return state.running || state.objectBusy || state.loadingObjects || changing; }
    function showMenu(event, item, group, keyboard = false) {
      event.preventDefault();
      if (busy()) return;
      target = {item: {...item}, database: state.database, group};
      const objectType = String(item.type || '').toUpperCase();
      const actions = {
        tables: ['properties', 'rename', 'import', 'export', 'drop'],
        views: ['properties', 'export', 'drop'],
        routines: ['properties', ...(['PROCEDURE', 'FUNCTION'].includes(objectType) ? ['drop'] : [])],
      }[group] || [];
      const typeLabels = {PROCEDURE: '存储过程', FUNCTION: '函数'};
      menuButtons.forEach(button => {
        const action = button.dataset.tableAction;
        button.hidden = !actions.includes(action);
        if (action === 'export') button.textContent = group === 'views' ? '导出视图数据' : '导出数据';
        if (action === 'drop') {
          const label = group === 'tables' ? '表' : group === 'views' ? '视图' : typeLabels[objectType] || '存储过程';
          button.textContent = `删除${label}`;
        }
      });
      menu.setAttribute('aria-label', group === 'tables' ? '表操作' : group === 'views' ? '视图操作' : '过程操作');
      menu.hidden = false;
      const anchor = event.currentTarget.getBoundingClientRect();
      const x = keyboard ? anchor.left : event.clientX;
      const y = keyboard ? anchor.bottom : event.clientY;
      menu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - menu.offsetWidth - 8))}px`;
      menu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - menu.offsetHeight - 8))}px`;
      const exportButton = menuButtons.find(button => button.dataset.tableAction === 'export');
      window.setManagerPermission?.(exportButton, !canExport || canExport(), exportPermissionMessage);
      exportButton.disabled = exporting;
      menuButtons.find(button => !button.hidden)?.focus();
    }
    function bindObject(button, item, group) {
      button.addEventListener('contextmenu', event => showMenu(event, item, group));
      button.addEventListener('keydown', event => {
        if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) showMenu(event, item, group, true);
      });
    }
    function bindTable(button, item) { bindObject(button, item, 'tables'); }
    async function exportCsv(payload, filename) {
      if (exportDenied()) return;
      if (exporting) return;
      exporting = true;
      exportButtons.forEach(button => { button.disabled = true; });
      root.querySelector('#dbwExportStatus').textContent = `正在导出${payload.database.toUpperCase()} · ${filename}.csv…`;
      try {
        const requestExport = async confirmed => {
          const response = await fetch('/myai/apijson/manager/r/08', {
            method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({...payload, data_source_id: state.dataSource, confirm_large_export: confirmed}),
          });
          if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(`${error.error || error.message || '导出失败'}\nPOST /myai/apijson/manager/r/08\nHTTP ${response.status}`);
          }
          return response;
        };
        let response = await requestExport(false);
        if (response.headers.get('content-type')?.includes('application/json')) {
          const check = await response.json();
          if (!check.requires_confirmation) throw new Error(check.error || check.message || '导出检查失败');
          const confirmed = await confirmAction('当前导出数据多于2万行，请合理使用过滤条件。本次导出仅导出前面2万行记录，是否继续？');
          if (!confirmed) {
            root.querySelector('#dbwExportStatus').textContent = '已取消导出';
            return;
          }
          response = await requestExport(true);
        }
        if (!response.headers.get('content-type')?.includes('text/csv')) throw new Error('导出响应格式无效，未收到CSV文件');
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename.replace(/[\\/:*?"<>|\x00-\x1f]/g, '_') + '.csv';
        document.body.append(link);
        try { link.click(); } finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
        const rows = response.headers.get('X-Export-Rows') || '全部';
        root.querySelector('#dbwExportStatus').textContent = response.headers.get('X-Export-Truncated') === 'true'
          ? `结果超过2万行，仅导出前2万行 · ${payload.database.toUpperCase()} · ${filename}.csv`
          : `已导出${payload.database.toUpperCase()} · ${filename}.csv · ${rows}行`;
      } catch (error) {
        root.querySelector('#dbwExportStatus').textContent = '导出失败';
        await setStatus(`导出CSV失败：${error.message}`, true);
      } finally {
        exporting = false;
        syncExportButtons();
      }
    }
    function syncExportButtons() {
      const result = state.queries.find(query => query.id === state.activeId)?.result;
      const allowed = !canExport || canExport();
      exportButtons.forEach(button => window.setManagerPermission?.(button, allowed, exportPermissionMessage));
      root.querySelector('#dbwExportResult').disabled = exporting || state.running || !result?.columns?.length;
      root.querySelector('#dbwExportTableData').disabled = exporting || state.object?.detail.object_type !== 'TABLE';
    }
    async function exportResult(event) {
      if (exportDenied(event)) return;
      const result = state.queries.find(query => query.id === state.activeId)?.result;
      if (!result?.columns?.length || state.running) return;
      if (Object.keys(result.pendingChanges || {}).length && !await confirmAction('导出会重新执行原查询，未保存的单元格修改不包含在文件中，确认继续？')) return;
      await exportCsv({database: result.database, sql: result.sql}, 'query-result');
    }
    async function objectAction(action, item, database, group, event) {
      if (busy() || database !== state.database) return;
      if (action === 'properties') { await openObject(item); return; }
      if (action === 'export') {
        if (exportDenied(event)) return;
        await exportCsv(group === 'views' ? {database, view: item.name} : {database, table: item.name}, item.name);
        return;
      }
      if (action === 'import') {
        if (group !== 'tables') return;
        if (document.getElementById('dataImportProgress').getAttribute('aria-busy') === 'true' || document.getElementById('previewDataImport').disabled) {
          await setStatus('数据导入正在读取或写入，请等待当前操作完成后再切换目标表', true);
          return;
        }
        if ((document.getElementById('dataImportFile').files.length || document.getElementById('dataImportTargetTable').value) && !await confirmAction('跳转将清空当前数据导入表单并设置新的目标表，确认继续？')) return;
        switchView('data-distribution', true, event);
        switchDataManagementTab('import');
        resetDataImportForm();
        document.getElementById('dataImportDbSwitch').dataset.targetDb = database;
        renderDataImportDbSwitch();
        document.getElementById('dataImportTargetTable').value = item.name;
        document.getElementById('dataImportTargetTable').focus();
        return;
      }
      if (action !== 'drop' && action !== 'rename') return;
      if (action === 'rename' && group !== 'tables') return;
      let newName;
      changing = true;
      state.objectBusy = true;
      const picker = root.querySelector('#dbwDatabase');
      picker.disabled = true;
      try {
        if (action === 'rename') {
          newName = await dialog(`为表${item.name}输入新名称`, {input: true, confirm: true, value: item.name, title: '重命名表'});
          if (newName === false || newName == null) return;
          newName = newName.trim();
          if (!newName || newName === item.name) { await setStatus('请输入不同的新表名', true); return; }
        }
        let confirmed = false;
        let result;
        while (true) {
          try {
            result = await postApi('/myai/apijson/manager/r/07', {
              database, table: item.name, object_type: item.type, action, new_name: newName, confirm_write: confirmed,
            });
            break;
          } catch (error) {
            if (error.status !== 409 || !error.data?.requires_confirmation || confirmed) throw error;
            const objectLabel = group === 'tables' ? '表' : group === 'views' ? '视图' : String(item.type || '').toUpperCase() === 'FUNCTION' ? '函数' : '存储过程';
            const warning = action === 'drop' ? `删除${objectLabel}会移除数据库对象，无法通过界面撤销。` : '重命名可能影响引用该表的SQL、视图和业务程序。';
            if (!await confirmAction(`${warning}\n\n数据库：${database.toUpperCase()}\n\n${error.data.sql}\n\n确认执行？`)) return;
            confirmed = true;
          }
        }
        const objectType = String(item.type || '').toUpperCase() === 'BASE TABLE' ? 'TABLE' : String(item.type || '').toUpperCase();
        if (state.object?.detail.name === item.name && state.object.detail.object_type === objectType) clearObject();
        await loadObjects();
        if (result.cache_warning) await setStatus(result.cache_warning, true);
        else root.querySelector('#dbwExportStatus').textContent = action === 'drop' ? `已删除${group === 'tables' ? '表' : group === 'views' ? '视图' : String(item.type || '').toUpperCase() === 'FUNCTION' ? '函数' : '存储过程'} ${item.name}` : `已重命名${item.name} → ${newName}`;
      } catch (error) {
        await setStatus(error.message, true);
      } finally {
        changing = false;
        state.objectBusy = false;
        syncExportButtons();
        picker.disabled = state.loadingObjects || state.objectBusy;
      }
    }
    menu.addEventListener('click', event => {
      const button = event.target.closest('[data-table-action]');
      if (!button || button.disabled || !target) return;
      const selected = target;
      hideMenu();
      return objectAction(button.dataset.tableAction, selected.item, selected.database, selected.group, event);
    });
    menu.addEventListener('keydown', event => {
      const buttons = [...menu.querySelectorAll('button:not(:disabled)')];
      const index = buttons.indexOf(document.activeElement);
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        buttons[(index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length].focus();
      }
    });
    document.addEventListener('pointerdown', event => { if (!menu.contains(event.target)) hideMenu(); });
    document.addEventListener('keydown', event => { if (event.key === 'Escape') hideMenu(); });
    document.addEventListener('scroll', hideMenu, true);
    window.addEventListener('resize', hideMenu);
    root.querySelector('#dbwExportResult').addEventListener('click', exportResult);
    root.querySelector('#dbwExportTableData').addEventListener('click', event => {
      if (exportDenied(event)) return;
      const detail = state.object?.detail;
      if (detail?.object_type === 'TABLE') exportCsv({database: state.database, table: detail.name}, detail.name);
    });
    return {bindObject, bindTable, syncExportButtons};
  }
  window.DatabaseWorkbenchTableActions = {create};
})();
