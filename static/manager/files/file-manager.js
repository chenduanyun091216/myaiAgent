(function () {
  const state = { query: '', source: '', fileType: '', groupId: '', createdBy: '', page: 1, pageSize: 20, loading: false, request: 0, groups: [], files: [], selectedFileId: '' };
  window.managerFilesDirty = true;
  const $ = id => document.getElementById(id);
  let toastTimer = 0;
  const bytes = value => {
    let size = Number(value) || 0;
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let index = 0;
    while (size >= 1024 && index < units.length - 1) { size /= 1024; index += 1; }
    return `${size >= 10 || index === 0 ? Math.round(size) : size.toFixed(1)} ${units[index]}`;
  };
  const sourceName = source => ({ upload: '用户上传', personal_favorite: '个人收藏箱', chat_upload: '智能对话上传', microchat: '微聊文件', vector_import: '向量数据库导入', workflow_input: '工作流输入', workflow_output: '工作流产物', agent_output: '智能体产物' }[source] || source || '其他');
  const fileTypeName = file => file.file_type_label || ({ image: '图片', pdf: 'PDF', word: 'Word文档', excel: 'Excel表格', presentation: '演示文稿', text: '文本', code: '代码', archive: '压缩包', audio: '音频', video: '视频', font: '字体', other: '其他' }[file.file_type] || '其他');
  const isImageFile = file => file?.file_type === 'image' || String(file?.media_type || '').toLowerCase().startsWith('image/');
  const isAdmin = () => Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser?.is_admin);
  const canManageOwner = owner => Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && (managerCurrentUser.is_admin || owner === managerCurrentUser.username));
  const canManageFile = file => canManageOwner(file.created_by);
  const isUserUpload = file => file.source === 'upload' || file.source === 'chat_upload';
  const canDelete = file => canManageFile(file) && (!file.common_download || isAdmin()) && (isUserUpload(file) || Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && managerCurrentUser.is_admin));
  const deleteConfirmation = file => file?.common_download
    ? '此文件已设置为常用下载，可能已在其他地方使用。删除后文件及其下载链接将失效，请谨慎操作。确认删除吗？'
    : '删除后文件将从文件卷移除，确认继续吗？';
  const showToast = (message, error = false) => {
    if (/无权|权限|仅.*(?:管理员|创建者|创建人)/.test(String(message))) { showManagerPermissionToast(message); return; }
    let node = $('fileManagerToast');
    if (!node) {
      node = document.createElement('div');
      node.id = 'fileManagerToast';
      node.className = 'file-manager-toast';
      node.setAttribute('role', 'status');
      node.setAttribute('aria-live', 'polite');
      document.body.appendChild(node);
    }
    node.textContent = message;
    node.classList.toggle('is-error', error);
    node.classList.add('is-visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => node.classList.remove('is-visible'), 2200);
  };
  async function copyFileLinkToClipboard(value){await copyManagerText(value);}
  const renderGroupOptions = () => {
    const filter = $('fileGroupFilter');
    if (!filter) return;
    const selected = state.groupId;
    filter.innerHTML = '<option value="">全部分组</option>' + state.groups.map(group => `<option value="${escapeHtml(group.group_id)}">${escapeHtml(group.name)}（${group.file_count || 0}）</option>`).join('');
    filter.value = state.groups.some(group => group.group_id === selected) ? selected : '';
    if (filter.value !== selected) state.groupId = '';
    const current = state.groups.find(group => group.group_id === state.groupId);
    setManagerPermission($('fileDeleteGroupBtn'), !filter.value || canManageOwner(current?.created_by), '无权删除该分组，仅创建者或管理员可操作'); $('fileDeleteGroupBtn').disabled = !filter.value;
    if ($('fileCurrentGroupName')) $('fileCurrentGroupName').textContent = current ? `${current.name}（${current.file_count || 0}）` : '全部分组';
  };
  const updateFilterOptionCounts = counts => {
    const update = (filter, values) => {
      if (!filter) return;
      for (const option of filter.options) {
        if (!option.value) continue;
        if (!option.dataset.baseLabel) option.dataset.baseLabel = option.textContent.replace(/\s*（[\d,]+）$/, '');
        const count = Number(values?.[option.value] || 0);
        option.textContent = `${option.dataset.baseLabel}（${count.toLocaleString()}）`;
      }
    };
    update($('fileSourceFilter'), counts?.sources);
    update($('fileTypeFilter'), counts?.types);
    update($('fileCreatorFilter'), counts?.creators);
    const groupCounts = counts?.groups || {};
    const groupFilter = $('fileGroupFilter');
    if (groupFilter) {
      for (const option of groupFilter.options) {
        if (!option.value) continue;
        const group = state.groups.find(item => item.group_id === option.value);
        const count = Number(groupCounts[option.value] || 0);
        option.textContent = `${group?.name || option.textContent}（${count.toLocaleString()}）`;
      }
    }
    const current = state.groups.find(item => item.group_id === state.groupId);
    if ($('fileCurrentGroupName')) $('fileCurrentGroupName').textContent = current ? `${current.name}（${Number(groupCounts[current.group_id] || 0).toLocaleString()}）` : '全部分组';
  };
  const renderCreatorOptions = counts => {
    const filter = $('fileCreatorFilter');
    if (!filter) return;
    const users = new Map(managerDisplayUsers.map(user => [user.username, user]));
    const creators = Object.entries(counts || {});
    if (state.createdBy && !Object.prototype.hasOwnProperty.call(counts || {}, state.createdBy)) creators.push([state.createdBy, 0]);
    creators.sort(([left], [right]) => {
      const leftName = users.has(left) ? managerUserDisplayName(users.get(left)) : left;
      const rightName = users.has(right) ? managerUserDisplayName(users.get(right)) : right;
      return leftName.localeCompare(rightName, 'zh-CN');
    });
    filter.innerHTML = '<option value="">全部创建者</option>' + creators.map(([username]) => {
      const user = users.get(username);
      const label = user ? managerUserDisplayName(user) : username;
      return `<option value="${escapeHtml(username)}">${escapeHtml(label)}</option>`;
    }).join('');
    filter.value = state.createdBy;
  };
  const groupSelect = file => {
    const selected = file.groups?.[0]?.group_id || '';
    return `<select class="file-group-select" data-file-group="${escapeHtml(file.file_id)}" aria-label="选择文件分组"><option value="">未分组</option>${state.groups.map(group => `<option value="${escapeHtml(group.group_id)}" ${group.group_id === selected ? 'selected' : ''} ${canManageOwner(group.created_by) ? '' : 'disabled'}>${escapeHtml(group.name)}</option>`).join('')}</select>`;
  };
  const creatorBadge = username => {
    const owner = String(username || '');
    let hash = 2166136261;
    for (const char of owner) hash = Math.imul(hash ^ char.codePointAt(0), 16777619) >>> 0;
    const name = managerDisplayUsers.find(user => user.username === owner)?.full_name || owner || '—';
    return `<span class="file-creator-badge" style="--creator-hue:${hash % 360}" title="${escapeHtml(name)}">${escapeHtml(name)}</span>`;
  };
  const render = result => {
    $('fileTotalCount').textContent = Number(result.total || 0).toLocaleString();
    $('fileTotalBytes').textContent = bytes(result.total_bytes);
    $('filePhysicalCount').textContent = Number(result.physical_files || 0).toLocaleString();
    $('filePhysicalBytes').textContent = bytes(result.physical_bytes);
    $('fileCreatorCount').textContent = Number(result.creator_count || 0).toLocaleString();
    $('fileGroupCount').textContent = Number(result.group_count || 0).toLocaleString();
    const rows = result.files || [];
    state.files = rows;
    const total = Number(result.total || 0);
    const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
    $('fileListCount').textContent = `${total.toLocaleString()}个文件`;
    $('filePageInfo').textContent = `第${state.page} / ${totalPages}页`;
    $('filePrevPage').disabled = state.page <= 1;
    $('fileNextPage').disabled = state.page >= totalPages;
    $('fileRows').innerHTML = rows.length ? rows.map(file => {
      const href = file.download_url || '#';
      const remark = String(file.remark || '').trim();
      const favoriteFile = file.source === 'personal_favorite';
      const deletable = canDelete(file);
      const deleteTitle = deletable ? '删除文件' : file.common_download ? '常用下载文件仅管理员可删除' : isUserUpload(file) ? '仅文件创建者或管理员可删除' : '非用户上传文件仅管理员可删除';
      const commonDownload = Boolean(file.common_download);
      const commonDownloadTitle = commonDownload ? '取消常用下载' : '设为常用下载';
      const commonDownloadPermission = canManageFile(file) ? '' : ' data-manager-permission="无权设置常用下载，仅文件创建者或管理员可操作" aria-disabled="true"';
      const filename = escapeHtml(file.filename || file.original_name || '未命名');
      const fileNameControl = `<button type="button" class="file-name-button" data-preview-file="${escapeHtml(file.file_id)}"><span>${filename}</span><small>${escapeHtml(file.file_id || '')}</small></button>`;
      return `<tr data-preview-file="${escapeHtml(file.file_id)}" class="${state.selectedFileId === file.file_id ? 'is-selected' : ''}"><td>${fileNameControl}</td><td><span class="file-type-badge type-${escapeHtml(file.file_type || 'other')}">${escapeHtml(fileTypeName(file))}</span></td><td class="file-size-cell">${bytes(file.size_bytes)}</td><td><span class="file-source-badge source-${escapeHtml(file.source || 'other')}">${escapeHtml(sourceName(file.source))}</span></td><td>${favoriteFile ? '—' : groupSelect(file)}</td><td>${favoriteFile ? '—' : `<input class="file-remark-input${remark ? '' : ' is-empty'}" data-file-remark="${escapeHtml(file.file_id)}" value="${escapeHtml(remark)}" maxlength="255" placeholder="添加备注" aria-label="${escapeHtml(file.filename || '文件')}备注">`}</td><td>${creatorBadge(file.created_by)}</td><td>${escapeHtml(file.created_at || '')}</td><td>${favoriteFile ? '—' : `<button type="button" class="file-common-download-toggle${commonDownload ? ' is-active' : ''}" data-common-download="${escapeHtml(file.file_id)}" role="switch" aria-checked="${commonDownload}" title="${commonDownloadTitle}"${commonDownloadPermission}><span class="file-common-download-switch" aria-hidden="true"></span><span>${commonDownload ? '已设置' : '未设置'}</span></button>`}</td><td><div class="file-row-actions"><button type="button" class="small-btn secondary file-row-action-btn" data-copy-file="${escapeHtml(href)}"><svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5" y="5" width="8" height="8" rx="1"/><path d="M10 5V3H3v7h2"/></svg>复制链接</button>${favoriteFile ? '' : `<button type="button" class="small-btn danger file-row-action-btn${deletable ? '' : ' is-disabled'}" data-delete-file="${escapeHtml(file.file_id)}" title="${escapeHtml(deleteTitle)}" aria-label="${escapeHtml(deleteTitle)}"${deletable ? '' : ` data-manager-permission="${escapeHtml(deleteTitle)}" aria-disabled="true"`}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 4h10M6 4V2.5h4V4m2 0-.6 9H4.6L4 4m2.5 2.5v4m3-4v4"/></svg>删除文件</button>`}</div></td></tr>`;
    }).join('') : '<tr><td colspan="10" class="muted file-empty-cell">暂无文件，上传后会显示在这里</td></tr>';
    for (const row of $('fileRows').querySelectorAll('tr[data-preview-file]')) {
      const file = rows.find(item => item.file_id === row.dataset.previewFile);
      if (!file || canManageFile(file)) continue;
      const groupSelect = row.querySelector('[data-file-group]');
      if (groupSelect) setManagerPermission(groupSelect, false, '无权修改该文件分组，仅创建者或管理员可操作');
      const remark = row.querySelector('[data-file-remark]');
      if (remark) { remark.readOnly = true; setManagerPermission(remark, false, '无权修改该文件备注，仅创建者或管理员可操作'); }
    }
    if (state.selectedFileId && !rows.some(file => file.file_id === state.selectedFileId)) closePreview();
  };
  async function loadGroups() {
    const result = await api('/myai/apijson/manager/files/groups');
    state.groups = result.groups || [];
    renderGroupOptions();
  }
  async function loadFileManager(showEntry = !state.request) {
    const request = ++state.request;
    state.loading = true;
    try {
      await loadGroups();
      const params = new URLSearchParams({ q: state.query, source: state.source, file_type: state.fileType, group_id: state.groupId, created_by: state.createdBy, limit: String(state.pageSize), offset: String((state.page - 1) * state.pageSize) });
      const result = await api(`/myai/apijson/manager/files?${params}`);
      if (request !== state.request) return;
      renderCreatorOptions(result.filter_counts?.creators);
      updateFilterOptionCounts(result.filter_counts);
      const totalPages = Math.max(1, Math.ceil(Number(result.total || 0) / state.pageSize));
      if (state.page > totalPages) { state.page = totalPages; return loadFileManager(showEntry); }
      render(result);
      if (showEntry) window.ManagerActionFeedback?.results($('fileRows'));
      window.managerFilesDirty = false;
      window.managerFilesLoadedAt = Date.now();
    } catch (error) {
      if (request !== state.request) return;
      showToast(error.message, true);
      $('fileRows').innerHTML = `<tr><td colspan="10" class="muted file-empty-cell">${escapeHtml(error.message)}</td></tr>`;
    } finally { if (request === state.request) state.loading = false; }
  }
  async function uploadFile(file) {
    if (!file) return;
    if (file.size > 256 * 1024 * 1024) { showToast(`文件“${file.name}”超过256 MiB限制`, true); return; }
    const form = new FormData(); form.append('file', file);
    if (state.groupId) form.append('group_id', state.groupId);
    try { await api('/myai/apijson/manager/files', { method: 'POST', body: form,
      uploadProgress: {anchor: $('fileRows')?.closest('table')?.parentElement, label: file.name} }); showToast('上传成功'); await loadFileManager(); }
    catch (error) { showToast(error.message, true); }
  }
  async function createGroup() {
    const name = await uiPrompt('请输入文件分组名称');
    if (!name?.trim()) return;
    try {
      const result = await api('/myai/apijson/manager/files/groups', { method: 'POST', body: JSON.stringify({ name: name.trim() }) });
      state.groupId = result.group?.group_id || '';
      state.page = 1;
      await loadFileManager();
      showToast(`已切换到分组“${name.trim()}”，接下来上传的文件会自动归入该分组。`);
    } catch (error) { showToast(error.message, true); }
  }
  async function deleteGroup() {
    const groupId = $('fileGroupFilter')?.value;
    const group = state.groups.find(item => item.group_id === groupId);
    if (!group || !canManageOwner(group.created_by) || !await uiConfirm(`删除分组“${group.name}”吗？文件本身不会删除。`)) return;
    try { await api(`/myai/apijson/manager/files/groups/${encodeURIComponent(groupId)}`, { method: 'DELETE' }); state.groupId = ''; await loadFileManager(); }
    catch (error) { showToast(error.message, true); }
  }
  async function loadHtmlFile(downloadUrl) {
    const response = await fetch(downloadUrl, {credentials: 'same-origin'});
    if (!response.ok) {
      const errors = {401: '请重新登录后打开文件。', 403: '无权打开该文件。', 404: '文件不存在。', 410: '文件已过期。'};
      throw new Error(errors[response.status] || '打开文件失败，请重试。');
    }
    return {blob: await response.blob()};
  }
  function openPreview(fileId) {
    const file = state.files.find(item => item.file_id === fileId);
    if (!file) return;
    window.ManagerFilePreview.close();
    state.selectedFileId = fileId;
    document.querySelectorAll('#fileRows tr[data-preview-file]').forEach(row => row.classList.toggle('is-selected', row.dataset.previewFile === state.selectedFileId));
    window.ManagerFilePreview.open({
      filename: file.filename || file.original_name,
      mediaType: file.media_type || '',
      previewUrl: file.preview_url || `/myai/manager/files/${encodeURIComponent(fileId)}/preview`,
      downloadUrl: file.download_url,
      loadHtml: file.download_url ? () => loadHtmlFile(file.download_url) : undefined,
      mediaUrl: !file.preview_url && isImageFile(file) ? `${file.download_url}${file.download_url.includes('?') ? '&' : '?'}inline=1&variant=full` : undefined,
      onClose: () => {
        state.selectedFileId = '';
        document.querySelectorAll('#fileRows tr.is-selected').forEach(row => row.classList.remove('is-selected'));
      }
    });
  }
  function closePreview() { state.selectedFileId = ''; window.ManagerFilePreview.close(); }
  document.addEventListener('DOMContentLoaded', () => {
    $('fileRefreshBtn')?.addEventListener('click', loadFileManager);
    $('fileUploadBtn')?.addEventListener('click', () => $('fileUploadInput')?.click());
    $('fileCreateGroupBtn')?.addEventListener('click', createGroup);
    $('fileDeleteGroupBtn')?.addEventListener('click', deleteGroup);
    $('fileSearchInput')?.addEventListener('input', event => { state.query = event.target.value.trim(); state.page = 1; loadFileManager(true); });
    $('fileSourceFilter')?.addEventListener('change', event => { state.source = event.target.value; state.page = 1; loadFileManager(true); });
    $('fileTypeFilter')?.addEventListener('change', event => { state.fileType = event.target.value; state.page = 1; loadFileManager(true); });
    $('fileCreatorFilter')?.addEventListener('change', event => { state.createdBy = event.target.value; state.page = 1; loadFileManager(true); });
    $('fileGroupFilter')?.addEventListener('change', event => { state.groupId = event.target.value; state.page = 1; const group = state.groups.find(item => item.group_id === state.groupId); setManagerPermission($('fileDeleteGroupBtn'), !state.groupId || canManageOwner(group?.created_by), '无权删除该分组，仅创建者或管理员可操作'); $('fileDeleteGroupBtn').disabled = !state.groupId; loadFileManager(true); });
    $('filePrevPage')?.addEventListener('click', () => { if (state.page > 1) { state.page -= 1; loadFileManager(true); } });
    $('fileNextPage')?.addEventListener('click', () => { state.page += 1; loadFileManager(true); });
    $('fileUploadInput')?.addEventListener('change', async event => { for (const file of [...(event.target.files || [])]) await uploadFile(file); event.target.value = ''; });
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && state.selectedFileId) closePreview(); });
    $('fileRows')?.addEventListener('change', async event => {
      const select = event.target.closest('[data-file-group]');
      if (!select) return;
      try { await api(`/myai/apijson/manager/files/${encodeURIComponent(select.dataset.fileGroup)}/group`, { method: 'PUT', body: JSON.stringify({ group_id: select.value || null }) }); await loadFileManager(); if (state.selectedFileId) openPreview(state.selectedFileId); showToast('文件分组已更新'); }
      catch (error) { showToast(error.message, true); }
    });
    $('fileRows')?.addEventListener('change', async event => {
      const input = event.target.closest('[data-file-remark]');
      if (!input) return;
      const file = state.files.find(item => item.file_id === input.dataset.fileRemark);
      if (!file || input.value.trim() === String(file.remark || '').trim()) return;
      try {
        const result = await api(`/myai/apijson/manager/files/${encodeURIComponent(file.file_id)}/remark`, { method: 'PUT', body: JSON.stringify({ remark: input.value.trim() }) });
        file.remark = result.remark || '';
        input.value = file.remark;
        window.ManagerActionFeedback?.updatedRow(input.closest('tr'));
        showToast('文件备注已保存');
      } catch (error) { input.value = file.remark || ''; showToast(error.message, true); }
    });
    $('fileRows')?.addEventListener('keydown', event => { if (event.key === 'Enter' && (event.isComposing || event.keyCode === 229)) return; if (event.key === 'Enter' && event.target.closest('[data-file-remark]')) { event.preventDefault(); event.target.blur(); } });
    $('fileRows')?.addEventListener('click', async event => {
      const commonDownload = event.target.closest('[data-common-download]');
      if (commonDownload) {
        event.preventDefault();
        event.stopPropagation();
        const file = state.files.find(item => item.file_id === commonDownload.dataset.commonDownload);
        if (!file) return;
        const enabled = commonDownload.getAttribute('aria-checked') !== 'true';
        commonDownload.disabled = true;
        try {
          const result = await api(`/myai/apijson/manager/files/${encodeURIComponent(file.file_id)}/common-download`, { method: 'PUT', body: JSON.stringify({ enabled }) });
          file.common_download = Boolean(result.common_download);
          commonDownload.classList.toggle('is-active', file.common_download);
          commonDownload.setAttribute('aria-checked', String(file.common_download));
          commonDownload.title = file.common_download ? '取消常用下载' : '设为常用下载';
          commonDownload.lastElementChild.textContent = file.common_download ? '已设置' : '未设置';
          showToast(file.common_download ? '已加入常用下载' : '已移出常用下载');
        } catch (error) { showToast(error.message, true); }
        finally { commonDownload.disabled = false; }
        return;
      }
      const preview = event.target.closest('[data-preview-file]');
      if (preview && !event.target.closest('[data-file-group],[data-file-remark],[data-common-download],[data-copy-file],[data-delete-file]')) {
        const file = state.files.find(item => item.file_id === preview.dataset.previewFile);
        if (file) openPreview(file.file_id);
        return;
      }
      const copy = event.target.closest('[data-copy-file]');
      if (copy) { const url = new URL(copy.dataset.copyFile, window.location.origin).href; try { await copyFileLinkToClipboard(url); window.ManagerActionFeedback?.success(copy, '已复制'); showToast('下载链接已复制'); } catch (_) { showToast('复制失败，请检查浏览器剪贴板权限', true); } return; }
      const remove = event.target.closest('[data-delete-file]');
      if (!remove) return;
      const file = state.files.find(item => item.file_id === remove.dataset.deleteFile);
      if (!canDelete(file || {})) {
        showToast(isUserUpload(file || {})
          ? '仅文件创建者或管理员可删除此文件。'
          : '非用户上传文件仅管理员可删除。');
        return;
      }
      if (!(await uiConfirm(deleteConfirmation(file)))) return;
      try { const confirmation = file.common_download ? '?confirm_common_download=true' : ''; const result = await api(`/myai/apijson/manager/files/${encodeURIComponent(remove.dataset.deleteFile)}${confirmation}`, { method: 'DELETE' }); if (state.selectedFileId === remove.dataset.deleteFile) closePreview(); await loadFileManager(); if (result.message) showToast(result.message); }
      catch (error) { showToast(error.message, true); }
    });
  });
  window.loadFileManager = loadFileManager;
  window.notifyManagerFilesChanged = source => window.dispatchEvent(new CustomEvent('myai:files-changed', { detail: { source } }));
  window.addEventListener('myai:files-changed', () => {
    state.page = 1;
    state.request += 1;
    state.loading = false;
    window.managerFilesDirty = true;
    if ($('view-files')?.classList.contains('active')) loadFileManager();
  });
  document.addEventListener('DOMContentLoaded', () => {
    if (!state.request && $('view-files')?.classList.contains('active')) loadFileManager();
  });
})();
