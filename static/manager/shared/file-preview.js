(() => {
  const office = new Set(['xls', 'xlsx', 'xlsm', 'doc', 'docx', 'ppt', 'pptx']);
  let dialog, body, sequence = 0, objectUrl = '', closeCallback = null, controller = null, closingTimer = null;
  const closeAnimationMs = 360;
  const extension = filename => String(filename || '').split('.').pop().toLowerCase();
  function kind(filename, mediaType = '') {
    const ext = extension(filename);
    mediaType = String(mediaType || '').toLowerCase();
    if (office.has(ext)) return 'office';
    if (['html', 'htm'].includes(ext) || mediaType.split(';', 1)[0].trim() === 'text/html') return 'html';
    if (['md', 'markdown'].includes(ext)) return 'markdown';
    if (ext === 'pdf') return 'pdf';
    if (['mp4', 'm4v', 'webm', 'ogv', 'mov'].includes(ext) || mediaType.startsWith('video/')) return 'video';
    if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'heic', 'heif'].includes(ext) || (mediaType.startsWith('image/') && ext !== 'svg')) return 'image';
    if (['mp3', 'wav', 'ogg'].includes(ext) || mediaType.startsWith('audio/')) return 'audio';
    return 'text';
  }
  function cleanup() {
    if (closingTimer !== null) clearTimeout(closingTimer);
    closingTimer = null;
    dialog?.classList.remove('is-opening', 'is-closing');
    if (dialog) delete dialog.dataset.closing;
    sequence++;
    controller?.abort(); controller = null;
    body?.replaceChildren();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = '';
    const callback = closeCallback; closeCallback = null; callback?.();
  }
  function finishClose() {
    if (closingTimer !== null) clearTimeout(closingTimer);
    closingTimer = null;
    if (dialog) {
      dialog.classList.remove('is-opening', 'is-closing');
      delete dialog.dataset.closing;
      if (dialog.open) dialog.close();
    }
    cleanup();
  }
  function close() {
    if (!dialog?.open) { cleanup(); return; }
    if (dialog.dataset.closing === 'true') return;
    dialog.classList.remove('is-opening');
    void dialog.offsetWidth;
    dialog.classList.add('is-closing');
    dialog.dataset.closing = 'true';
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) { dialog.close(); return; }
    closingTimer = setTimeout(() => { closingTimer = null; if (dialog?.open) dialog.close(); }, closeAnimationMs);
  }
  function modal(filename, downloadUrl, options) {
    finishClose();
    if (!dialog) {
      dialog = document.createElement('dialog');
      dialog.id = 'managerFilePreview'; dialog.className = 'manager-file-preview';
      dialog.setAttribute('aria-labelledby', 'managerFilePreviewTitle');
      const header = document.createElement('header'), title = document.createElement('h3'), button = document.createElement('button');
      title.id = 'managerFilePreviewTitle'; button.type = 'button'; button.textContent = '×'; button.setAttribute('aria-label', '关闭文件预览'); button.onclick = close;
      header.append(title, button);
      const officeHint = document.createElement('p'); officeHint.id = 'managerFilePreviewOfficeHint'; officeHint.className = 'manager-file-preview-office-hint';
      officeHint.textContent = '仅提供简单文本预览；详细内容请下载后用WPS打开。';
      body = document.createElement('div'); body.className = 'manager-file-preview-body';
      const download = document.createElement('a'); download.id = 'managerFilePreviewDownload'; download.textContent = '下载文件'; download.setAttribute('download', '');
      const actions = document.createElement('footer'); actions.className = 'manager-file-preview-actions';
      const openFile = document.createElement('button'); openFile.id = 'managerFilePreviewOpen'; openFile.type = 'button'; openFile.textContent = '打开文件';
      const status = document.createElement('span'); status.id = 'managerFilePreviewActionStatus'; status.className = 'manager-file-preview-error'; status.setAttribute('role', 'status');
      actions.append(download, openFile, status);
      dialog.append(header, officeHint, body, actions); document.body.append(dialog);
      dialog.addEventListener('close', () => { if (!dialog.open) cleanup(); });
      dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
      dialog.addEventListener('click', event => { if (event.target === dialog) { const rect = dialog.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) close(); } });
    }
    document.getElementById('managerFilePreviewTitle').textContent = filename || '文件预览';
    document.getElementById('managerFilePreviewOfficeHint').hidden = kind(filename, options.mediaType) !== 'office';
    document.getElementById('managerFilePreviewDownload').href = downloadUrl;
    const previewType = kind(filename, options.mediaType);
    const openFile = document.getElementById('managerFilePreviewOpen');
    const status = document.getElementById('managerFilePreviewActionStatus');
    openFile.hidden = previewType !== 'html' || !options.loadHtml;
    status.textContent = '';
    openFile.onclick = openFile.hidden ? null : async () => {
      const token = sequence;
      status.textContent = '';
      try { await openHtmlTab(options.loadHtml, filename); }
      catch (error) { if (token === sequence && dialog.open) status.textContent = error.message; }
    };
    dialog.dataset.previewType = previewType;
    dialog.dataset.pdfPreview = String(previewType === 'pdf');
    closeCallback = options.onClose || null;
    const theme = window.getComputedStyle?.(document.getElementById('shell') || document.body);
    if (theme) for (const name of ['panel', 'text', 'muted', 'line', 'brand']) {
      dialog.style.setProperty(`--file-preview-base-${name}`, theme.getPropertyValue(`--${name}`).trim());
    }
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) dialog.showModal();
    else {
      dialog.classList.add('is-opening');
      dialog.showModal();
      requestAnimationFrame(() => { if (dialog?.open && dialog.dataset.closing !== 'true') dialog.classList.remove('is-opening'); });
    }
    return ++sequence;
  }
  const unsupported = '不支持预览，请下载后用专业软件打开！';
  function message(text) { body.replaceChildren(); const notice = document.createElement('p'); notice.className = 'manager-file-preview-error'; notice.textContent = text; body.append(notice); }
  function frame(url, filename) { const node = document.createElement('iframe'); node.title = filename || 'PDF预览'; node.src = url; body.append(node); }
  async function pdfPreview(blob, filename, token) {
    const signature = await blob.slice(0, 5).text();
    if (token !== sequence || !dialog.open) return;
    if (signature !== '%PDF-') { message(unsupported); return; }
    body.replaceChildren(); if (!objectUrl) objectUrl = URL.createObjectURL(blob); frame(objectUrl, filename);
  }
  async function openHtmlTab(load, filename) {
    const tab = window.open('about:blank', '_blank');
    if (!tab) throw new Error('浏览器阻止了预览页签，请允许弹出窗口后重试。');
    tab.opener = null;
    const preview = tab.document;
    preview.title = filename || 'HTML预览';
    const viewport = preview.createElement('meta');
    viewport.name = 'viewport';
    viewport.content = 'width=device-width, initial-scale=1';
    preview.head.append(viewport);
    preview.body.textContent = '正在加载附件…';
    try {
      const {blob} = await load();
      if (tab.closed) return;
      const source = await blob.text();
      if (tab.closed) return;
      const node = preview.createElement('iframe');
      node.title = preview.title;
      node.style.cssText = 'position:fixed;inset:0;display:block;width:100%;height:100%;border:0';
      // Inline animations can run, but the attachment has its own opaque origin.
      node.setAttribute('sandbox', 'allow-scripts');
      const policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data: blob:; base-uri 'none'; form-action 'none'";
      const metadata = '<meta name="referrer" content="no-referrer"><meta http-equiv="Content-Security-Policy" content="' + policy + '">';
      node.srcdoc = '<!doctype html>' + metadata + source.replace(/^\s*<!doctype html\s*>/i, '');
      preview.body.replaceChildren(node);
    } catch (error) {
      if (!tab.closed) preview.body.textContent = error.message || '附件预览失败';
    }
  }
  async function loadContent(options, token) {
    message('正在加载预览…');
    const requestController = new AbortController(); controller = requestController;
    try {
      const isPdf = kind(options.filename, options.mediaType) === 'pdf';
      const url = new URL(isPdf && options.downloadUrl ? options.downloadUrl : options.previewUrl, location.href);
      if (!isPdf && url.pathname.startsWith('/myai/manager/files/')) {
        url.pathname = url.pathname.replace('/myai/manager/files/', '/myai/apijson/manager/files/');
      }
      if (isPdf && options.downloadUrl) url.searchParams.set('inline', '1');
      else if (isPdf && url.pathname.startsWith('/myai/manager/files/')) {
        url.pathname = url.pathname.replace('/myai/manager/files/', '/myai/apijson/files/').replace(/\/preview$/, '/download');
        url.searchParams.set('inline', '1');
      } else if (!isPdf) url.searchParams.set('content', 'json');
      const response = await fetch(url.href, {credentials: 'same-origin', signal: requestController.signal});
      if (token !== sequence || !dialog.open) return;
      if (response.status === 403 && window.showManagerPermissionToast) { window.showManagerPermissionToast('无权预览该文件。'); dialog.close(); return; }
      if (!response.ok) throw new Error(response.status === 401 ? '请重新登录后预览。' : response.status === 403 ? '无权预览该文件。' : response.status === 410 ? '文件已过期。' : unsupported);
      if (isPdf) { await pdfPreview(await response.blob(), options.filename, token); return; }
      const payload = await response.json();
      if (token !== sequence || !dialog.open) return;
      window.ManagerFileContent.renderPreview(body, payload);
    } catch (error) { if (error.name !== 'AbortError' && token === sequence && dialog.open) message(['请重新登录后预览。', '无权预览该文件。', '文件已过期。'].includes(error.message) ? error.message : unsupported); }
    finally { if (controller === requestController) controller = null; }
  }
  function media(type, url, filename) {
    const node = document.createElement(type === 'image' ? 'img' : type);
    if (type === 'image') node.alt = filename || '图片预览';
    else { node.controls = true; node.autoplay = true; node.playsInline = true; }
    node.src = url;
    node.onerror = () => { if (!node.isConnected) return; const notice = document.createElement('p'); notice.className = 'manager-file-preview-error'; notice.textContent = unsupported; body.replaceChildren(notice); };
    body.append(node);
  }
  function open(options) {
    const type = kind(options.filename, options.mediaType);
    const token = modal(options.filename, options.downloadUrl, options);
    if (['image', 'video', 'audio'].includes(type)) media(type, options.mediaUrl || options.previewUrl, options.filename);
    else return loadContent(options, token);
  }
  async function renderLocalContent(record, options, token) {
    const type = kind(options.filename, options.mediaType);
    objectUrl = URL.createObjectURL(record.blob);
    document.getElementById('managerFilePreviewDownload').href = objectUrl;
    if (['image', 'video', 'audio'].includes(type)) media(type, objectUrl, options.filename);
    else if (type === 'pdf') await pdfPreview(record.blob, options.filename, token);
    else if (record.previewData) window.ManagerFileContent.renderPreview(body, record.previewData);
    else if (type === 'office') message(record.previewText || unsupported);
    else {
      const ext = extension(options.filename);
      const language = type === 'markdown' ? 'markdown' : window.managerNormalizeLanguage?.(ext === 'hpp' ? 'cpp' : ext) || 'plaintext';
      try {
        const text = language !== 'plaintext' || ['txt', 'csv', 'log'].includes(ext) ? await record.blob.slice(0, 256 * 1024).text() : record.previewText || unsupported;
        if (token !== sequence || !dialog.open) return;
        if (text.includes('\u0000') || text === '该文件格式暂不支持在线预览，请下载查看') message(unsupported);
        else window.ManagerFileContent.render(body, text, language, record.blob.size > 256 * 1024);
      } catch (_) { if (token === sequence && dialog.open) message(unsupported); }
    }
  }
  async function openLocal(record, options) {
    const token = modal(options.filename, options.downloadUrl, options);
    return renderLocalContent(record, options, token);
  }
  async function openCached(load, options) {
    const token = modal(options.filename, options.downloadUrl, options);
    const loading = document.createElement('p'); loading.textContent = '正在加载附件…'; body.append(loading);
    try {
      const record = await load();
      if (token !== sequence || !dialog.open) return;
      body.replaceChildren();
      await renderLocalContent(record, options, token);
    } catch (error) {
      if (token !== sequence || !dialog.open) return;
      body.replaceChildren();
      const notice = document.createElement('p'); notice.className = 'manager-file-preview-error'; notice.textContent = error.message || '附件预览失败'; body.append(notice);
    }
  }
  // Existing preview links in chat, workflow and other Manager lists use the same entry point.
  document.addEventListener('click', event => {
    if (event.defaultPrevented || event.button) return;
    const link = event.target.closest('a[href]');
    if (!link || link.hasAttribute('download')) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || !/^\/myai\/manager\/files\/[^/]+\/preview$/.test(url.pathname)) return;
    event.preventDefault();
    const filename = link.dataset.filename || link.title.replace(/^预览\s*/, '') || link.textContent.replace(/^📎\s*/, '').trim();
    open({filename, previewUrl: url.href, downloadUrl: url.pathname.replace('/manager/files/', '/apijson/files/').replace(/\/preview$/, '/download')});
  });
  window.ManagerFilePreview = {open, openLocal, openCached, openHtmlTab, close, kind};
})();
