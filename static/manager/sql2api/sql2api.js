(function () {
  const root = document.getElementById('data-sql2api-panel');
  if (!root) return;
  const el = id => document.getElementById('s2a-' + id);
  let folders = [], revision = 0, current = null, busy = false, epoch = 0, account = '', username = '', isAdmin = false;
  let initialized = false;
  let sqlRenderTimer = null;
  const dirty = new Set();
  const escape = value => String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  function parameterNames(sql) {
    const tokens = sql.replace(/'(?:''|\\.|[^'\\])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|--[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\//g, token => {
      return token[0] === "'" ? [...token.matchAll(/\$\{([A-Za-z_][A-Za-z0-9_]*)\}/g)].map(parameter => '${' + parameter[1] + '}').join(' ') : ' ';
    });
    return [...new Set([...tokens.matchAll(/\$\{([A-Za-z_][A-Za-z0-9_]*)\}/g)].map(match => match[1]))];
  }
  function lines() {
    const sql = current?.sql || '';
    el('lines').textContent = sql.split('\n').map((_, i) => i + 1).join('\n');
    el('highlight').innerHTML = (window.managerSyntaxHighlight ? window.managerSyntaxHighlight(sql, 'sql') : escape(sql)) + '\n';
  }
  function renderSqlEditor() {
    const code = el('sql').parentElement;
    lines(); parameters(); outputs();
    code?.classList.remove('is-live-editing');
  }
  function flushSqlRender() {
    if (!sqlRenderTimer) return;
    clearTimeout(sqlRenderTimer);
    sqlRenderTimer = null;
    renderSqlEditor();
  }
  function scheduleSqlRender() {
    const code = el('sql').parentElement;
    code?.classList.add('is-live-editing');
    if (sqlRenderTimer) clearTimeout(sqlRenderTimer);
    sqlRenderTimer = setTimeout(() => {
      sqlRenderTimer = null;
      renderSqlEditor();
    }, 250);
  }
  const folderOf = item => folders.find(folder => folder.apis.includes(item));
  const canEdit = item => Boolean(item && (isAdmin || folderOf(item)?.owner === username));
  const creatorName = login => {
    const user = typeof managerDisplayUsers !== 'undefined' ? managerDisplayUsers.find(item => item.username === login) : null;
    const currentUser = typeof managerCurrentUser !== 'undefined' && managerCurrentUser?.username === login ? managerCurrentUser : null;
    return String(user?.full_name || currentUser?.full_name || '').trim() || login;
  };
  const fullPath = item => '/myai/apijson/sql2api/' + folderOf(item).prefix + '/' + item.path.replace(/^\/+/, '');
  function read() {
    if (!current) return;
    ['name', 'method', 'path', 'db', 'data_source_id', 'sql'].forEach(key => { current[key] = el(key).value; });
    el('path').title = fullPath(current);
  }
  function parameters() {
    const names = parameterNames(current?.sql || '');
    el('param-count').textContent = names.length;
    el('param-empty').classList.toggle('hidden', !!names.length);
    el('params').innerHTML = names.map(name => {
      const param = Object.hasOwn(current.params, name) ? current.params[name] : (current.params[name] = { description: '', value: '' });
      return `<article class="s2a-param"><div><strong>${escape(name)}</strong><small>绑定参数</small></div><label>参数描述<input data-param-name="${name}" data-param-field="description" aria-label="${name}参数描述" value="${escape(param.description)}" placeholder="参数含义"></label><label>试运行值<input data-param-name="${name}" data-param-field="value" aria-label="${name}试运行值" value="${escape(param.value)}" placeholder="文本或JSON标量"></label></article>`;
    }).join('');
  }
  function outputs() {
    el('outputs').innerHTML = (current?.outputs || []).map((column, index) => `<article class="s2a-output-sample"><strong>${escape(column.name)} <small>${escape(column.type)}</small></strong><input data-output-index="${index}" aria-label="${escape(column.name)}输出描述" value="${escape(column.description)}" placeholder="字段含义"></article>`).join('') || '<p class="s2a-note">暂无输出字段，请先试运行。</p>';
  }
  function tree() {
    const query = el('search').value.trim().toLowerCase();
    el('tree').innerHTML = folders.map((folder, fi) => {
      const folderMatches = `${folder.name} ${folder.prefix}`.toLowerCase().includes(query);
      const apis = folder.apis.map((item, ai) => ({ item, ai })).filter(({ item }) => !query || folderMatches || item.name.toLowerCase().includes(query));
      if (query && !folderMatches && !apis.length) return '';
      const editable = isAdmin || folder.owner === username;
      const deleteClass = editable ? '' : ' s2a-permission-disabled';
      const deletePermission = editable ? 'false' : 'true';
      return `<details open><summary><svg class="s2a-folder-icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M2.5 5.5a1.5 1.5 0 0 1 1.5-1.5h4l1.7 1.8h6.3A1.5 1.5 0 0 1 17.5 7v7.5a1.5 1.5 0 0 1-1.5 1.5H4a1.5 1.5 0 0 1-1.5-1.5z"/></svg><span title="${escape(folder.name)} /${escape(folder.prefix)}">${escape(folder.name)}<small>/${escape(folder.prefix)}${editable ? '' : ` · 创建者${escape(creatorName(folder.owner))}`}</small></span><button type="button" class="s2a-delete${deleteClass}" data-delete-folder="${fi}" aria-disabled="${deletePermission}" aria-label="删除目录${escape(folder.name)}">×</button></summary>${apis.map(({ item, ai }) => `<div class="s2a-api-row"><button type="button" data-folder="${fi}" data-api="${ai}" class="${item === current ? 'is-active' : ''}" aria-pressed="${item === current}" title="${escape(item.name)}"><span class="s2a-api-name">↳ ${escape(item.name)}</span><small>${item.published ? '已发布' : '草稿'}${dirty.has(item.id) ? ' · 未保存' : ''}</small></button><button type="button" class="s2a-delete${deleteClass}" data-delete-api="${ai}" data-folder="${fi}" aria-disabled="${deletePermission}" aria-label="删除接口${escape(item.name)}">×</button></div>`).join('')}${editable ? `<button type="button" class="s2a-new-api" data-new-api="${fi}">＋ 新建接口</button>` : ''}</details>`;
    }).join('') || '<p class="s2a-note">暂无接口，请点击 + 新建目录。</p>';
    el('count').textContent = folders.reduce((count, folder) => count + folder.apis.length, 0) + '个接口';
  }
  function controls() {
    const editable = canEdit(current);
    ['save', 'publish', 'unpublish'].forEach(key => {
      el(key).disabled = busy;
      el(key).classList.toggle('s2a-permission-disabled', Boolean(current && !editable));
      el(key).setAttribute('aria-disabled', String(Boolean(current && !editable)));
    });
    el('run').disabled = busy || !editable;
    el('issue-credential').hidden = !editable || !current?.published;
    el('revoke-credential').hidden = !editable || !current?.credential_configured;
    el('issue-credential').disabled = busy;
    el('revoke-credential').disabled = busy;
    ['add-folder', 'refresh', 'unpublish', 'folder-cancel', 'folder-submit'].forEach(key => { el(key).disabled = busy; });
    el('unpublish').classList.toggle('hidden', !current?.published);
    el('call').disabled = busy || !current?.published;
    ['folder-name', 'folder-prefix'].forEach(key => { el(key).disabled = busy; });
    ['name', 'method', 'path', 'db', 'data_source_id'].forEach(key => { el(key).disabled = busy || !editable; });
    ['sql', 'detect'].forEach(key => { el(key).disabled = busy || !current; });
    root.querySelectorAll('#s2a-params input').forEach(input => { input.disabled = busy || (!editable && input.dataset.paramField === 'description'); });
    root.querySelectorAll('#s2a-outputs input').forEach(input => { input.disabled = busy || !editable; });
  }
  function show(item) {
    if (sqlRenderTimer) clearTimeout(sqlRenderTimer);
    sqlRenderTimer = null;
    el('sql').parentElement?.classList.remove('is-live-editing');
    root.dispatchEvent(new Event('s2a-interface-change'));
    current = item;
    const editable = canEdit(current);
    const emptySelection = el('empty-selection');
    emptySelection.hidden = Boolean(current);
    emptySelection.textContent = folders.length
      ? '请选中接口，或在左侧目录点击“＋ 新建接口”后再进行操作。'
      : '请选中接口；没有目录时，点击左上角 + 新建目录，再在目录中新增接口后进行操作。';
    ['name', 'method', 'path', 'db', 'data_source_id'].forEach(key => { el(key).value = current?.[key] || (key === 'db' ? 'mysql' : key === 'method' ? 'POST' : ''); el(key).disabled = !editable; });
    el('sql').value = current?.sql || '';
    el('sql').disabled = !current;
    el('detect').disabled = !current;
    el('readonly').textContent = current && !editable ? `只读接口 · 可查看定义 · 创建者：${creatorName(folderOf(current).owner)}` : '';
    el('readonly').classList.toggle('hidden', !current || editable);
    el('prefix').textContent = current ? '/myai/apijson/sql2api/' + folderOf(current).prefix : '请选择或新建接口';
    el('dialect').textContent = 'MySQL · SQL';
    el('result').textContent = '填写参数后点击试运行，结果默认展示前50行。';
    lines(); parameters(); outputs(); tree(); controls();
  }
  el('empty-selection').addEventListener('click', () => {
    if (!current) uiAlert(el('empty-selection').textContent);
  });
  root.addEventListener('click', event => {
    if (current || !event.target.closest('.s2a-main,.s2a-parameters') || event.target.closest('#s2a-empty-selection')) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    uiAlert(el('empty-selection').textContent);
  }, true);
  function hydrate(data, savedId) {
    const selectedId = current?.id;
    const locals = new Map(folders.flatMap(folder => folder.apis).map(item => [item.id, item]));
    folders = data.folders; revision = data.revision;
    if (data.sources) {
      el('data_source_id').replaceChildren(new Option('请选择业务数据源', ''),
        ...data.sources.map(source => new Option(source.name, source.id)));
    }
    folders.forEach(folder => folder.apis.forEach((item, index) => {
      if (item.id !== savedId && dirty.has(item.id) && locals.has(item.id)) folder.apis[index] = { ...item, ...locals.get(item.id), published: item.published };
      const merged = folder.apis[index];
      merged.params = Object.assign(Object.create(null), merged.params);
      const previous = locals.get(item.id);
      Object.keys(merged.params).forEach(name => { if (previous && Object.hasOwn(previous.params, name)) merged.params[name].value = previous.params[name].value; });
    }));
    if (savedId) dirty.delete(savedId);
    show(folders.flatMap(folder => folder.apis).find(item => item.id === selectedId) || folders.flatMap(folder => folder.apis)[0] || null);
  }
  async function request(url, options) {
    const started = epoch;
    if (!account) throw new Error('请先登录');
    const data = await api(url, options);
    if (started !== epoch) { const error = new Error('账号已切换'); error.stale = true; throw error; }
    return data;
  }
  async function task(callback) {
    if (busy || !account) return;
    const started = epoch;
    busy = true; controls();
    try { await callback(); } catch (error) { if (started === epoch) { el('status').textContent = error.message; await uiAlert(error.message); } }
    finally { if (started === epoch) { busy = false; controls(); } }
  }
  async function change(action, payload = {}) {
    read();
    const data = await request('/myai/apijson/manager/sql2api/change', { method: 'POST', body: JSON.stringify({ action, revision, ...payload }) });
    hydrate(data, ['save', 'publish'].includes(action) ? payload.api_id : null);
    el('status').textContent = ({ save: '接口已保存', publish: '接口已发布', unpublish: '接口已下线' })[action] || '目录已更新';
    return data;
  }
  function identity() { return { folder_id: folderOf(current).id, api_id: current.id }; }
  el('tree').addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || busy) return;
    if (button.getAttribute('aria-disabled') === 'true') {
      const folder = folders[Number(button.dataset.folder ?? button.dataset.deleteFolder)];
      const item = button.dataset.deleteApi !== undefined ? folder.apis[Number(button.dataset.deleteApi)] : null;
      uiAlert(item ? `当前接口是${creatorName(folder.owner)}的，您暂时没有权限编辑` : `当前目录由${creatorName(folder.owner)}创建，您暂时没有权限编辑`);
      return;
    }
    if (button.dataset.deleteFolder !== undefined) event.preventDefault();
    task(async () => {
      if (button.dataset.deleteFolder !== undefined) {
        const folder = folders[Number(button.dataset.deleteFolder)];
        if (folder.apis.length) { await uiAlert('请先删除目录内的所有接口，再删除目录'); return; }
        if (await uiConfirm(`删除空目录“${folder.name}”？`)) await change('delete-folder', { folder_id: folder.id });
      } else if (button.dataset.deleteApi !== undefined) {
        const folder = folders[Number(button.dataset.folder)], item = folder.apis[Number(button.dataset.deleteApi)];
        if (item.published) { await uiAlert('请先下线接口，再删除'); return; }
        if (await uiConfirm(`删除接口“${item.name}”？`)) { await change('delete-api', { folder_id: folder.id, api_id: item.id }); dirty.delete(item.id); }
      } else if (button.dataset.newApi !== undefined) {
        const folder = folders[Number(button.dataset.newApi)], previous = new Set(folder.apis.map(item => item.id));
        await change('create-api', { folder_id: folder.id });
        show(folders.find(item => item.id === folder.id).apis.find(item => !previous.has(item.id))); el('name').focus();
      } else if (button.dataset.api !== undefined) { read(); show(folders[Number(button.dataset.folder)].apis[Number(button.dataset.api)]); }
    });
  });
  el('add-folder').addEventListener('click', () => {
    if (busy || !account) return;
    ['folder-name', 'folder-prefix', 'folder-name-error', 'folder-prefix-error', 'folder-error'].forEach(key => {
      if (key === 'folder-name' || key === 'folder-prefix') el(key).value = '';
      else el(key).textContent = '';
    });
    el('folder-route').textContent = '接口路径：/myai/apijson/sql2api/英文前缀/…';
    el('folder-dialog').showModal(); el('folder-name').focus();
  });
  el('folder-cancel').addEventListener('click', () => { if (!busy) el('folder-dialog').close(); });
  el('folder-dialog').addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  el('folder-prefix').addEventListener('input', () => {
    el('folder-route').textContent = '接口路径：/myai/apijson/sql2api/' + (el('folder-prefix').value.trim().toLowerCase() || '英文前缀') + '/…';
  });
  el('folder-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !account) return;
    const name = el('folder-name').value.trim(), prefix = el('folder-prefix').value.trim();
    el('folder-name-error').textContent = !name ? '请输入目录名称' : name.length > 80 ? '目录名称不能超过80个字符' : '';
    el('folder-prefix-error').textContent = /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(prefix) ? '' : '请以英文字母开头，仅使用字母、数字、下划线，最多64字符';
    el('folder-error').textContent = '';
    if (el('folder-name-error').textContent) { el('folder-name').focus(); return; }
    if (el('folder-prefix-error').textContent) { el('folder-prefix').focus(); return; }
    await task(async () => {
      try { await change('create-folder', { name, prefix }); el('folder-dialog').close(); }
      catch (error) {
        if (!error.stale) {
          el('folder-error').textContent = error.message;
          el('status').textContent = '目录创建失败';
      if (/路由前缀已存在/.test(error.message)) {
            const existing = folders.find(folder => folder.prefix.toLowerCase() === prefix.toLowerCase());
            el('search').value = prefix.toLowerCase();
            tree();
            if (existing) el('folder-error').textContent = `目录“${existing.name} /${existing.prefix}”已存在，已定位到左侧目录；点击取消后即可查看。`;
          }
        }
      }
    });
  });
  el('refresh').addEventListener('click', () => task(async () => {
    if (dirty.size && !await uiConfirm('刷新会丢弃未保存的编辑，是否继续？')) return;
    const data = await request('/myai/apijson/manager/sql2api/catalog', { method: 'POST', body: '{}' });
    dirty.clear(); hydrate(data); el('status').textContent = '目录已刷新';
  }));
  el('search').addEventListener('input', tree);
  ['name', 'method', 'path', 'db', 'data_source_id', 'sql'].forEach(key => el(key).addEventListener('input', () => {
    read(); dirty.add(current.id);
    if (key === 'sql') scheduleSqlRender();
    el('dialect').textContent = 'MySQL · SQL';
    el('status').textContent = '有未保存的修改';
    if (key === 'name') tree();
    if (key === 'sql') current.outputs = [];
  }));
  el('sql').addEventListener('scroll', () => { el('lines').scrollTop = el('sql').scrollTop; el('highlight').scrollTop = el('sql').scrollTop; el('highlight').scrollLeft = el('sql').scrollLeft; });
  const splitArea = el('split-area'), splitter = el('splitter');
  function resizeSplit(top) {
    const available = splitArea.clientHeight - splitter.offsetHeight;
    const minimum = Math.min(Math.max(145, available * .25), available - 100);
    const maximum = Math.max(minimum, Math.min(available * .75, available - 100));
    const height = Math.max(minimum, Math.min(maximum, top));
    splitArea.style.gridTemplateRows = `${height}px ${splitter.offsetHeight}px minmax(100px, 1fr)`;
    splitter.setAttribute('aria-valuenow', String(Math.round(height / available * 100)));
    return height;
  }
  splitter.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    const startY = event.clientY;
    const startHeight = splitArea.firstElementChild.getBoundingClientRect().height;
    splitter.setPointerCapture(event.pointerId);
    const move = moveEvent => resizeSplit(startHeight + moveEvent.clientY - startY);
    const end = endEvent => {
      splitter.removeEventListener('pointermove', move);
      splitter.removeEventListener('pointerup', end);
      splitter.removeEventListener('pointercancel', end);
      if (splitter.hasPointerCapture(endEvent.pointerId)) splitter.releasePointerCapture(endEvent.pointerId);
    };
    splitter.addEventListener('pointermove', move);
    splitter.addEventListener('pointerup', end);
    splitter.addEventListener('pointercancel', end);
  });
  splitter.addEventListener('keydown', event => {
    if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const available = splitArea.clientHeight - splitter.offsetHeight;
    const currentHeight = splitArea.firstElementChild.getBoundingClientRect().height;
    resizeSplit(event.key === 'Home' ? Math.max(145, available * .25) : event.key === 'End' ? Math.min(available * .75, available - 100) : currentHeight + (event.key === 'ArrowUp' ? -16 : 16));
  });
  el('sql').addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    event.preventDefault(); event.target.setRangeText('  ', event.target.selectionStart, event.target.selectionEnd, 'end'); event.target.dispatchEvent(new Event('input'));
  });
  el('detect').addEventListener('click', () => {
    read(); flushSqlRender();
    const count = parameterNames(current.sql).length;
    el('status').textContent = count ? `已识别${count}个入参` : '未发现可绑定的入参';
  });
  el('params').addEventListener('input', event => {
    const { paramName, paramField } = event.target.dataset;
    if (paramName && paramField) { current.params[paramName][paramField] = event.target.value; if (paramField === 'description') dirty.add(current.id); }
  });
  el('outputs').addEventListener('input', event => {
    if (event.target.dataset.outputIndex !== undefined) { current.outputs[Number(event.target.dataset.outputIndex)].description = event.target.value; dirty.add(current.id); }
  });
  ['save', 'publish', 'unpublish'].forEach(action => el(action).addEventListener('click', () => task(async () => {
    if (!current) return;
    flushSqlRender();
    if (!canEdit(current)) {
      await uiAlert(`当前接口是${creatorName(folderOf(current).owner)}的，您暂时没有权限编辑`);
      return;
    }
    read();
    if (action !== 'save' && !await uiConfirm(action === 'publish' ? `发布${current.method} ${fullPath(current)}？当前配置将保存并替换已发布版本。外部调用需要此接口的应用凭据。` : '确认下线接口？下线后将无法调用。')) return;
    await change(action, { ...identity(), definition: current });
  })));
  function renderResult(result) {
    const rows = result.rows.slice(0, 50);
    const notice = result.rows.length > 50 || result.has_more ? '<caption>默认展示前50行</caption>' : '';
    el('result').innerHTML = `<table>${notice}<thead><tr>${result.columns.map(column => `<th>${escape(column.name)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${result.columns.map(column => `<td>${escape(row[column.name] === null ? 'NULL' : row[column.name])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  }
  el('run').addEventListener('click', () => task(async () => {
    flushSqlRender();
    read();
    const values = Object.fromEntries(parameterNames(current.sql).map(name => {
      const value = current.params[name]?.value ?? '';
      try { const parsed = JSON.parse(value); return [name, parsed !== null && typeof parsed === 'object' ? value : parsed]; } catch (_) { return [name, value]; }
    }));
    const tested = current, signature = current.sql + '\n' + current.data_source_id;
    el('result').textContent = '正在试运行…';
    let result;
    try { result = await request('/myai/apijson/manager/sql2api/trial', { method: 'POST', body: JSON.stringify({ ...identity(), definition: current, values }) }); }
    catch (error) { if (!error.stale) el('result').textContent = '试运行失败：' + error.message; throw error; }
    if (current !== tested || current.sql + '\n' + current.data_source_id !== signature) return;
    if (canEdit(current)) { current.outputs = result.columns; dirty.add(current.id); outputs(); }
    renderResult(result);
    el('status').textContent = canEdit(current) ? '试运行成功，输出字段描述可编辑；请保存' : '只读试运行成功';
  }));
  el('issue-credential').addEventListener('click', () => task(async () => {
    if (current.credential_configured && !await uiConfirm('签发新凭据后，现有凭据立即失效。继续？')) return;
    const result = await change('issue-credential', identity());
    await uiPrompt('请复制应用凭据，此处仅显示一次。', result.issued_credential);
  }));
  el('revoke-credential').addEventListener('click', () => task(async () => {
    if (await uiConfirm('撤销后，持有当前应用凭据的调用方将失去访问权限。继续？')) {
      await change('revoke-credential', identity());
    }
  }));
  el('call').addEventListener('click', () => task(async () => {
    if (!current?.published) return;
    flushSqlRender();
    const published = current.published;
    const values = Object.create(null);
    const currentNames = parameterNames(current.sql);
    for (const name of Object.keys(published.params)) {
      let value = current.params[name]?.value ?? '';
      if (!currentNames.includes(name)) {
        value = await uiPrompt(`已发布版本需要入参${name}，请输入调用值`);
        if (typeof value !== 'string') return;
      }
      try { const parsed = JSON.parse(value); values[name] = parsed !== null && typeof parsed === 'object' ? value : parsed; } catch (_) { values[name] = value; }
    }
    const path = '/myai/apijson/sql2api/' + folderOf(current).prefix + published.path;
    const url = published.method === 'GET' ? path + '?' + new URLSearchParams(values) : path;
    const token = await uiPrompt('请输入此接口的应用凭据');
    if (typeof token !== 'string' || !token.trim()) return;
    const options = { method: published.method, headers: {'Authorization': 'Bearer ' + token.trim()} };
    if (published.method !== 'GET') options.body = JSON.stringify(values);
    el('result').textContent = '正在调用已发布接口…';
    let result;
    try { result = await request(url, options); }
    catch (error) { if (!error.stale) el('result').textContent = '调用失败：' + error.message; throw error; }
    renderResult(result); el('status').textContent = '已发布接口调用成功（使用上次发布配置）';
  }));
  root.querySelectorAll('[data-s2a-param]').forEach(button => button.addEventListener('click', () => {
    root.querySelectorAll('[data-s2a-param]').forEach(item => item.setAttribute('aria-selected', String(item === button)));
    el('input-panel').classList.toggle('hidden', button.dataset.s2aParam !== 'input');
    el('output-panel').classList.toggle('hidden', button.dataset.s2aParam !== 'output');
  }));
  window.addEventListener('beforeunload', event => { if (dirty.size) { event.preventDefault(); event.returnValue = ''; } });
  show(null);
  async function load() {
    if (!account || initialized || root.classList.contains('hidden') || busy) return;
    initialized = true;
    await task(async () => {
      try { hydrate(await request('/myai/apijson/manager/sql2api/catalog', { method: 'POST', body: '{}' })); el('status').textContent = '目录已加载'; }
      catch (error) { if (!error.stale) initialized = false; throw error; }
    });
  }
  new MutationObserver(load).observe(root, { attributes: true, attributeFilter: ['class'] });
  window.resetSql2ApiWorkspace = () => {
    if (el('folder-dialog').open) el('folder-dialog').close();
    epoch++; account = ''; username = ''; isAdmin = false; initialized = false; busy = false;
    folders = []; revision = 0; current = null; dirty.clear(); show(null);
    el('search').value = ''; el('status').textContent = '请先登录';
  };
  window.initSql2ApiWorkspace = user => {
    const next = user.username + ':' + Boolean(user.is_admin);
    if (account !== next) { window.resetSql2ApiWorkspace(); account = next; }
    username = user.username; isAdmin = Boolean(user.is_admin);
    load();
  };
  window.confirmSql2ApiLogout = async () => {
    if (busy) { await uiAlert('接口操作进行中，请完成后再退出'); return false; }
    return !dirty.size || await uiConfirm('退出会丢弃sql2api未保存的修改，是否继续？');
  };
  if (typeof managerCurrentUser !== 'undefined' && managerCurrentUser) window.initSql2ApiWorkspace(managerCurrentUser);
})();
