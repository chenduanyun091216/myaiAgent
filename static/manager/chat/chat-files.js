(function () {
  function install() {
    if (typeof managerChat === 'undefined' || typeof renderManagerChat !== 'function') {
      window.setTimeout(install, 25);
      return;
    }
    if (window.__jxaiChatFilesReady) return;
    window.__jxaiChatFilesReady = true;
    const previousFetch = window.fetch.bind(window);
    window.fetch = async (url, options = {}) => {
      const pending = managerChat.pendingFiles || [];
      if (String(url).includes('/myai/apijson/sessions/chat') && pending.length && options.body) {
        const payload = JSON.parse(options.body);
        const refs = await uploadChatAttachmentFiles(
          pending, document.getElementById('managerChatInput')?.parentElement, options.signal,
        );
        payload.attachments = refs.map(file => ({ file_id: file.file_id }));
        options = { ...options, body: JSON.stringify(payload) };
        const response = await previousFetch(url, options);
        if (response.ok) {
          managerChat.pendingFiles = [];
          document.querySelector('.manager-attachments')?.replaceChildren();
          const session = managerChatCurrent();
          const message = session?.messages?.slice().reverse().find(item => item.role === 'user');
          if (message) message.attachments = refs;
          renderManagerChat();
        }
        return response;
      }
      return previousFetch(url, options);
    };

    const baseRenderManagerChat = renderManagerChat;
    renderManagerChat = function () {
      baseRenderManagerChat();
      const session = managerChatCurrent();
      const messages = session?.messages || [];
      document.querySelectorAll('#managerChatMessages .chat-message').forEach((node, index) => {
        const attachments = Array.isArray(messages[index]?.attachments) ? messages[index].attachments : [];
        if (!attachments.length || messages[index]?.role !== 'user') return;
        const content = node.querySelector('.chat-message-content');
        if (!content || content.querySelector('.manager-history-attachments')) return;
        const panel = document.createElement('div');
        panel.className = 'manager-history-attachments';
        panel.innerHTML = attachments.map(file => `<a href="/myai/manager/files/${encodeURIComponent(file.file_id || '')}/preview" data-filename="${escapeHtml(file.filename || file.original_name || '附件')}" title="预览${escapeHtml(file.filename || file.original_name || '附件')}">📎 ${escapeHtml(file.filename || file.original_name || '预览文档')}</a>`).join('');
        content.appendChild(panel);
        const actions = content.querySelector('.chat-message-actions');
        if (actions) content.appendChild(actions);
      });
    };
  }
  install();
})();
