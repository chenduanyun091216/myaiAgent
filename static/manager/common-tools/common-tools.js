(() => {
  const state = { editors: new Map(), sqlResult: null };
  const $ct = id => document.getElementById(id);
  const html = value => String(value == null ? '' : value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const jsonText = value => JSON.stringify(value, null, 2);
  const parseJson = (value, message) => { try { return JSON.parse(value); } catch (_) { throw new Error(message); } };
  const formatAesOutput = value => {
    const text = String(value == null ? '' : value).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').trim();
    if (!text) return '';
    try { return jsonText(JSON.parse(text)); } catch (_) { return text; }
  };
  const request = async (url, options = {}) => {
    const isFormData = options.body instanceof FormData;
    const requestOptions = { credentials: 'same-origin', headers: isFormData ? (options.headers || {}) : { 'Content-Type': 'application/json', ...(options.headers || {}) }, ...options };
    if (!isFormData && requestOptions.body && typeof requestOptions.body === 'object') requestOptions.body = JSON.stringify(requestOptions.body);
    const response = await fetch(url, requestOptions);
    const data = await response.json().catch(() => ({}));
    return { response, data };
  };
  const call = async (url, options = {}) => {
    const result = await request(url, options);
    if (!result.response.ok) throw new Error(result.data.error || result.data.message || '请求失败');
    return result.data;
  };

  function highlightCode(source, language) {
    if (language === 'auto' && window.managerSyntaxHighlightAuto) return window.managerSyntaxHighlightAuto(source);
    if (window.managerSyntaxHighlight) return window.managerSyntaxHighlight(source, language).replace(/syntax-token-/g, 'common-tools-token-');
    return html(source);
  }

  function renderEditor(editor, immediate = false) {
    if (editor.language === 'sql' && !immediate) {
      editor.body.classList.add('is-live-editing');
      window.clearTimeout(editor.renderTimer);
      editor.renderTimer = window.setTimeout(() => renderEditor(editor, true), 250);
      return;
    }
    window.clearTimeout(editor.renderTimer);
    editor.renderTimer = null;
    editor.body.classList.remove('is-live-editing');
    const value = editor.textarea.value;
    editor.code.innerHTML = highlightCode(value, editor.language);
    editor.gutter.innerHTML = Array.from({ length: Math.max(1, value.split('\n').length) }, (_, index) => '<span>' + (index + 1) + '</span>').join('');
    editor.code.parentElement.scrollTop = editor.textarea.scrollTop;
    editor.code.parentElement.scrollLeft = editor.textarea.scrollLeft;
    editor.gutter.scrollTop = editor.textarea.scrollTop;
  }
  function replaceSelection(textarea, value) {
    const start = textarea.selectionStart, end = textarea.selectionEnd;
    textarea.value = textarea.value.slice(0, start) + value + textarea.value.slice(end);
    textarea.selectionStart = textarea.selectionEnd = start + value.length;
  }
  function indentSelection(editor, outdent) {
    const textarea = editor.textarea, value = textarea.value;
    const start = value.lastIndexOf('\n', textarea.selectionStart - 1) + 1;
    const endLine = value.indexOf('\n', textarea.selectionEnd);
    const end = endLine < 0 ? value.length : endLine;
    const lines = value.slice(start, end).split('\n');
    const changed = lines.map(line => outdent ? line.replace(/^ {1,4}/, '') : '    ' + line).join('\n');
    textarea.value = value.slice(0, start) + changed + value.slice(end);
    textarea.selectionStart = start;
    textarea.selectionEnd = start + changed.length;
    renderEditor(editor);
  }
  function editorKeydown(event, editor) {
    const textarea = editor.textarea;
    if (event.key === 'Enter' && (event.isComposing || event.keyCode === 229)) return;
    if (event.key === 'Enter' && event.repeat) { event.preventDefault(); return; }
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      if (editor.name === 'python') runPython();
      if (editor.name === 'sql') runSql(false);
      return;
    }
    if (event.key === 'Tab') { event.preventDefault(); if (textarea.selectionStart !== textarea.selectionEnd || textarea.value.slice(textarea.selectionStart, textarea.selectionEnd).includes('\n')) indentSelection(editor, event.shiftKey); else replaceSelection(textarea, event.shiftKey ? '' : '    '); renderEditor(editor); return; }
    if (event.key === 'Enter') {
      event.preventDefault();
      const before = textarea.value.slice(0, textarea.selectionStart);
      const line = before.slice(before.lastIndexOf('\n') + 1);
      let indent = (line.match(/^\s*/) || [''])[0];
      if ((editor.language === 'python' && /:\s*(?:#.*)?$/.test(line.trimEnd())) || /[({[]$/.test(line.trimEnd())) indent += '    ';
      replaceSelection(textarea, '\n' + indent); renderEditor(editor); return;
    }
    const pairs = { '(': ')', '[': ']', '{': '}', '"': '"', "'": "'" };
    if (!event.metaKey && !event.ctrlKey && !event.altKey && pairs[event.key] && textarea.selectionStart === textarea.selectionEnd) {
      event.preventDefault(); replaceSelection(textarea, event.key + pairs[event.key]); textarea.selectionStart -= 1; textarea.selectionEnd = textarea.selectionStart; renderEditor(editor); return;
    }
    if (!event.metaKey && !event.ctrlKey && !event.altKey && Object.values(pairs).includes(event.key) && textarea.value[textarea.selectionStart] === event.key && textarea.selectionStart === textarea.selectionEnd) {
      event.preventDefault(); textarea.selectionStart += 1; textarea.selectionEnd = textarea.selectionStart;
    }
  }
  function initEditor(node) {
    const textarea = node.querySelector('textarea'), code = node.querySelector('code'), gutter = node.querySelector('.common-tools-editor-gutter');
    if (!textarea || !code || !gutter) return;
    const editor = { name: node.dataset.editor, language: node.dataset.language, textarea, code, gutter, body: textarea.parentElement };
    state.editors.set(editor.name, editor);
    textarea.addEventListener('input', () => renderEditor(editor));
    textarea.addEventListener('scroll', () => { code.parentElement.scrollTop = textarea.scrollTop; code.parentElement.scrollLeft = textarea.scrollLeft; gutter.scrollTop = textarea.scrollTop; });
    textarea.addEventListener('keydown', event => editorKeydown(event, editor));
    renderEditor(editor, true);
  }
  function editorValue(name) { return state.editors.get(name)?.textarea.value || ''; }
  function setEditorValue(name, value) { const editor = state.editors.get(name); if (!editor) return; editor.textarea.value = value; renderEditor(editor); }

  function switchCommonTool(name) {
    window.recordManagerActivityView?.('common-tools');
    document.querySelectorAll('[data-common-tool-tab]').forEach(button => { const active = button.dataset.commonToolTab === name; button.classList.toggle('is-active', active); button.setAttribute('aria-selected', String(active)); });
    document.querySelectorAll('[data-common-tool-panel]').forEach(panel => panel.classList.toggle('is-active', panel.dataset.commonToolPanel === name));
  }
  function diffItems(a, b) {
    const n = a.length, m = b.length;
    const trace = [], v = new Map([[1, 0]]), max = n + m;
    let distance = 0;
    for (let d = 0; d <= max; d += 1) {
      trace.push(new Map(v));
      for (let k = -d; k <= d; k += 2) {
        let x = k === -d || (k !== d && (v.get(k - 1) ?? -1) < (v.get(k + 1) ?? -1)) ? (v.get(k + 1) || 0) : (v.get(k - 1) || 0) + 1;
        let y = x - k;
        while (x < n && y < m && a[x] === b[y]) { x += 1; y += 1; }
        v.set(k, x);
        if (x >= n && y >= m) { distance = d; return backtrackDiff(trace, distance, a, b); }
      }
    }
    return [];
  }
  function diffLines(left, right) { return diffItems(left.split('\n'), right.split('\n')); }
  function backtrackDiff(trace, distance, a, b) {
    let x = a.length, y = b.length;
    const edits = [];
    for (let d = distance; d >= 0; d -= 1) {
      const v = trace[d], k = x - y;
      const previousK = k === -d || (k !== d && (v.get(k - 1) ?? -1) < (v.get(k + 1) ?? -1)) ? k + 1 : k - 1;
      const previousX = v.get(previousK) || 0, previousY = previousX - previousK;
      while (x > previousX && y > previousY) { edits.push({ type: 'same', text: a[x - 1] }); x -= 1; y -= 1; }
      if (d > 0) {
        if (x === previousX) { edits.push({ type: 'add', text: b[y - 1] }); y -= 1; }
        else { edits.push({ type: 'remove', text: a[x - 1] }); x -= 1; }
      }
    }
    return edits.reverse();
  }
  function runTextCompare() {
    const left = $ct('commonToolsCompareLeft').value, right = $ct('commonToolsCompareRight').value;
    const language = window.managerDetectLanguage ? window.managerDetectLanguage([left, right]) : 'plaintext';
    const leftDiff = $ct('commonToolsCompareLeftDiff'), rightDiff = $ct('commonToolsCompareRightDiff');
    const leftLines = [], rightLines = [], leftNumbers = [], rightNumbers = [];
    let leftNumber = 1, rightNumber = 1;
    const line = content => '<span class="common-tools-diff-line">' + (content || '&nbsp;') + '</span>';
    const text = value => highlightCode(value || ' ', language);
    const changed = (value, kind) => '<span class="diff-' + kind + '">' + text(value) + '</span>';
    const missing = '<span class="diff-missing" aria-hidden="true"></span>';
    function pushLeft(content) {
      leftLines.push(content);
      leftNumbers.push(leftNumber++);
    }
    function pushRight(content) {
      rightLines.push(content);
      rightNumbers.push(rightNumber++);
    }
    function compareLine(before, after) {
      let beforeHtml = '', afterHtml = '';
      const edits = diffItems(Array.from(before), Array.from(after));
      for (let index = 0; index < edits.length;) {
        if (edits[index].type === 'same') {
          beforeHtml += text(edits[index].text); afterHtml += text(edits[index].text); index += 1; continue;
        }
        const changes = [];
        while (index < edits.length && edits[index].type !== 'same') changes.push(edits[index++]);
        const removed = changes.filter(edit => edit.type === 'remove').map(edit => edit.text).join('');
        const added = changes.filter(edit => edit.type === 'add').map(edit => edit.text).join('');
        beforeHtml += removed ? changed(removed, 'more') : missing;
        afterHtml += added ? changed(added, removed ? 'less' : 'more') : missing;
      }
      return [line(beforeHtml), line(afterHtml)];
    }
    const edits = diffLines(left, right);
    for (let index = 0; index < edits.length;) {
      if (edits[index].type === 'same') {
        const row = line(text(edits[index].text));
        pushLeft(row); pushRight(row);
        index += 1; continue;
      }
      const changes = [];
      while (index < edits.length && edits[index].type !== 'same') changes.push(edits[index++]);
      const removed = changes.filter(edit => edit.type === 'remove');
      const added = changes.filter(edit => edit.type === 'add');
      for (let row = 0; row < Math.max(removed.length, added.length); row += 1) {
        if (removed[row] && added[row]) {
          const pair = compareLine(removed[row].text, added[row].text);
          pushLeft(pair[0]); pushRight(pair[1]);
        } else if (removed[row]) {
          pushLeft(line(changed(removed[row].text, 'more')));
          rightLines.push(line(missing)); rightNumbers.push('');
        } else {
          leftLines.push(line(missing)); leftNumbers.push('');
          pushRight(line(changed(added[row].text, 'more')));
        }
      }
    }
    leftDiff.innerHTML = leftLines.join('');
    rightDiff.innerHTML = rightLines.join('');
    $ct('commonToolsCompareLeftGutter').innerHTML = leftNumbers.map(number => '<span>' + number + '</span>').join('');
    $ct('commonToolsCompareRightGutter').innerHTML = rightNumbers.map(number => '<span>' + number + '</span>').join('');
    ['commonToolsCompareLeft', 'commonToolsCompareRight'].forEach(id => {
      const textarea = $ct(id), overlay = $ct(id + 'Diff'), gutter = $ct(id + 'Gutter');
      overlay.scrollTop = textarea.scrollTop;
      overlay.scrollLeft = textarea.scrollLeft;
      gutter.scrollTop = textarea.scrollTop;
      const lineHeight = parseFloat(getComputedStyle(textarea).lineHeight) || 20;
      const originalLineCount = textarea.value.split('\n').length;
      const extraRows = Math.max(0, leftLines.length - originalLineCount);
      textarea.style.setProperty('padding-bottom', `calc(12px + ${extraRows * lineHeight}px)`, 'important');
    });
  }
  function renderPythonResult(result) {
    const node = $ct('commonToolsPythonResult');
    node.querySelectorAll('a[data-generated-url]').forEach(link => URL.revokeObjectURL(link.dataset.generatedUrl));
    const stdout = String(result.stdout || ''), returned = result.output == null ? '' : jsonText(result.output), text = stdout || returned || '执行完成';
    node.replaceChildren(document.createTextNode(text));
    if (!(result.files || []).length) return;
    const links = document.createElement('div'); links.className = 'common-tools-generated-files';
    links.appendChild(document.createTextNode('生成文件：'));
    result.files.forEach(file => { const link = document.createElement('a'); link.className = 'common-tools-download-link'; const bytes = Uint8Array.from(atob(file.content_base64 || ''), character => character.charCodeAt(0)); link.href = URL.createObjectURL(new Blob([bytes], {type: file.media_type || 'application/octet-stream'})); link.dataset.generatedUrl = link.href; link.download = file.filename || 'download'; link.textContent = file.filename; links.appendChild(document.createTextNode(' ')); links.appendChild(link); });
    node.appendChild(links);
  }
  function enhanceAutoEditor(id) {
    const textarea = $ct(id);
    if (!textarea || state.editors.has(id)) return;
    const field = textarea.parentElement;
    const wrapper = document.createElement('div'); wrapper.className = 'common-tools-code-editor common-tools-auto-code-editor';
    const bar = document.createElement('div'); bar.className = 'common-tools-editor-bar';
    const title = document.createElement('span'); title.textContent = id === 'commonToolsAesInput' ? '输入（加密为明文，解密为Base64）' : '输出';
    const status = document.createElement('span'); status.className = 'common-tools-editor-status'; status.textContent = '自动识别JSON / Python / SQL';
    bar.append(title, status);
    const body = document.createElement('div'); body.className = 'common-tools-editor-body';
    const gutter = document.createElement('div'); gutter.className = 'common-tools-editor-gutter'; gutter.setAttribute('aria-hidden', 'true');
    const pre = document.createElement('pre'); pre.className = 'common-tools-editor-highlight'; pre.setAttribute('aria-hidden', 'true');
    const code = document.createElement('code'); pre.appendChild(code); field.insertBefore(wrapper, textarea); wrapper.append(bar, body); body.append(gutter, pre, textarea);
    const editor = {name: id, language: 'auto', textarea, code, gutter, body: textarea.parentElement}; state.editors.set(id, editor);
    textarea.addEventListener('input', () => renderEditor(editor));
    textarea.addEventListener('scroll', () => { pre.scrollTop = textarea.scrollTop; pre.scrollLeft = textarea.scrollLeft; gutter.scrollTop = textarea.scrollTop; });
    renderEditor(editor);
  }
  async function runPython() {
    const resultNode = $ct('commonToolsPythonResult');
    resultNode.textContent = '正在执行Python…';
    try {
      const input = parseJson(editorValue('python-input') || '{}', 'Python入参不是有效JSON');
      renderPythonResult(await call('/myai/apijson/manager/common-tools/python/run', { method: 'POST', body: {code: editorValue('python'), input} }));
    } catch (error) { resultNode.textContent = error.message; }
  }
  function placePythonRunButton() {
    const actions = $ct('commonToolsRunPython')?.closest('.view-actions'), editor = typeof document.querySelector === 'function' ? document.querySelector('.common-tools-python-editor') : null, editorBar = editor?.querySelector('.common-tools-editor-bar');
    if (actions && editorBar && actions.parentElement !== editorBar) editorBar.appendChild(actions);
  }
  function transformJson(compact) {
    try { const value = parseJson(editorValue('json-input'), '输入不是有效JSON'); setEditorValue('json-output', compact ? JSON.stringify(value) : jsonText(value)); }
    catch (error) { setEditorValue('json-output', error.message); }
  }
  async function copyText(value, button) {
    if (!button) return;
    const originalText = button.textContent;
    const originalLabel = button.getAttribute('aria-label');
    try {
      await copyManagerText(value);
      button.textContent = '已复制';
      if (originalLabel) button.setAttribute('aria-label', originalLabel.replace(/^复制/, '已复制'));
    } catch (_) {
      button.textContent = '复制失败';
      if (originalLabel) button.setAttribute('aria-label', originalLabel + '失败');
    }
    setTimeout(() => { button.textContent = originalText; if (originalLabel) button.setAttribute('aria-label', originalLabel); }, 1200);
  }
  function copyJsonOutput() { const value = editorValue('json-output'); if (value) return copyText(value, $ct('commonToolsJsonCopy')); }
  async function runAes() {
    try {
      const result = await call('/myai/apijson/manager/common-tools/crypto/aes', { method: 'POST', body: JSON.stringify({ operation: $ct('commonToolsAesOperation').value, mode: $ct('commonToolsAesMode').value, key_encoding: $ct('commonToolsAesKeyEncoding').value, key: $ct('commonToolsAesKey').value, data: $ct('commonToolsAesInput').value }) });
      $ct('commonToolsAesOutput').value = formatAesOutput(result.output);
      const outputEditor = state.editors.get('commonToolsAesOutput'); if (outputEditor) renderEditor(outputEditor);
      return result.output;
    } catch (error) {
      $ct('commonToolsAesOutput').value = error.message;
      const outputEditor = state.editors.get('commonToolsAesOutput'); if (outputEditor) renderEditor(outputEditor);
    }
  }
  async function formatSql() {
    const button = $ct('commonToolsFormatSql');
    const status = document.querySelector('[data-editor="sql"] .common-tools-editor-status');
    const defaultStatus = '支持高亮、缩进、格式化与 ⌘/Ctrl + Enter';
    button.disabled = true;
    if (status) status.textContent = '格式化中…';
    try {
      const result = await call('/myai/apijson/manager/common-tools/database/format', {
        method: 'POST',
        body: JSON.stringify({ database: 'mysql', sql: editorValue('sql') }),
      });
      setEditorValue('sql', result.sql);
      if (status) status.textContent = '已使用数据库方言格式化';
    } catch (error) {
      if (status) status.textContent = error.message || defaultStatus;
    } finally {
      button.disabled = false;
    }
  }
  function renderSqlPage() {
    const node = $ct('commonToolsSqlResult');
    const result = state.sqlResult;
    if (!node || !result) return;
    const compareValues = (left, right) => {
      if (left == null) return right == null ? 0 : 1;
      if (right == null) return -1;
      const leftNumber = typeof left === 'number' ? left : String(left).trim() !== '' ? Number(left) : NaN;
      const rightNumber = typeof right === 'number' ? right : String(right).trim() !== '' ? Number(right) : NaN;
      if (Number.isFinite(leftNumber) && Number.isFinite(rightNumber)) return leftNumber - rightNumber;
      return String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' });
    };
    const sortedRows = result.sortColumn == null ? result.rows : result.rows.map((row, index) => ({ row, index })).sort((a, b) => {
      const order = compareValues(a.row[result.sortColumn], b.row[result.sortColumn]) * result.sortDirection;
      return order || a.index - b.index;
    }).map(item => item.row);
    const head = result.columns.map(column => {
      const direction = result.sortColumn === column ? (result.sortDirection === 1 ? ' ▲' : ' ▼') : ' ↕';
      const sort = result.sortColumn === column ? (result.sortDirection === 1 ? 'ascending' : 'descending') : 'none';
      return '<th aria-sort="' + sort + '"><button type="button" class="common-tools-sql-sort" data-sql-sort="' + html(column) + '" aria-label="按' + html(column) + '排序">' + html(column) + direction + '</button></th>';
    }).join('');
    const body = sortedRows.length ? sortedRows.map(row => '<tr>' + result.columns.map(column => '<td>' + html(row[column] == null ? '' : row[column]) + '</td>').join('') + '</tr>').join('') : '<tr><td colspan="' + result.columns.length + '" class="common-tools-empty">暂无数据</td></tr>';
    const loadMore = result.hasMore ? '<div class="common-tools-sql-load-more-wrap"><button type="button" class="small-btn secondary common-tools-sql-load-more" data-sql-load-more' + (result.loadingMore ? ' disabled' : '') + '>' + (result.loadingMore ? '加载中…' : result.error ? '重试加载50条' : '继续加载50条') + '</button></div>' : '';
    const loadError = result.error ? '<div class="common-tools-sql-load-error">' + html(result.error) + '</div>' : '';
    node.innerHTML = '<div class="common-tools-sql-meta">已加载' + result.rows.length + '行，耗时' + result.durationMs + ' ms</div><div class="common-tools-table-list-wrap"><table><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table>' + loadMore + loadError + '</div>';
    node.querySelectorAll('[data-sql-sort]').forEach(button => button.addEventListener('click', () => {
      const column = button.dataset.sqlSort;
      result.sortDirection = result.sortColumn === column ? -result.sortDirection : 1;
      result.sortColumn = column;
      renderSqlPage();
    }));
    node.querySelector('[data-sql-load-more]')?.addEventListener('click', () => runSql(false, result.sql, result.page + 1, result.database));
  }
  function renderSqlResult(result, sql, database, page) {
    const node = $ct('commonToolsSqlResult');
    const rows = Array.isArray(result.rows) ? result.rows : [];
    const columns = Array.isArray(result.columns) ? result.columns : [];
    if (!columns.length) { node.textContent = '执行成功：影响' + (result.affected_rows || 0) + '行，耗时' + (result.duration_ms || 0) + ' ms' + (result.cache_warning ? '\n' + result.cache_warning : ''); return; }
    if (page > 1 && state.sqlResult?.sql === sql && state.sqlResult.database === database) {
      state.sqlResult.rows.push(...rows);
      state.sqlResult.page = page;
      state.sqlResult.hasMore = Boolean(result.has_more);
      state.sqlResult.durationMs = result.duration_ms || 0;
      state.sqlResult.error = '';
      state.sqlResult.loadingMore = false;
    } else {
      state.sqlResult = { rows, columns, durationMs: result.duration_ms || 0, page, hasMore: Boolean(result.has_more), sql, database, sortColumn: null, sortDirection: 1, error: '' };
    }
    renderSqlPage();
    if (page === 1) window.ManagerActionFeedback?.results(node.querySelector('.common-tools-table-list-wrap'));
  }
  function sqlForExecution(textarea) {
    if (textarea.selectionStart !== textarea.selectionEnd) {
      const selected = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd).trim();
      if (selected) return selected;
    }
    return textarea.value.trim();
  }
  async function runSql(confirmWrite, selectedSql, page = 1, sourceOverride, sourceVersion) {
    const node = $ct('commonToolsSqlResult');
    const loadingMore = page > 1 && state.sqlResult?.sql === selectedSql;
    if (loadingMore) {
      state.sqlResult.error = '';
      state.sqlResult.loadingMore = true;
      const button = node.querySelector('[data-sql-load-more]');
      if (button) { button.disabled = true; button.textContent = '加载中…'; }
    } else node.textContent = '执行中…';
    try {
      const sql = selectedSql === undefined ? sqlForExecution(state.editors.get('sql').textarea) : selectedSql;
      const database = sourceOverride || $ct('commonToolsDatabase').value;
      if (!database) throw new Error('请选择已授权的业务数据源');
      const payload = { data_source_id: database, data_source_version: sourceVersion, sql, confirm_write: Boolean(confirmWrite), page };
      const first = await request('/myai/apijson/manager/common-tools/r/01', { method: 'POST', body: JSON.stringify(payload) });
      if (first.response.status === 409 && first.data.requires_confirmation) { if (!await uiConfirm((/^(delete|truncate|drop|alter)$/i.test(first.data.statement_type) ? '危险操作：可能永久删除数据或数据库对象，无法通过界面撤销。\n' : '') + '检测到' + first.data.statement_type.toUpperCase() + '写操作，将修改数据库。\n\n' + first.data.sql + '\n\n确认继续执行？')) { node.textContent = '已取消写操作。'; return; } return runSql(true, sql, page, database, first.data.data_source_version); }
      if (!first.response.ok) throw new Error(first.data.error || '数据库操作失败');
      if ($ct('commonToolsDatabase').value === database) renderSqlResult(first.data, sql, database, page);
    } catch (error) {
      if (loadingMore && state.sqlResult) { state.sqlResult.loadingMore = false; state.sqlResult.error = error.message; renderSqlPage(); }
      else node.textContent = error.message;
    }
  }
  async function loadCommonTools() { switchCommonTool('aes'); placePythonRunButton(); if (!state.editors.size) document.querySelectorAll('.common-tools-code-editor').forEach(initEditor); }
  window.loadCommonTools = loadCommonTools;
  window.loadCommonToolsSources = async () => {
    const select = $ct('commonToolsDatabase');
    if (!select) return;
    const sequence = state.sourcesSequence = (state.sourcesSequence || 0) + 1;
    const previous = select.value;
    select.replaceChildren(new Option('正在加载业务数据源', ''));
    try {
      const results = await Promise.all(['query', 'workbench-write'].map(purpose =>
        call('/myai/apijson/manager/connections/data-source/options', {method: 'POST', body: {purpose}})
      ));
      if (sequence !== state.sourcesSequence) return;
      const items = new Map(results.flatMap(result => result.items.map(item => [item.id, item.name])));
      select.replaceChildren(new Option('请选择业务数据源', ''), ...Array.from(items, ([id, name]) => new Option(name, id)));
      select.value = items.has(previous) ? previous : '';
      if (!select.value) state.sqlResult = null;
    } catch (error) {
      if (sequence === state.sourcesSequence) select.options[0].textContent = error.message;
    }
  };
  $ct('commonToolsDatabase')?.addEventListener('change', () => {
    state.sqlResult = null;
    $ct('commonToolsSqlResult').textContent = '等待执行…';
  });
  window.switchCommonTool = switchCommonTool;
  const aesKeyInput = $ct('commonToolsAesKey');
  enhanceAutoEditor('commonToolsAesInput');
  enhanceAutoEditor('commonToolsAesOutput');
  document.querySelectorAll('.common-tools-code-editor').forEach(initEditor);
  placePythonRunButton();
  document.querySelectorAll('[data-common-tool-tab]').forEach(button => button.addEventListener('click', () => switchCommonTool(button.dataset.commonToolTab)));
  $ct('commonToolsRunPython')?.addEventListener('click', runPython);
  $ct('commonToolsJsonFormat')?.addEventListener('click', () => transformJson(false));
  $ct('commonToolsJsonMinify')?.addEventListener('click', () => transformJson(true));
  $ct('commonToolsJsonCopy')?.addEventListener('click', copyJsonOutput);
  $ct('commonToolsCompareLeftCopy')?.addEventListener('click', () => copyText($ct('commonToolsCompareLeft').value, $ct('commonToolsCompareLeftCopy')));
  $ct('commonToolsCompareRightCopy')?.addEventListener('click', () => copyText($ct('commonToolsCompareRight').value, $ct('commonToolsCompareRightCopy')));
  $ct('commonToolsAesRun')?.addEventListener('click', runAes);
  let syncingCompareScroll = false;
  ['commonToolsCompareLeft', 'commonToolsCompareRight'].forEach(id => {
    const textarea = $ct(id), overlay = $ct(id + 'Diff'), gutter = $ct(id + 'Gutter');
    textarea?.addEventListener('input', runTextCompare);
    textarea?.addEventListener('scroll', () => {
      overlay.scrollTop = textarea.scrollTop; overlay.scrollLeft = textarea.scrollLeft; gutter.scrollTop = textarea.scrollTop;
      if (syncingCompareScroll) return;
      syncingCompareScroll = true;
      const other = $ct(id === 'commonToolsCompareLeft' ? 'commonToolsCompareRight' : 'commonToolsCompareLeft');
      other.scrollTop = textarea.scrollTop;
      syncingCompareScroll = false;
    });
  });
  if ($ct('commonToolsCompareLeft')) runTextCompare();
  $ct('commonToolsFormatSql')?.addEventListener('click', formatSql);
  $ct('commonToolsRunSql')?.addEventListener('click', () => runSql(false));
  /* 执行时保持编辑器焦点：textarea 失焦后浏览器不再绘制它的选中高亮，
     叠加渲染的编辑器会表现为"框选的SQL消失"。与数据库工坊运行按钮同一处理。 */
  $ct('commonToolsRunSql')?.addEventListener('mousedown', event => event.preventDefault());
})();
