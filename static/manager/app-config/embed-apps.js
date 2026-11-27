(() => {
  const grid = document.querySelector('#view-app-config .app-config-card-grid');
  if (!grid) return;

  const style = document.createElement('link');
  style.rel = 'stylesheet';
  style.href = '/myai/manager/assets/manager/app-config/embed-apps.css?v=20261123-themed-select-01-shared-confirm-01';
  document.head.append(style);

  const card = document.createElement('article');
  card.className = 'template-card app-config-card embed-apps-card';
  card.dataset.appConfigCategory = 'app-config';
  card.dataset.noConfigRestore = 'true';
  card.innerHTML = `<h3>嵌入式应用</h3>
    <p class="hint">登记宿主来源及允许的数据库表和知识库。宿主服务端以应用凭据换取 iframe 地址。</p>
    <code class="embed-app-url">POST /myai/apijson/chat-embed/{app_id}/access</code>
    <p class="hint">短期票据有效期为 5 分钟。宿主只需将返回的地址用于 iframe。</p>
    <button class="small-btn embed-app-open" type="button" aria-haspopup="dialog">管理嵌入式应用</button>`;
  grid.append(card);
  decorateManagerAppConfigIcons();

  const dialog = document.createElement('dialog');
  dialog.className = 'query-prompts-dialog embed-app-dialog';
  dialog.setAttribute('aria-labelledby', 'embed-app-dialog-title');
  dialog.setAttribute('data-manager-select-dialog', '');
  const originField = `<label>
    <span class="embed-app-origin-caption">
      <span>宿主站点地址</span>
      <span class="embed-app-origin-hint">首次打开窗口时验证来源</span>
    </span>
    <input name="origin" required placeholder="https://host.example">
  </label>`;
  const defaultModeField = `<label>默认对话模式
    <select name="default_chat_mode">
      <option value="llm">直接对话</option>
      <option value="search">查询检索 · 关闭数据库</option>
      <option value="search_sql">查询检索 · 打开数据库</option>
    </select>
  </label>`;
  const scopeFields = `
    <fieldset><legend>允许查询的数据库表</legend>
      <label>业务数据源 <select name="sql_data_source_id"><option value="">仅知识库</option></select></label>
      <div class="scope-editor" data-scope="sql">
        <textarea name="sql_table_scope" hidden></textarea>
        <div class="scope-rows"></div>
        <button class="small-btn secondary scope-add" type="button">＋ 添加策略</button>
      </div>
    </fieldset>
    <fieldset><legend>允许检索的向量 collection</legend>
      <div class="scope-editor" data-scope="rag">
        <textarea name="rag_collection" hidden></textarea>
        <div class="rag-collection-summary"></div>
        <div class="rag-collection-picker">
          <button class="small-btn rag-collection-trigger scope-add" type="button" aria-expanded="false">＋ 选择collection</button>
          <div class="rag-collection-menu manager-scrollbars" hidden></div>
        </div>
      </div>
    </fieldset>`;
  dialog.innerHTML = `<div class="query-prompts-shell">
    <header class="query-prompts-header">
      <div>
        <span class="query-prompts-eyebrow">SYSTEM CONFIGURATION · EMBEDDED APPS</span>
        <h2 id="embed-app-dialog-title">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M9 13l-2 2 2 2m6-4 2 2-2 2"/></svg>
          <span>嵌入式应用</span>
        </h2>
        <p>为第三方应用设置站点地址和可检索的数据范围。</p>
      </div>
      <button class="query-prompts-close embed-app-close" type="button" aria-label="关闭嵌入式应用配置" autofocus>×</button>
    </header>
    <div class="embed-app-drawer-body">
    <form class="embed-app-create">
      <h3>新建应用</h3>
      <div class="embed-app-fields">
        <label>应用编号<input name="app_id" required maxlength="40" placeholder="例如 110017"></label>
        <label>应用名称<input name="name" required maxlength="100" placeholder="例如 业务门户"></label>
        ${originField}
        ${defaultModeField}
      </div>
      <div class="embed-app-scopes">
        ${scopeFields}
      </div>
      <div class="embed-app-actions"><span class="embed-app-status" role="status"></span><button class="small-btn" type="submit">创建应用</button></div>
    </form>
    <section class="embed-app-registered" aria-labelledby="embed-app-list-title">
      <h3 id="embed-app-list-title">已登记应用</h3>
      <div class="embed-app-list" aria-live="polite"></div>
    </section>
    </div>
  </div>`;
  const confirmLayer = document.createElement('dialog');
  confirmLayer.className = 'embed-app-confirm-layer';
  confirmLayer.setAttribute('aria-label', '删除应用确认');
  dialog.append(confirmLayer);
  document.getElementById('shell').append(dialog);

  const $ = (selector, root = dialog) => root.querySelector(selector);
  const closeDrawer = () => {
    dialog.querySelectorAll('.scope-editor').forEach(editor => editor._closeScope?.());
    closePromptConfigDialog(dialog);
  };
  $('.embed-app-close').onclick = closeDrawer;
  const isBackdrop = event => {
    if (event.target !== dialog) return false;
    const {left, right, top, bottom} = dialog.getBoundingClientRect();
    return event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom;
  };
  let backdropPressed = false;
  dialog.addEventListener('pointerdown', event => { backdropPressed = isBackdrop(event); });
  dialog.addEventListener('click', event => {
    const clickedBackdrop = backdropPressed && isBackdrop(event);
    backdropPressed = false;
    if (clickedBackdrop) closeDrawer();
  });
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    closeDrawer();
  });
  $('.embed-app-open', card).onclick = () => {
    dialog.showModal();
    loadApplications();
  };
  let pickerId = 0;
  function initScopes(form, app = {}) {
    const scopes = $('.embed-app-scopes', form);
    scopes.querySelectorAll('.scope-editor').forEach(editor => editor._disposeScope?.());
    scopes.innerHTML = scopeFields;
    const sql = $('[data-scope="sql"]', scopes), rag = $('[data-scope="rag"]', scopes);
    $('.rag-collection-menu', rag).id = `embed-app-collections-${++pickerId}`;
    const source = form.elements.sql_data_source_id;
    api('/myai/apijson/manager/connections/data-source/options', {method:'POST', body:JSON.stringify({purpose:'nl2sql'})}).then(data => {
      source.append(...data.items.map(item => new Option(item.name, item.id)));
      source.value = app.sql_data_source_id || '';
    }).catch(error => {source.options[0].textContent = error.message;});
    form.elements.sql_table_scope.value = (app.sql_table_scope || []).join('\n');
    form.elements.rag_collection.value = (app.rag_collection || []).join('\n');
    for (const editor of [sql, rag]) initManagerScopeEditor(editor, {onChange() {}, overlayRoot: dialog});
    (app.sql_table_scope || []).forEach(name => sql._addScope(name, false));
  }
  function scopeValues(field) {
    return field.value.split(/\r?\n/).map(name => name.trim()).filter(Boolean);
  }
  const settingsPayload = form => ({
    default_chat_mode: form.elements.default_chat_mode.value,
    sql_data_source_id: form.elements.sql_data_source_id.value || null,
    sql_table_scope: scopeValues(form.elements.sql_table_scope),
    rag_collection: scopeValues(form.elements.rag_collection),
  });
  const setStatus = (root, message, error = false) => {
    const status = $('.embed-app-status', root);
    status.textContent = message;
    status.classList.toggle('is-error', error);
  };
  const post = (path, options = {}) => api(path, options);
  function applicationEditor(app) {
    const editor = document.createElement('details');
    editor.className = 'embed-app-item';
    const summary = document.createElement('summary');
    summary.textContent = `${app.name} · ${app.app_id}${app.enabled ? '' : '（已停用）'}`;
    editor.append(summary);
    const form = document.createElement('form');
    form.className = 'embed-app-edit';
    const fields = document.createElement('div');
    fields.className = 'embed-app-fields';
    fields.innerHTML = `<label>应用名称<input name="name" required></label>${originField}${defaultModeField}`;
    $('[name="name"]', fields).value = app.name || '';
    $('[name="origin"]', fields).value = app.origin || '';
    $('[name="default_chat_mode"]', fields).value = app.default_chat_mode || 'llm';
    const appId = document.createElement('input');
    appId.type = 'hidden';
    appId.name = 'app_id';
    appId.value = app.app_id;
    const scopes = document.createElement('div');
    scopes.className = 'embed-app-scopes';
    const actions = document.createElement('div');
    actions.className = 'embed-app-actions';
    const status = document.createElement('span');
    status.className = 'embed-app-status';
    status.setAttribute('role', 'status');
    const enabledLabel = document.createElement('label');
    enabledLabel.className = 'embed-app-enabled';
    const enabled = document.createElement('input');
    enabled.type = 'checkbox';
    enabled.name = 'enabled';
    enabled.checked = app.enabled;
    enabledLabel.append(enabled, document.createTextNode('启用'));
    const save = document.createElement('button');
    save.type = 'submit';
    save.className = 'small-btn secondary';
    save.textContent = '保存应用设置';
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'small-btn secondary embed-app-remove';
    remove.textContent = '删除应用';
    const endpoint = `/myai/apijson/manager/chat-embed-apps/${encodeURIComponent(app.app_id)}`;
    remove.onclick = async () => {
      if (confirmLayer.open || !await showManagerModalInLayer(confirmLayer, uiConfirm,
        `删除应用 ${app.app_id}？该入口将停止访问，已有对话记录会保留，应用编号不可重用。`)) return;
      save.disabled = remove.disabled = true;
      try {
        await post(endpoint, {method: 'DELETE'});
        editor.querySelectorAll('.scope-editor').forEach(control => control._disposeScope?.());
        editor.remove();
        renderEmptyList();
      } catch (error) {
        setStatus(editor, error.message, true);
      } finally { save.disabled = remove.disabled = false; }
    };
    const issue = document.createElement('button'), revoke = document.createElement('button');
    const issued = document.createElement('input');
    issued.readOnly = true; issued.hidden = true; issued.setAttribute('aria-label', '本次签发的应用凭据');
    issue.type = revoke.type = 'button'; issue.className = revoke.className = 'small-btn secondary';
    issue.textContent = '签发／轮换凭据';
    revoke.textContent = '撤销凭据'; revoke.disabled = !app.credential_configured;
    async function changeCredential(action) {
      issue.disabled = revoke.disabled = true;
      issued.value = ''; issued.hidden = true;
      try {
        const result = await post(endpoint + '/credential', {method:'POST', body:JSON.stringify({action})});
        app.credential_configured = result.credential_configured;
        if (result.issued_credential) {
          issued.value = result.issued_credential; issued.hidden = false; issued.select();
        }
        setStatus(editor, action === 'issue' ? '已签发，请保存到宿主服务端。' : '已撤销');
      } catch (error) {
        setStatus(editor, error.message, true);
      } finally { issue.disabled = false; revoke.disabled = !app.credential_configured; }
    }
    issue.onclick = () => changeCredential('issue');
    revoke.onclick = () => changeCredential('revoke');
    actions.append(status, enabledLabel, issued, issue, revoke, remove, save);
    form.append(appId, fields, scopes, actions);
    editor.append(form);
    initScopes(form, app);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      save.disabled = remove.disabled = true;
      try {
        await post(endpoint, {
          method: 'PUT', body: JSON.stringify({app_id: app.app_id, name: form.elements.name.value.trim(),
            origin: form.elements.origin.value.trim(), ...settingsPayload(form),
            enabled: enabled.checked}),
        });
        summary.textContent = `${form.elements.name.value.trim()} · ${app.app_id}${enabled.checked ? '' : '（已停用）'}`;
        setStatus(editor, '已保存');
      } catch (error) {
        setStatus(editor, error.message, true);
      } finally { save.disabled = remove.disabled = false; }
    });
    return editor;
  }

  function renderEmptyList() {
    const list = $('.embed-app-list');
    if (list.children.length) return;
    const empty = document.createElement('p');
    empty.className = 'embed-app-empty';
    empty.textContent = '还没有应用。填写应用编号和应用名称即可新建。';
    list.append(empty);
  }

  async function loadApplications() {
    const list = $('.embed-app-list');
    if (list.hasAttribute('aria-busy')) return;
    const create = $('.embed-app-create button[type="submit"]');
    create.disabled = true;
    list.querySelectorAll('.scope-editor').forEach(editor => editor._disposeScope?.());
    list.textContent = '正在读取应用…';
    list.setAttribute('aria-busy', 'true');
    try {
      const data = await post('/myai/apijson/manager/chat-embed-apps/query', {method: 'POST', body: '{}'});
      list.replaceChildren(...(data.apps || []).map(applicationEditor));
      create.disabled = false;
      renderEmptyList();
    } catch (error) {
      list.textContent = `读取应用失败：${error.message}`;
    } finally { list.removeAttribute('aria-busy'); }
  }

  initScopes($('.embed-app-create'));
  $('.embed-app-create').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    setStatus(dialog, '正在创建…');
    try {
      const response = await post('/myai/apijson/manager/chat-embed-apps', {
        method: 'POST', body: JSON.stringify({app_id: form.elements.app_id.value.trim(),
          name: form.elements.name.value.trim(), origin: form.elements.origin.value.trim(),
          ...settingsPayload(form)}),
      });
      form.reset();
      initScopes(form);
      setStatus(dialog, '应用已创建');
      $('.embed-app-list > .embed-app-empty')?.remove();
      $('.embed-app-list').prepend(applicationEditor(response.app));
    } catch (error) {
      setStatus(dialog, error.message, true);
    } finally { button.disabled = false; }
  });
})();
