(function () {
  'use strict';
  window.initSwaggerApiDocs = function (view) {
    const docsPath = location.pathname.replace(/\/myai\/manager\/?$/, '') + '/myai/manager/docs';
    const workbench = document.createElement('div');
    workbench.className = 'swagger-workbench';
    workbench.innerHTML = `<div class="api-docs-toolbar">
      <div class="api-docs-tabs data-management-tab-list" role="tablist" aria-label="文档手册">
        <button type="button" id="apiHelpTab" class="data-management-tab" data-api-tab="help" role="tab" aria-selected="false" aria-controls="apiHelpPanel"><span class="data-management-tab-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.7 9a2.4 2.4 0 1 1 4.1 1.7c-1.1 1-1.8 1.3-1.8 2.8M12 17h.01"/></svg></span><span class="data-management-tab-label" data-tab-label="帮助手册"><span>帮助手册</span></span></button>
        <button type="button" id="apiDocsTab" class="data-management-tab" data-api-tab="docs" role="tab" aria-selected="false" aria-controls="apiSwaggerPanel"><span class="data-management-tab-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 5h16v14H4zM8 9h8M8 13h5"/></svg></span><span class="data-management-tab-label" data-tab-label="接口文档"><span>接口文档</span></span></button>
        <button type="button" id="apiCustomTab" class="data-management-tab" data-api-tab="custom" role="tab" aria-selected="false" aria-controls="apiCustomPanel"><span class="data-management-tab-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 4h16v16H4zM8 8h8M8 12h8M8 16h4"/><path d="M16 15v6m-3-3h6"/></svg></span><span class="data-management-tab-label" data-tab-label="我的接口"><span>我的接口</span></span></button>
      </div>
      <div class="api-docs-actions" hidden>
        <button type="button" class="small-btn secondary api-docs-refresh" aria-label="刷新接口文档">刷新文档</button>
        <a class="small-btn secondary api-docs-open" href="${docsPath}" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3h7v7M21 3 10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/></svg>独立打开</a>
      </div>
    </div>
    <div id="apiSwaggerPanel" class="api-swagger-panel" role="tabpanel" aria-labelledby="apiDocsTab" hidden>
      <p class="api-docs-status" role="status">正在加载Swagger文档…</p>
      <iframe id="apiSwaggerFrame" aria-label="Swagger接口文档" referrerpolicy="same-origin"></iframe>
    </div>
    <section id="apiCustomPanel" class="api-custom-panel" role="tabpanel" aria-labelledby="apiCustomTab" hidden>
      <div class="api-custom-content">
        <div class="api-custom-documents">
          <div class="api-custom-documents-head"><div class="api-custom-combo-row"><div class="api-custom-list-scroll"><div class="api-custom-list" role="tablist" aria-label="我的接口文档"></div></div><button type="button" class="small-btn secondary api-custom-add" aria-label="上传Markdown文档" title="上传Markdown文档">+</button></div><span class="api-custom-message" role="status"></span><button type="button" class="small-btn secondary api-custom-edit" hidden>编辑</button><button type="button" class="small-btn primary api-custom-save" hidden>保存</button><button type="button" class="small-btn secondary api-custom-cancel" hidden>取消</button><input class="api-custom-upload" type="file" accept=".md,text/markdown" hidden></div>
        </div>
        <div class="api-custom-editor" hidden>
          <label>文档标题<input class="api-custom-title" type="text" maxlength="120" placeholder="例如：支付接口说明"></label>
          <label>Markdown内容<textarea class="api-custom-source" spellcheck="false" placeholder="# 接口说明\n\n在这里编写Markdown文档"></textarea></label>
        </div>
        <div id="apiCustomDocumentPanel" class="api-custom-reading">
          <nav class="api-custom-toc" aria-label="文档目录" hidden></nav>
          <article class="api-custom-preview chat-markdown" aria-live="polite"><p class="api-custom-empty">正在加载自定义接口文档…</p></article>
        </div>
      </div>
    </section>`;
    const panel = workbench.querySelector('#apiSwaggerPanel');
    const customPanel = workbench.querySelector('#apiCustomPanel');
    const frame = workbench.querySelector('iframe');
    const status = workbench.querySelector('.api-docs-status');
    const helpPanel = view.querySelector('#apiHelpPanel');
    const helpPicker = helpPanel.querySelector('.api-help-picker');
    const docsActions = workbench.querySelector('.api-docs-actions');
    helpPicker.hidden = true;
    docsActions.before(helpPicker);
    panel.before(helpPanel);
    (view.querySelector(':scope > .view-scroll') || view).appendChild(workbench);
    const shell = document.getElementById('shell');
    const customList = customPanel.querySelector('.api-custom-list');
    const customPreview = customPanel.querySelector('.api-custom-preview');
    const customReading = customPanel.querySelector('.api-custom-reading');
    const customToc = customPanel.querySelector('.api-custom-toc');
    const customEditor = customPanel.querySelector('.api-custom-editor');
    const customTitle = customPanel.querySelector('.api-custom-title');
    const customSource = customPanel.querySelector('.api-custom-source');
    const customMessage = customPanel.querySelector('.api-custom-message');
    const customEdit = customPanel.querySelector('.api-custom-edit');
    let customDocuments = [];
    let selectedCustomId = '';
    let selectedCustomDocument = null;

    function renderCustomMarkdown(content) {
      if (window.renderManagerMarkdown) return window.DOMPurify
        ? window.DOMPurify.sanitize(window.renderManagerMarkdown(content), {FORBID_TAGS: ['img', 'iframe', 'video', 'audio']})
        : window.renderManagerMarkdown(content);
      const escaped = String(content || '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
      return escaped.replace(/\n/g, '<br>');
    }
    function renderCustomToc() {
      const headings = [...customPreview.querySelectorAll('h1, h2, h3, h4, h5, h6')];
      customToc.replaceChildren();
      const roots = [];
      const stack = [];
      headings.forEach((heading, index) => {
        const id = `api-custom-heading-${index + 1}`;
        heading.id = id;
        const node = {heading, id, level: Number(heading.tagName.slice(1)), title: heading.textContent.trim() || `章节${index + 1}`, children: []};
        while (stack.length && stack[stack.length - 1].level >= node.level) stack.pop();
        if (stack.length) stack[stack.length - 1].children.push(node);
        else roots.push(node);
        stack.push(node);
      });
      function appendNode(node, parent) {
        const group = document.createElement('div');
        group.className = 'api-custom-toc-group';
        const row = document.createElement('div');
        row.className = 'api-custom-toc-row';
        row.dataset.level = String(node.level);
        let children;
        if (node.children.length) {
          const toggle = document.createElement('button');
          toggle.type = 'button';
          toggle.className = 'api-custom-toc-toggle';
          toggle.setAttribute('aria-expanded', 'true');
          toggle.setAttribute('aria-label', `折叠${node.title}`);
          toggle.onclick = () => {
            const expanded = toggle.getAttribute('aria-expanded') === 'true';
            toggle.setAttribute('aria-expanded', String(!expanded));
            toggle.setAttribute('aria-label', `${expanded ? '展开' : '折叠'}${node.title}`);
            children.hidden = expanded;
          };
          row.appendChild(toggle);
        } else {
          const marker = document.createElement('span');
          marker.className = 'api-custom-toc-marker';
          row.appendChild(marker);
        }
        const link = document.createElement('a');
        link.href = `#${node.id}`;
        link.textContent = node.title;
        link.onclick = event => {
          event.preventDefault();
          customToc.querySelectorAll('a[aria-current="location"]').forEach(item => item.removeAttribute('aria-current'));
          link.setAttribute('aria-current', 'location');
          node.heading.scrollIntoView({behavior: 'smooth', block: 'start'});
        };
        row.appendChild(link);
        group.appendChild(row);
        if (node.children.length) {
          children = document.createElement('div');
          children.className = 'api-custom-toc-children';
          node.children.forEach(child => appendNode(child, children));
          group.appendChild(children);
        }
        parent.appendChild(group);
      }
      roots.forEach(node => appendNode(node, customToc));
      customToc.hidden = headings.length === 0;
    }
    function setCustomMessage(message, error = false) {
      customMessage.textContent = message || '';
      customMessage.dataset.error = String(error);
    }
    function renderCustomList() {
      customList.replaceChildren(...customDocuments.map(item => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'api-custom-item';
        button.dataset.glassTabKey = String(item.id);
        button.setAttribute('role', 'tab');
        button.setAttribute('aria-selected', String(item.id === selectedCustomId));
        button.setAttribute('aria-controls', 'apiCustomDocumentPanel');
        button.textContent = item.title;
        button.onclick = () => openCustomDocument(item.id);
        const choice = document.createElement('div');
        choice.className = 'api-custom-choice';
        choice.setAttribute('role', 'presentation');
        choice.appendChild(button);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'api-custom-delete';
        remove.setAttribute('aria-label', `删除文档：${item.title}`);
        remove.title = '删除文档';
        remove.textContent = '×';
        remove.onclick = () => deleteCustomDocument(item.id);
        choice.appendChild(remove);
        return choice;
      }));
      if (!customDocuments.length) {
        const empty = document.createElement('p');
        empty.className = 'api-custom-list-empty';
        empty.textContent = '暂无文档';
        customList.appendChild(empty);
      }
    }
    function renderCustomEmptyState() {
      customReading.classList.add('is-empty');
      const message = document.createElement('p');
      message.className = 'api-custom-empty';
      message.textContent = '还没有自定义文档。可以上传Markdown文件，或新建空白文档。';
      const create = document.createElement('button');
      create.type = 'button';
      create.className = 'small-btn secondary api-custom-empty-create';
      create.textContent = '新建空白文档';
      create.onclick = () => beginCustomEdit();
      customPreview.replaceChildren(message, create);
    }
    async function loadCustomDocuments(selectId = selectedCustomId) {
      try {
        const result = await api('/myai/apijson/manager/api-documents/query', {method: 'POST', body: '{}'});
        customDocuments = result.documents || [];
        renderCustomList();
        const nextId = customDocuments.some(item => item.id === selectId) ? selectId : customDocuments[0]?.id;
        if (nextId) await openCustomDocument(nextId);
        else {
          selectedCustomId = '';
          customReading.hidden = false;
          customPreview.hidden = false;
          customToc.hidden = true;
          selectedCustomDocument = null;
          renderCustomEmptyState();
          customEdit.hidden = true;
          customPanel.querySelector('.api-custom-save').hidden = true;
          customPanel.querySelector('.api-custom-cancel').hidden = true;
        }
      } catch (error) {
        customPreview.textContent = error.message;
        setCustomMessage('读取文档失败', true);
      }
    }
    async function openCustomDocument(id) {
      try {
        const result = await api('/myai/apijson/manager/api-documents/' + encodeURIComponent(id));
        const document = result.document;
        selectedCustomId = id;
        selectedCustomDocument = document;
        customDocuments = customDocuments.map(item => item.id === id ? {...item, title: document.title} : item);
        renderCustomList();
        customTitle.value = document.title;
        customSource.value = document.content;
        customPreview.innerHTML = renderCustomMarkdown(document.content);
        customReading.hidden = false;
        customReading.classList.remove('is-empty');
        customPreview.hidden = false;
        renderCustomToc();
        customEditor.hidden = true;
        customEdit.hidden = false;
        customEdit.disabled = false;
        customPanel.querySelector('.api-custom-save').hidden = true;
        customPanel.querySelector('.api-custom-cancel').hidden = true;
        setCustomMessage('');
      } catch (error) {
        setCustomMessage(error.message, true);
      }
    }
    function beginCustomEdit(document = null) {
      customTitle.value = document?.title || '';
      customSource.value = document?.content || '';
      customEditor.hidden = false;
      customReading.hidden = true;
      customEdit.hidden = !document;
      customEdit.disabled = !!document;
      customPanel.querySelector('.api-custom-save').hidden = false;
      customPanel.querySelector('.api-custom-cancel').hidden = false;
      customTitle.focus();
      setCustomMessage(document ? '编辑中' : '新建文档');
    }
    async function saveCustomDocument() {
      const payload = {title: customTitle.value.trim(), content: customSource.value};
      const isNew = !selectedCustomId;
      const url = isNew ? '/myai/apijson/manager/api-documents' : '/myai/apijson/manager/api-documents/' + encodeURIComponent(selectedCustomId);
      try {
        const save = customPanel.querySelector('.api-custom-save');
        save.disabled = true;
        const result = await api(url, {method: isNew ? 'POST' : 'PUT', body: JSON.stringify(payload)});
        selectedCustomId = result.document.id;
        await loadCustomDocuments(selectedCustomId);
        setCustomMessage('已保存');
      } catch (error) {
        setCustomMessage(error.message, true);
      } finally {
        customPanel.querySelector('.api-custom-save').disabled = false;
      }
    }
    async function deleteCustomDocument(id) {
      const document = customDocuments.find(item => item.id === id);
      if (!document || !await uiConfirm(`确认删除文档“${document.title}”吗？该操作不可恢复。`)) return;
      try {
        await api('/myai/apijson/manager/api-documents/' + encodeURIComponent(id), {method: 'DELETE'});
        const nextId = id === selectedCustomId ? customDocuments.find(item => item.id !== id)?.id || '' : selectedCustomId;
        await loadCustomDocuments(nextId);
        setCustomMessage('文档已删除');
      } catch (error) {
        setCustomMessage('删除失败：' + error.message, true);
      }
    }
    async function uploadCustomDocument(file) {
      if (!file) return;
      const form = new FormData();
      form.append('file', file);
      try {
        setCustomMessage('正在上传…');
        const result = await api('/myai/apijson/manager/api-documents/upload', {method: 'POST', body: form,
          uploadProgress: {anchor: customPanel.querySelector('.api-custom-documents-head'), label: file.name}});
        await loadCustomDocuments(result.document.id);
        setCustomMessage('已导入Markdown');
      } catch (error) {
        setCustomMessage(error.message, true);
      }
    }
    customEdit.onclick = () => {
      if (selectedCustomDocument) beginCustomEdit(selectedCustomDocument);
    };
    customPanel.querySelector('.api-custom-save').onclick = saveCustomDocument;
    customPanel.querySelector('.api-custom-cancel').onclick = () => selectedCustomId ? openCustomDocument(selectedCustomId) : loadCustomDocuments();
    customPanel.querySelector('.api-custom-add').onclick = () => customPanel.querySelector('.api-custom-upload').click();
    customPanel.querySelector('.api-custom-upload').onchange = event => {
      uploadCustomDocument(event.target.files[0]);
      event.target.value = '';
    };

    function syncTheme() {
      const root = frame.contentDocument?.documentElement;
      if (!root) return;
      root.dataset.theme = shell?.dataset.theme || 'enterprise';
      const colors = frame.contentWindow.getComputedStyle(root);
      workbench.style.setProperty('--swagger-accent', colors.getPropertyValue('--api-accent'));
    }
    function loadDocs(force = false) {
      if (!view.classList.contains('active')) return;
      const theme = shell?.dataset.theme || 'enterprise';
      if (frame.getAttribute('src')) {
        syncTheme();
        if (!force) return;
        if (frame.contentWindow?.refreshSwaggerDocs) {
          frame.contentWindow.refreshSwaggerDocs();
          return;
        }
      }
      status.hidden = false;
      status.textContent = '正在加载Swagger文档…';
      frame.src = docsPath + '?' + new URLSearchParams({embedded: '1', theme, v: String(Date.now())});
    }
    frame.onload = () => {
      const loaded = frame.contentDocument?.getElementById('swagger-ui');
      status.hidden = !!loaded;
      if (loaded) {
        syncTheme();
      }
      if (!loaded) status.textContent = '接口文档无法加载，请确认登录状态后点击“刷新文档”。';
    };
    workbench.querySelector('.api-docs-refresh').onclick = () => loadDocs(true);
    const tabs = workbench.querySelectorAll('[data-api-tab]');
    tabs.forEach(button => {
      button.onclick = event => switchView('tools', true, event, button.dataset.apiTab);
    });
    window.selectManagerDocumentationTab = tab => {
      if (!managerCanAccessPermission(managerDocumentationPermission(tab))) return;
      const isDocs = tab === 'docs';
      helpPanel.hidden = tab !== 'help';
      helpPicker.hidden = helpPanel.hidden;
      panel.hidden = !isDocs;
      customPanel.hidden = tab !== 'custom';
      docsActions.hidden = !isDocs;
      tabs.forEach(button => {
        const active = button.dataset.apiTab === tab;
        button.classList.toggle('active', active);
        button.classList.toggle('is-active', active);
        button.setAttribute('aria-selected', String(active));
      });
      if (tab === 'help') loadManagerHelpDocuments();
      if (isDocs) requestAnimationFrame(() => { if (!panel.hidden) loadDocs(); });
      if (tab === 'custom') loadCustomDocuments();
    };
    new MutationObserver(syncTheme)
      .observe(shell, {attributes: true, attributeFilter: ['data-theme']});
  };
}());
