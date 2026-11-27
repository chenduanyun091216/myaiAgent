(() => {
  const panel = document.getElementById('personalFavoritesPanel');
  if (!panel) return;
  const endpoint = '/myai/apijson/manager/personal-favorites';
  const state = {items: [], total: 0, detailEditing: null, session: 0, request: 0, busy: false, maxBytes: 0};
  const types = {text: ['文字', '≡'], link: ['网址', '↗'], file: ['文件', '▤']};
  let searchTimer, uploadController, detailExit, dragDepth = 0;
  const message = text => { $('favoritesMessage').textContent = text; $('favoritesStatus').hidden = !text; };
  function notifyFilesChanged() {
    window.ManagerReadCache?.invalidate();
    window.notifyManagerFilesChanged?.('personal_favorite');
  }
  const size = value => value >= 1048576 ? `${(value / 1048576).toFixed(1)} MB` : value >= 1024 ? `${(value / 1024).toFixed(1)} KB` : `${value} B`;
  const safeUrl = value => {
    try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : ''; }
    catch (_) { return ''; }
  };
  const markdownContent = value => {
    const body = document.createElement('div');
    body.innerHTML = renderManagerMarkdown(value);
    body.querySelectorAll('a[href]').forEach(link => {
      const address = link.getAttribute('href');
      const url = safeUrl(address);
      if (!url) { link.replaceWith(document.createTextNode(link.textContent)); return; }
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    });
    return body.innerHTML;
  };
  const render = (animateReflow = false, animateInsert = false) => {
    const positions = new Map();
    const motion = (animateReflow || animateInsert) && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (motion) {
      $('favoritesList').querySelectorAll('[data-favorite-id]').forEach(card => positions.set(card.dataset.favoriteId, card.getBoundingClientRect()));
    }
    $('favoritesLoadMore').hidden = state.items.length >= state.total;
    $('favoritesList').innerHTML = state.items.length ? state.items.map(item => {
      const [label, icon] = types[item.kind] || types.text;
      const url = safeUrl(item.url);
      const hint = item.kind === 'file' ? '点击预览文件' : '点击卡片编辑文本';
      const date = String(item.created_at || '').replace('T', ' ').slice(0, 16);
      return `<article class="favorite-card" data-favorite-id="${escapeHtml(item.id)}" tabindex="0" role="group" aria-label="编辑${escapeHtml(item.title)}">
        <div class="favorite-card-head"><span class="favorite-card-icon" aria-hidden="true">${icon}</span><div class="favorite-card-heading"><h3><button type="button" class="favorite-card-title" data-favorite-action="view">${escapeHtml(item.title)}</button></h3><div class="favorite-card-meta">${label}${date ? ` · ${escapeHtml(date)}` : ''}${item.kind === 'file' ? ` · ${size(Number(item.size_bytes || 0))}` : ''}</div></div><span class="favorite-card-hint">${hint}</span></div>
        <div class="favorite-card-preview">${url ? `<a class="favorite-card-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.url)}</a>` : ''}
        ${item.kind === 'file' ? `<div class="favorite-card-filename">${escapeHtml(item.filename)}</div>` : ''}
        ${item.content ? `<div class="favorite-card-content chat-markdown">${markdownContent(item.content)}</div>` : ''}
        </div><div class="favorite-card-actions">
          ${item.kind === 'file' ? `<a class="small-btn secondary" href="${endpoint}/${encodeURIComponent(item.id)}/download" download>下载文件</a>` : '<button class="favorites-text-button small-btn secondary" type="button" data-favorite-action="copy">复制</button>'}
          <button class="favorites-text-button small-btn secondary favorite-pin" type="button" data-favorite-action="pin" aria-pressed="${Boolean(item.pinned)}"><svg class="manager-button-icon" viewBox="0 0 24 24" aria-hidden="true">${item.pinned ? '<path d="m3 3 18 18M10 4h8l-2 6 3 3v2h-4m-4 0H5v-2l3-3 1-3M12 15v6"/>' : '<path d="M8 3h8l-1 7 4 3v2H5v-2l4-3-1-7ZM12 15v6"/>'}</svg><span>${item.pinned ? '取消置顶' : '置顶卡片'}</span></button>
          <button class="favorites-text-button small-btn danger favorite-delete" type="button" data-favorite-action="delete">删除卡片</button>
        </div></article>`;
    }).join('') : '';
    if (!motion) return;
    $('favoritesList').querySelectorAll('[data-favorite-id]').forEach(card => {
      const before = positions.get(card.dataset.favoriteId);
      if (!card.animate) return;
      if (!before) {
        if (animateInsert) {
          try {
            const animation = card.animate([
              {opacity: 0, transform: 'translateY(16px) scale(.98)'},
              {opacity: 1, transform: 'translateY(0) scale(1)'},
            ], {duration: 360, easing: 'cubic-bezier(.22,1,.36,1)'});
            void animation.finished.catch(() => {});
          } catch (_) { /* The new card stays usable if its entrance animation fails. */ }
        }
        return;
      }
      const after = card.getBoundingClientRect();
      const x = before.left - after.left, y = before.top - after.top;
      if (!x && !y) return;
      try {
        const animation = card.animate([
          {transform: `translate(${x}px,${y}px)`},
          {transform: 'translate(0,0)'},
        ], {duration: 360, easing: 'cubic-bezier(.22,1,.36,1)'});
        void animation.finished.catch(() => {});
      } catch (_) { /* A visual effect must not prevent the updated list from rendering. */ }
    });
  };
  async function load(append = false, deleteCard = null, animateInsert = false) {
    const request = ++state.request, session = state.session;
    const params = new URLSearchParams({q: $('favoritesSearch').value.trim(), offset: append ? state.items.length : 0});
    message('正在读取…');
    $('favoritesLoadMore').disabled = true;
    try {
      const result = await api(`${endpoint}?${params}`);
      if (request !== state.request || session !== state.session) return;
      if (deleteCard) {
        await animateManagerCardDelete(deleteCard, {collapse: false});
        if (request !== state.request || session !== state.session) return;
      }
      state.items = append ? state.items.concat(result.items || []) : result.items || [];
      state.total = Number(result.total || 0);
      state.maxBytes = Number(result.max_file_bytes || 0);
      $('favoriteFileLimit').textContent = `单个文件最大${size(state.maxBytes)}；按账号保存`;
      render(Boolean(deleteCard) || animateInsert, animateInsert);
      message('');
    } catch (error) {
      if (request === state.request && session === state.session) {
        // Do not keep old, actionable results beneath a changed search/filter.
        if (!append) { state.items = []; state.total = 0; render(); }
        message(error.message);
      }
    } finally {
      if (request === state.request && session === state.session) $('favoritesLoadMore').disabled = false;
    }
  }
  function textPayload(text = $('favoriteContent').value) {
    const trimmed = text.trim();
    if (/^https?:/i.test(trimmed)) {
      const address = trimmed.split(/\s/)[0];
      if (!safeUrl(address)) throw new Error('请输入有效的HTTP/HTTPS网址，网址中不能包含账号密码');
      return {kind: 'link', url: address, content: trimmed.slice(address.length).trim()};
    }
    return {kind: 'text', url: '', content: text};
  }
  function showChoices() {
    if (state.busy) return;
    $('favoritesCreateChoices').hidden = !$('favoritesCreateChoices').hidden;
    $('favoritesAddCard').setAttribute('aria-expanded', String(!$('favoritesCreateChoices').hidden));
    if (!$('favoritesCreateChoices').hidden) {
      $('favoritesAddCard').scrollIntoView({block: 'nearest'});
      $('favoriteChooseFile').focus();
    }
  }
  function hideChoices() {
    $('favoritesCreateChoices').hidden = true;
    $('favoritesAddCard').setAttribute('aria-expanded', 'false');
  }
  function showDetail(item) {
    if (item.kind === 'file') {
      window.ManagerFilePreview.open({filename: item.filename, previewUrl: `${endpoint}/${encodeURIComponent(item.id)}/preview`, downloadUrl: `${endpoint}/${encodeURIComponent(item.id)}/download`});
      return;
    }
    state.detailEditing = item;
    $('favoriteDetailTitle').textContent = '编辑收藏';
    $('favoriteDetailEditTitle').value = item.title || '';
    $('favoriteDetailEditContent').value = item.kind === 'link' ? item.url + (item.content ? '\n' + item.content : '') : item.content || '';
    $('favoriteDetailEditor').hidden = false;
    $('favoriteDetailMessage').textContent = '';
    $('favoriteDetailDialog').showModal();
    $('favoriteDetailEditTitle').focus();
  }
  async function uploadFiles(files) {
    if (state.busy || !files.length) return;
    const session = state.session;
    const controller = new AbortController();
    uploadController = controller;
    hideChoices();
    setBusy(true);
    let uploaded = 0;
    const failed = [];
    try {
      for (const file of files) {
        if (session !== state.session) return;
        if (state.maxBytes && file.size > state.maxBytes) { failed.push(`${file.name}：超过${size(state.maxBytes)}`); continue; }
        const label = `${uploaded + failed.length + 1}/${files.length} · ${file.name}`;
        const form = new FormData();
        form.append('file', file);
        form.append('title', file.name.slice(0, 120));
        form.append('content', '');
        try {
          await api(`${endpoint}/upload`, {method: 'POST', body: form, signal: controller.signal,
            uploadProgress: {anchor: $('favoritesDropZone'), label}});
          uploaded++;
          if (session === state.session) notifyFilesChanged();
        }
        catch (error) { failed.push(`${file.name}：${error.message}`); }
      }
      if (session !== state.session) return;
      await load(false, null, uploaded > 0);
      if (session === state.session) message(failed.length ? `已上传${uploaded}个；${failed.join('；')}` : `已上传${uploaded}个文件`);
    } finally {
      if (uploadController === controller) uploadController = null;
      if (session === state.session) { setBusy(false); $('favoriteFile').value = ''; }
    }
  }
  function setBusy(value) {
    state.busy = value;
    $('savePersonalFavorite').disabled = value;
    $('cancelFavoriteEdit').disabled = value;
    $('addPersonalFavorite').disabled = value;
    ['favoritesAddCard', 'favoriteChooseFile', 'favoriteChooseText'].forEach(id => { $(id).disabled = value; });
    $('savePersonalFavorite').textContent = value ? '保存中…' : '保存收藏';
    $('cancelFavoriteDetailEdit').disabled = value;
    $('saveFavoriteDetailEdit').disabled = value;
    $('saveFavoriteDetailEdit').textContent = value ? '保存中…' : '保存';
  }
  function showCreateForm() {
    if (state.busy) return;
    hideChoices();
    $('favoritesForm').reset();
    $('favoriteFormMessage').textContent = '';
    $('favoritesForm').hidden = false;
    panel.querySelector('.favorites-scroll').scrollTop = 0;
    $('favoriteTitle').focus();
  }
  function closeDetail(immediate = false) {
    const dialog = $('favoriteDetailDialog');
    if (!dialog.open || (detailExit && !immediate)) return;
    state.detailEditing = null;
    if (immediate || typeof dialog.animate !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      dialog.close();
      detailExit?.cancel();
      detailExit = null;
      dialog.classList.remove('favorites-detail-closing');
      return;
    }
    const {opacity, transform} = getComputedStyle(dialog);
    dialog.classList.add('favorites-detail-closing');
    const exit = dialog.animate([
      {opacity, transform},
      {opacity: 0, transform: 'translateY(8px) scale(.985)'},
    ], {duration: 260, easing: 'ease-out', fill: 'forwards'});
    detailExit = exit;
    void exit.finished.then(() => {
      if (detailExit === exit) closeDetail(true);
    }, () => {});
  }
  function close(restoreFocus = true) {
    window.ManagerFilePreview.close();
    closeDetail(true);
    hideChoices();
    dragDepth = 0; $('favoritesDropZone').classList.remove('is-dragover');
    if (panel.dataset.agentStudioWorkbenchPopover === 'true') { try { panel.hidePopover?.(); } catch (_) {} }
    panel.hidden = true;
    document.body.classList.remove('personal-favorites-open');
    $('openPersonalFavorites').setAttribute('aria-expanded', 'false');
    if (restoreFocus) $('openPersonalFavorites').focus();
  }
  function openPersonalFavoritesPanel() {
    const workbenchOpen = Boolean(document.getElementById('agentStudioWorkbench')?.open);
    const wichatOpen = Boolean(!document.getElementById('wichat-window')?.hidden);
    if (workbenchOpen || wichatOpen) {
      panel.setAttribute('popover', 'manual');
      if (workbenchOpen) panel.dataset.agentStudioWorkbenchPopover = 'true';
    }
    panel.hidden = false;
    if (workbenchOpen || wichatOpen) { try { panel.showPopover?.(); } catch (_) {} }
    if (wichatOpen) window.raisePersonalFavoritesAboveWiChat?.();
    document.body.classList.add('personal-favorites-open');
    $('openPersonalFavorites').setAttribute('aria-expanded', 'true');
    if (window.renderQuickFavoritesStrip) window.renderQuickFavoritesStrip();
    $('favoritesSearch').focus({preventScroll: true});
    load();
  }
  window.raisePersonalFavoritesAboveWiChat = () => {
    const elements=[$('openPersonalFavorites'),$('personalFavoritesPanel').hidden?null:$('personalFavoritesPanel')].filter(Boolean);
    elements.forEach(element=>{
      element.setAttribute('popover','manual');
      element.dataset.wichatLayer='true';
      try{if(element.matches(':popover-open'))element.hidePopover();element.showPopover();}catch(_){}
    });
  };
  window.restorePersonalFavoritesAfterWiChat = () => {
    const workbenchOpen=Boolean(document.getElementById('agentStudioWorkbench')?.open);
    [$('personalFavoritesPanel'),$('openPersonalFavorites')].forEach(element=>{
      if(element.dataset.wichatLayer!=='true')return;
      delete element.dataset.wichatLayer;
      if(workbenchOpen)return;
      try{if(element.matches(':popover-open'))element.hidePopover();}catch(_){}
      element.removeAttribute('popover');
    });
    if(workbenchOpen)window.raiseAgentStudioWorkbenchOverlayControls?.();
  };
  window.resetPersonalFavorites = () => {
    close(false);
    clearTimeout(searchTimer);
    state.session++;
    uploadController?.abort();
    state.request++;
    state.items = [];
    state.total = 0;
    state.detailEditing = null;
    setBusy(false);
    $('favoritesForm').reset();
    $('favoritesForm').hidden = true;
    $('favoriteFormMessage').textContent = '';
    $('favoritesSearch').value = '';
    dragDepth = 0; $('favoritesDropZone').classList.remove('is-dragover');
    $('favoritesList').replaceChildren();
    message('');
  };
  $('openPersonalFavorites').onclick = openPersonalFavoritesPanel;
  $('closePersonalFavorites').onclick = () => close();
  panel.addEventListener('click', event => { if (event.target === panel && !panel.hidden) close(); });
  document.addEventListener('keydown', event => {
    if (panel.hidden || $('favoriteDetailDialog').open || !$('modal').classList.contains('hidden')) return;
    if (event.key === 'Escape') { event.preventDefault(); close(); return; }
    if (event.key !== 'Tab') return;
    const controls = [...panel.querySelectorAll('button, input, select, textarea, a[href]')].filter(element => !element.disabled && element.getClientRects().length);
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) { event.preventDefault(); first?.focus(); }
  });
  $('favoritesSearch').oninput = () => {
    clearTimeout(searchTimer);
    state.request++;
    searchTimer = setTimeout(() => load(), 250);
  };
  $('addPersonalFavorite').onclick = showChoices;
  $('favoritesAddCard').onclick = showChoices;
  $('favoriteChooseText').onclick = showCreateForm;
  $('favoriteChooseFile').onclick = () => { if (!state.busy) $('favoriteFile').click(); };
  $('cancelFavoriteDetailEdit').onclick = () => {
    if (state.busy) return;
    closeDetail();
  };
  $('favoriteDetailEditor').onsubmit = async event => {
    event.preventDefault();
    if (state.busy || !state.detailEditing || !$('favoriteDetailEditor').reportValidity()) return;
    const session = state.session, item = state.detailEditing;
    let payload;
    try { payload = {title: $('favoriteDetailEditTitle').value.trim(), ...textPayload($('favoriteDetailEditContent').value)}; }
    catch (error) { $('favoriteDetailMessage').textContent = error.message; return; }
    setBusy(true);
    $('favoriteDetailMessage').textContent = '';
    try {
      await api(`${endpoint}/${encodeURIComponent(item.id)}`, {method: 'PUT', body: JSON.stringify(payload)});
      if (session !== state.session) return;
      if (state.detailEditing === item) closeDetail();
      await load();
    } catch (error) {
      if (session === state.session) $('favoriteDetailMessage').textContent = error.message;
    } finally { if (session === state.session) setBusy(false); }
  };
  $('closeFavoriteDetail').onclick = () => closeDetail();
  $('favoriteDetailDialog').addEventListener('cancel', event => {
    event.preventDefault();
    closeDetail();
  });
  $('favoriteDetailDialog').addEventListener('close', () => {
    if (!$('favoriteDetailDialog').open) state.detailEditing = null;
  });
  $('favoriteDetailDialog').addEventListener('click', event => { if (event.target === $('favoriteDetailDialog')) { const rect = event.target.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeDetail(); } });
  $('cancelFavoriteEdit').onclick = () => { $('favoritesForm').hidden = true; $('favoritesForm').reset(); $('addPersonalFavorite').focus(); };
  $('favoriteFile').onchange = () => uploadFiles(Array.from($('favoriteFile').files));
  const dropZone = $('favoritesDropZone');
  const isFileDrag = event => Array.from(event.dataTransfer?.types || []).includes('Files');
  dropZone.addEventListener('dragenter', event => { if (isFileDrag(event)) { event.preventDefault(); dragDepth++; if (!state.busy) dropZone.classList.add('is-dragover'); } });
  dropZone.addEventListener('dragover', event => { if (isFileDrag(event)) { event.preventDefault(); event.dataTransfer.dropEffect = state.busy ? 'none' : 'copy'; } });
  dropZone.addEventListener('dragleave', event => { if (isFileDrag(event)) { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dropZone.classList.remove('is-dragover'); } });
  dropZone.addEventListener('drop', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault(); dragDepth = 0; dropZone.classList.remove('is-dragover');
    const files = Array.from(event.dataTransfer.files || []);
    if (!files.length) { message('请拖入文件，暂不支持文件夹'); return; }
    uploadFiles(files);
  });
  $('favoritesLoadMore').onclick = () => load(true);
  $('favoritesForm').onsubmit = async event => {
    event.preventDefault();
    if (state.busy || !$('favoritesForm').reportValidity()) return;
    const session = state.session;
    let payload;
    try { payload = {title: $('favoriteTitle').value.trim(), ...textPayload()}; }
    catch (error) { $('favoriteFormMessage').textContent = error.message; return; }
    setBusy(true);
    $('favoriteFormMessage').textContent = '';
    try {
      await api(endpoint, {method: 'POST', body: JSON.stringify(payload)});
      if (session !== state.session) return;
      $('favoritesForm').hidden = true;
      $('favoritesForm').reset();
      await load(false, null, true);
      $('addPersonalFavorite').focus();
    } catch (error) {
      if (session === state.session) $('favoriteFormMessage').textContent = error.message;
    } finally { if (session === state.session) setBusy(false); }
  };
  $('favoritesList').addEventListener('keydown', event => { if (event.target.matches('[data-favorite-id]') && ['Enter', ' '].includes(event.key)) { event.preventDefault(); const item = state.items.find(value => value.id === event.target.dataset.favoriteId); if (item) showDetail(item); } });
  $('favoritesList').addEventListener('click', async event => {
    const button = event.target.closest('[data-favorite-action]');
    if (button?.disabled) return;
    if (!button && event.target.closest('a, input, textarea')) return;
    const card = event.target.closest('[data-favorite-id]');
    if (!card) return;
    const item = state.items.find(value => value.id === card.dataset.favoriteId);
    if (!item) return;
    const action = button?.dataset.favoriteAction || 'view', session = state.session;
    try {
      if (action === 'view') { showDetail(item); return; }
      if (action === 'copy') {
        await copyManagerText(item.kind === 'link' ? item.url : item.content);
        if (session === state.session) message('已复制');
        return;
      }
      if (action === 'pin') {
        button.disabled = true;
        await api(`${endpoint}/${encodeURIComponent(item.id)}/pin`, {method: 'PUT', body: JSON.stringify({pinned: !item.pinned})});
        if (session !== state.session) return;
        await load();
        if (session === state.session) {
          $('favoritesList').querySelector(`[data-favorite-id="${item.id}"] [data-favorite-action="pin"]`)?.focus();
        }
        return;
      }
      if (action === 'delete' && await uiConfirm(`确认删除「${item.title}」？${item.kind === 'file' ? '附件也会一并删除。' : ''}`)) {
        if (session !== state.session) return;
        button.disabled = true;
        const result = await api(`${endpoint}/${encodeURIComponent(item.id)}`, {method: 'DELETE'});
        if (session !== state.session) return;
        if (item.kind === 'file') notifyFilesChanged();
        await load(false, card);
        if (session !== state.session) return;
        if (result.file_cleanup_pending) message('收藏已删除，附件清理失败，请联系管理员');
      }
    } catch (error) { if (session === state.session) message(error.message); }
    finally { if (session === state.session) if (button) button.disabled = false; }
  });
})();
