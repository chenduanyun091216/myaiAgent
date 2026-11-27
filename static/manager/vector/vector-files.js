(function () {
  const root = document.getElementById('vectorImportedFiles');
  if (!root) return;
  const list = root.querySelector('.vector-imported-files-list');
  const bytes = value => {
    let size = Number(value) || 0;
    const units = ['B', 'KB', 'MB', 'GB'];
    let index = 0;
    while (size >= 1024 && index < units.length - 1) { size /= 1024; index += 1; }
    return `${size >= 10 || index === 0 ? Math.round(size) : size.toFixed(1)} ${units[index]}`;
  };
  const render = files => {
    const collectionName = typeof collection === 'function' ? collection() : '';
    files = files.filter(file => !collectionName || file.collection_name === collectionName);
    root.hidden = false;
    if (!files.length) {
      list.innerHTML = '<span class="vector-files-empty">当前集合暂无上传文档</span>';
      return;
    }
    list.innerHTML = files.map(file => {
      const filename = file.filename || file.original_name || '未命名文件';
      return `<div class="vector-imported-file"><a class="vector-imported-file-link" href="${escapeHtml(file.download_url || '#')}" target="_blank" rel="noopener"><span>${escapeHtml(filename)}</span><small>${bytes(file.size_bytes)} · ${escapeHtml(file.created_at || '')}</small></a><button class="vector-imported-file-delete" type="button" data-vector-file-delete="${escapeHtml(file.file_id || '')}" data-vector-file-name="${escapeHtml(filename)}" data-common-download="${Boolean(file.common_download)}" title="删除上传文档" aria-label="删除上传文档${escapeHtml(filename)}">×</button></div>`;
    }).join('');
  };
  window.deleteVectorImportedFile = async function (fileId, filename, button) {
    if (!fileId) return;
    const retentionNote = button?.dataset.commonDownload === 'true'
      ? '\n该文件已设置为常用下载，删除后仍会保留在文件管理中。'
      : '';
    if (!await uiConfirm(`确认删除上传文档“${filename}”及关联的向量索引吗？${retentionNote}`)) return;
    if (button) button.disabled = true;
    try {
      await api('/myai/apijson/chromadb/import/delete', {method: 'POST', body: JSON.stringify({file_id: fileId, collection_name: collection()})});
      await loadCollections();
    } catch (error) {
      if (button) button.disabled = false;
      await uiAlert(`删除上传文档失败：${error.message}`);
    }
  };
  window.loadVectorImportedFiles = async function () {
    const collectionName = typeof collection === 'function' ? collection() : '';
    if (!collectionName) {
      root.hidden = false;
      list.innerHTML = '<span class="vector-files-empty">选择集合后显示上传记录</span>';
      return;
    }
    try {
      const params = new URLSearchParams({source: 'vector_import', collection_name: collectionName, limit: '20', offset: '0'});
      const result = await api(`/myai/apijson/manager/files?${params}`);
      render(result.files || []);
    } catch (error) {
      root.hidden = false;
      list.innerHTML = `<span class="vector-files-empty">${escapeHtml(error.message || '读取上传文档失败')}</span>`;
    }
  };
  const input = document.querySelector('#view-vector .import-card input[type="file"]');
  if (input) {
    const originalChange = input.onchange;
    input.onchange = async event => {
      if (typeof originalChange === 'function') await originalChange.call(input, event);
      await window.loadVectorImportedFiles();
    };
  }
  list.addEventListener('click', event => {
    const button = event.target.closest('[data-vector-file-delete]');
    if (!button) return;
    event.preventDefault();
    event.stopPropagation();
    window.deleteVectorImportedFile(button.dataset.vectorFileDelete, button.dataset.vectorFileName || '未命名文件', button);
  });
  document.getElementById('collectionSelect')?.addEventListener('change', window.loadVectorImportedFiles);
  const originalSwitchView = window.switchView;
  if (typeof originalSwitchView === 'function') {
    window.switchView = function (name, ...args) {
      originalSwitchView(name, ...args);
      if (name === 'vector') window.loadVectorImportedFiles();
    };
  }
  if (typeof managerCurrentUser !== 'undefined' && managerCurrentUser) window.loadVectorImportedFiles();
})();
