(() => {
  const grid = document.querySelector('#view-app-config .app-config-grid');
  if (!grid) return;

  const split = value => value.split(/[,，\n]/).map(item => item.trim()).filter(Boolean);
  const roles = {chat: 'Chat', agent: 'Agent', nl2sql: 'NL2SQL'};
  const purposes = {
    query: '查询', 'integration-read': '集成读取', 'integration-write': '集成写入',
    import: '导入', scheduler: '调度查询', 'scheduler-write': '调度写入', sql2api: 'SQL2API', agent: 'Agent', nl2sql: 'NL2SQL',
    vector: '知识库导入', 'workbench-write': '工作台写入', 'workflow-read': '工作流读取', 'workflow-write': '工作流写入',
  };
  const fields = {
    model: `
      <label>协议<select name="provider"><option value="deepseek">DeepSeek</option><option value="openai-compatible">OpenAI 兼容</option></select></label>
      <label>Base URL<input name="base_url" type="url" required placeholder="https://api.deepseek.com"></label>
      <label>模型 ID<input name="model" required maxlength="150"></label>
      <label>思考模式<select name="thinking"><option value="disabled">关闭</option><option value="low">低</option><option value="high">高</option><option value="max">最高</option></select></label>
      <label>原生文件扩展名<input name="files" placeholder="以逗号分隔，如 pdf, docx"></label>
      <div class="connection-controls"><label><input type="checkbox" name="vision">视觉输入</label><label><input type="checkbox" name="tools">工具调用</label></div>`,
    'data-source': `
      <label>MySQL 主机<input name="host" required maxlength="253"></label>
      <label>端口<input name="port" type="number" min="1" max="65535" value="3306" required></label>
      <label>业务库<input name="schema" required maxlength="64"></label>
      <label>数据库用户名<input name="username" required maxlength="128"></label>
      <label>允许的表<input name="tables" required placeholder="以逗号分隔"></label>
      <label>授权用户名<input name="users" placeholder="以逗号分隔"></label>
      <label>授权角色 ID<input name="roles" placeholder="以逗号分隔"></label>
      <fieldset><legend>允许的用途</legend><div class="connection-controls">
        ${Object.entries(purposes).map(([key, label]) => `<label><input name="purposes" type="checkbox" value="${key}">${label}</label>`).join('')}
      </div></fieldset>`,
  };

  function mount(kind, title) {
    const model = kind === 'model';
    const card = document.createElement('article');
    card.className = 'template-card app-config-card manager-connection-card';
    card.dataset.noConfigRestore = 'true';
    card.hidden = true;
    card.innerHTML = `
      <h3>${title}</h3>
      <div class="connection-controls"><label>连接<select data-item></select></label><button type="button" data-action="reload">刷新</button></div>
      <p class="hint" role="status" data-status>请选择连接。</p>
      <form hidden>
        <label>名称<input name="name" required maxlength="100"></label>
        ${fields[kind]}
        <label>${model ? 'API Key' : '数据库密码'}<input name="secret" type="password" autocomplete="new-password" placeholder="留空保留已保存凭据"></label>
        <label><input type="checkbox" name="enabled" checked>启用连接</label>
        <div class="connection-controls">
          <button type="submit">保存连接</button>
          <button type="button" data-action="clear">清除凭据并停用</button>
        </div>
        <div class="connection-controls" data-existing>
          ${model ? `<label>能力<select data-capability><option value="text">文本</option><option value="vision">视觉</option><option value="tools">工具调用</option></select></label>` : ''}
          <button type="button" data-action="test">测试已保存连接</button>
          <button type="button" data-action="references">查看引用</button>
          <button type="button" data-action="delete">删除已停用连接</button>
        </div>
        ${model ? `<div class="connection-controls" data-defaults>
          <label>用途<select data-role>${Object.entries(roles).map(([key, label]) => `<option value="${key}">${label}</option>`).join('')}</select></label>
          <button type="button" data-action="set-default">设为默认</button>
          <button type="button" data-action="clear-default">解除默认</button>
        </div>` : ''}
      </form>`;
    grid.append(card);
    const picker = card.querySelector('[data-item]');
    const status = card.querySelector('[data-status]');
    const form = card.querySelector('form');
    let data = {items: []};
    let busy = false;
    let loaded = false;

    function current() {
      return data.items.find(item => item.id === picker.value);
    }

    function render() {
      const item = current();
      form.reset();
      delete form.dataset.connectionDirty;
      form.hidden = !loaded || !picker.value;
      if (!item) {
        status.textContent = data.items.length ? '填写新连接的配置。' : '尚无连接，请填写配置并保存。';
      } else {
        for (const input of form.elements) {
          const value = item[input.name];
          if (input.name === 'purposes') input.checked = value.includes(input.value);
          else if (input.type === 'checkbox') input.checked = Boolean(value);
          else if (value !== undefined) input.value = Array.isArray(value) ? value.join(', ') : value;
        }
        const results = [['text', '文本'], ['vision', '视觉'], ['tools', '工具调用']]
          .filter(([key]) => item[key + '_verified']).map(([, label]) => label);
        const defaults = Object.entries(data.defaults || {}).filter(([, id]) => id === item.id)
          .map(([key]) => roles[key]);
        status.textContent = [
          item.enabled ? '已启用' : '已停用',
          item.credential_configured ? '已保存凭据' : '待填写凭据',
          results.length ? `已验证 ${results.join('、')}` : '',
          defaults.length ? `${defaults.join('、')}默认连接` : '',
        ].filter(Boolean).join(' · ');
      }
      for (const target of form.querySelectorAll('[data-existing], [data-defaults], [data-action="clear"]')) {
        target.hidden = !item;
      }
    }

    async function send(action, extra = {}) {
      if (busy) return;
      const before = picker.value;
      busy = true;
      card.setAttribute('aria-busy', 'true');
      const controls = [...card.querySelectorAll('button, input, select')];
      controls.forEach(control => { control.disabled = true; });
      status.textContent = action === 'test' ? '正在测试连接…' : '正在处理…';
      try {
        const item = current();
        const existingIds = new Set(data.items.map(item => item.id));
        const result = await api(`/myai/apijson/manager/connections/${kind}`, {
          method: 'POST',
          body: JSON.stringify({action, id: item?.id, version: item?.version, ...extra}),
        });
        if (action === 'references') {
          status.textContent = result.items.length
            ? result.items.map(item => [item.type, item.id, item.node].filter(Boolean).join(' ')).join('；')
            : '没有已保存的定义引用此连接。';
          return;
        }
        data = result;
        loaded = true;
        picker.replaceChildren(...data.items.map(item => new Option(item.name, item.id)), new Option('新增连接', 'new'));
        const created = action === 'save' && data.items.find(item => !existingIds.has(item.id));
        picker.value = created?.id || ([...picker.options].some(option => option.value === before)
          ? before : (data.items[0]?.id || 'new'));
        render();
        if (action === 'test') status.textContent = `测试通过。 ${status.textContent}`;
        if (action === 'save') status.textContent = `连接已保存。 ${status.textContent}`;
      } catch (error) {
        status.textContent = error.message;
        if (error.data?.references?.length) status.textContent += '。' +
          error.data.references.map(item => [item.type, item.id, item.node].filter(Boolean).join(' ')).join('；');
      } finally {
        busy = false;
        card.removeAttribute('aria-busy');
        controls.forEach(control => { control.disabled = false; });
        const secret = form.elements.namedItem('secret');
        if (action === 'save') secret.value = '';
      }
    }

    picker.addEventListener('change', render);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const values = new FormData(form);
      const get = name => values.get(name);
      const shared = {name: get('name'), secret: get('secret'), enabled: values.has('enabled')};
      const details = model ? {
        provider: get('provider'), base_url: get('base_url'), model: get('model'), thinking: get('thinking'),
        vision: values.has('vision'), tools: values.has('tools'), files: split(get('files')),
      } : {
        host: get('host'), port: Number(get('port')), schema: get('schema'), username: get('username'),
        tables: split(get('tables')), users: split(get('users')), roles: split(get('roles')),
        purposes: values.getAll('purposes'),
      };
      void send('save', {...shared, ...details});
    });
    card.addEventListener('click', async event => {
      const action = event.target.closest('button')?.dataset.action;
      if (action === 'references') void send('references');
      if (action === 'delete' && await uiConfirm('删除这条已停用的连接及其凭据？')) void send('delete');
      if (action === 'reload') void send('list');
      if (action === 'test') void send('test', {capability: form.querySelector('[data-capability]')?.value});
      if (action === 'set-default' || action === 'clear-default') {
        void send(action, {role: form.querySelector('[data-role]').value});
      }
      if (action === 'clear' && await uiConfirm('清除已保存的凭据，并停用此连接？')) {
        void send('save', {clear_credential: true});
      }
    });

    return function refresh() {
      card.hidden = !managerCurrentUser?.is_admin;
      if (!card.hidden) void send('list');
      else {
        loaded = false;
        data = {items: []};
        picker.replaceChildren();
        render();
      }
    };
  }

  const refresh = [mount('model', '模型配置'), mount('data-source', '数据源配置')];
  const previousLoad = loadAppConfig;
  loadAppConfig = async (...args) => {
    refresh.forEach(refreshCard => refreshCard());
    return previousLoad(...args);
  };
})();
