(() => {
  const root = document.getElementById('view-database-workbench');
  if (!root) return;

  const $ = selector => root.querySelector(selector);
  const QUERY_PAGE_SIZE = 20;
  const state = {
    database: 'mysql',
    dataSource: '',
    editorFontSize: 12,
    resultFontSize: 12,
    objects: {tables: [], views: [], routines: []},
    completionItems: [],
    completionIndex: 0,
    completionSuppressedWord: '',
    completionRequestId: 0,
    completionTimer: null,
    objectRenderCounts: {tables: 100, views: 100, routines: 100},
    objectFilterQuery: null,
    queries: [{id: 1, name: '查询1', sql: '-- 单击对象生成预览SQL，双击打开属性或创建脚本\nSELECT 1;'}],
    activeId: 1,
    nextId: 2,
    selectedObject: '',
    loadingObjects: false,
    objectsLoaded: false,
    running: false,
    activeQueryId: null,
    activeQueryCanStop: false,
    stopRequested: false,
    object: null,
    objectBusy: false,
    objectTab: 'properties',
    objectSection: 'overview',
    aiSqlStatusTimer: null,
    aiSqlStatusRequestId: 0,
    aiSqlTargetQueryId: null,
    aiSqlRange: null,
    aiSqlIndexReady: false,
    aiSqlButtonOffset: null,
  };

  const tableActions = window.DatabaseWorkbenchTableActions.create({
    root, state, openObject, postApi, dialog: workbenchDialog, confirmAction, setStatus, loadObjects,
    canExport: () => typeof managerCurrentUser !== 'undefined' && Boolean(managerCurrentUser?.is_admin),
    clearObject() {
      state.object = null;
      state.selectedObject = '';
      $('#dbwObjectEditor').hidden = true;
      $('#dbwQueryWorkspace').hidden = false;
    },
  });

  const workspace = window.DatabaseWorkbenchWorkspace.create({
    post: postApi,
    snapshot: () => ({database: state.dataSource, activeId: state.activeId,
      queries: state.queries.map(({id, name, sql, pinned}) => ({id, name, sql, pinned: Boolean(pinned)}))}),
    restore(value) {
      state.dataSource = value?.database || '';
      state.queries = (value?.queries || [{id: 1, name: '查询1', sql: 'SELECT 1;'}]).map(query => ({...query, pinned: Boolean(query.pinned)}));
      state.activeId = value?.activeId || 1;
      state.nextId = Math.max(...state.queries.map(query => query.id)) + 1;
      state.objectsLoaded = false;
      state.object = null;
      state.selectedObject = '';
      state.objects = {tables: [], views: [], routines: []};
      $('#dbwDatabase').value = state.dataSource;
      $('#dbwSql').value = activeQuery().sql;
      $('#dbwObjectEditor').hidden = true;
      $('#dbwQueryWorkspace').hidden = false;
      renderQueryTabs();
      paintEditor();
      renderResult();
    },
    lock(value) {
      $('.dbw-layout').inert = value;
      $('#dbwDatabase').disabled = value;
    },
    status(message) { $('#dbwDraftStatus').textContent = message; },
  });
  $('.dbw-layout').inert = true;
  window.initDatabaseWorkbenchWorkspace = user => workspace.init(user.username);
  window.flushDatabaseWorkbenchWorkspace = () => workspace.flush();
  window.resetDatabaseWorkbenchWorkspace = () => workspace.reset();
  window.addEventListener('pagehide', () => workspace.flush());
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') workspace.flush();
  });

  function activeQuery() { return state.queries.find(query => query.id === state.activeId); }
  async function postApi(path, payload, options = {}) {
    const workspacePath = /\/r\/(11|12)$/.test(path);
    const sourceId = workspacePath ? payload?.database : payload?.data_source_id || state.dataSource;
    let response;
    try {
      response = await fetch(path, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...payload, data_source_id: sourceId || undefined}),
        credentials: 'same-origin',
        ...options,
      });
    } catch (error) {
      if (error.name === 'AbortError') throw error;
      throw new Error('无法连接服务器，请检查网络、服务状态后重试。');
    }
    let data;
    try {
      data = await response.json();
    } catch (error) {
      throw new Error('服务器响应无效，请稍后重试。');
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      throw new Error('服务器响应无效，请稍后重试。');
    }
    if (!response.ok) {
      const error = new Error(data.error || data.message || '请求失败');
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }
  let dialogQueue = Promise.resolve();
  function workbenchDialog(message, {error = false, confirm = false, input = false, textarea = false, value = '', title} = {}) {
    const result = dialogQueue.then(() => {
      const modalMessage = document.getElementById('modalMessage');
      modalMessage?.classList.toggle('dbw-confirm-preview', confirm);
      return modal(title || (confirm ? '请确认' : error ? '操作失败' : '提示'), String(message), {confirm, input, textarea, value})
        .finally(() => modalMessage?.classList.remove('dbw-confirm-preview'));
    });
    dialogQueue = result.catch(() => {});
    return result;
  }
  function setStatus(message, error = false) {
    return error ? workbenchDialog(message, {error: true}) : Promise.resolve(true);
  }
  function confirmAction(message) {
    return workbenchDialog(message, {confirm: true});
  }
  function toggleLineComments(textarea) {
    const value = textarea.value;
    const selectionStart = textarea.selectionStart;
    const selectionEnd = textarea.selectionEnd;
    const firstLineStart = value.lastIndexOf('\n', selectionStart - 1) + 1;
    const lastSelectedIndex = selectionEnd > selectionStart ? selectionEnd - 1 : selectionStart;
    const lastLineCharacter = value[lastSelectedIndex] === '\n' ? lastSelectedIndex - 1 : lastSelectedIndex;
    const lineEnd = value.indexOf('\n', lastLineCharacter);
    const blockEnd = lineEnd < 0 ? value.length : lineEnd;
    const lines = value.slice(firstLineStart, blockEnd).split('\n');
    const nonEmptyLines = lines.filter(line => line.trim());
    if (!nonEmptyLines.length) return false;

    const shouldUncomment = nonEmptyLines.every(line => /^\s*--/.test(line));
    const edits = [];
    let lineOffset = firstLineStart;
    const updatedLines = lines.map(line => {
      const indent = /^[\t ]*/.exec(line)[0];
      const position = lineOffset + indent.length;
      let updated = line;
      if (line.trim()) {
        if (shouldUncomment) {
          const comment = line.slice(indent.length);
          const removed = comment.startsWith('-- ') ? 3 : 2;
          edits.push({position, removed, inserted: 0});
          updated = `${indent}${comment.slice(removed)}`;
        } else {
          edits.push({position, removed: 0, inserted: 3});
          updated = `${indent}-- ${line.slice(indent.length)}`;
        }
      }
      lineOffset += line.length + 1;
      return updated;
    });

    const mapSelection = position => {
      let adjustment = 0;
      for (const edit of edits) {
        if (position < edit.position) break;
        if (position >= edit.position + edit.removed) {
          adjustment += edit.inserted - edit.removed;
        } else {
          return edit.position + adjustment + edit.inserted;
        }
      }
      return position + adjustment;
    };
    textarea.value = `${value.slice(0, firstLineStart)}${updatedLines.join('\n')}${value.slice(blockEnd)}`;
    textarea.setSelectionRange(mapSelection(selectionStart), mapSelection(selectionEnd));
    return true;
  }
  function scrollEditorCaretIntoView(textarea) {
    if (!window.getComputedStyle || !textarea.clientHeight) return;
    const style = window.getComputedStyle(textarea);
    const lineHeight = parseFloat(style.lineHeight);
    if (!Number.isFinite(lineHeight) || lineHeight <= 0) return;
    const paddingTop = parseFloat(style.paddingTop) || 0;
    const paddingBottom = parseFloat(style.paddingBottom) || 0;
    const lineIndex = textarea.value.slice(0, textarea.selectionStart).split('\n').length - 1;
    const lineTop = paddingTop + lineIndex * lineHeight;
    const visibleTop = textarea.scrollTop + paddingTop;
    const visibleBottom = textarea.scrollTop + textarea.clientHeight - paddingBottom;
    let scrollTop = textarea.scrollTop;
    if (lineTop < visibleTop) scrollTop = lineTop - paddingTop;
    else if (lineTop + lineHeight > visibleBottom) scrollTop = lineTop + lineHeight + paddingBottom - textarea.clientHeight;
    textarea.scrollTop = Math.max(0, Math.min(scrollTop, textarea.scrollHeight - textarea.clientHeight));
  }
  function insertIndentedNewline(textarea) {
    const value = textarea.value;
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const lineStart = value.lastIndexOf('\n', start - 1) + 1;
    const indent = /^[\t ]*/.exec(value.slice(lineStart, start))[0];
    textarea.setRangeText(`\n${indent}`, start, end, 'end');
    scrollEditorCaretIntoView(textarea);
  }
  function changeEditorIndent(textarea, outdent) {
    const value = textarea.value;
    const selectionStart = textarea.selectionStart;
    const selectionEnd = textarea.selectionEnd;
    if (!outdent && selectionStart === selectionEnd) {
      textarea.setRangeText('    ', selectionStart, selectionEnd, 'end');
      return;
    }

    const firstLineStart = value.lastIndexOf('\n', selectionStart - 1) + 1;
    const lastSelectedIndex = selectionEnd > selectionStart ? selectionEnd - 1 : selectionStart;
    const lastLineCharacter = value[lastSelectedIndex] === '\n' ? lastSelectedIndex - 1 : lastSelectedIndex;
    const lineEnd = value.indexOf('\n', lastLineCharacter);
    const blockEnd = lineEnd < 0 ? value.length : lineEnd;
    const lines = value.slice(firstLineStart, blockEnd).split('\n');
    const edits = [];
    let lineOffset = firstLineStart;
    const updatedLines = lines.map(line => {
      const indent = /^[\t ]*/.exec(line)[0];
      const removed = !outdent ? 0 : indent.startsWith('\t') ? 1 : Math.min(4, /^ */.exec(indent)[0].length);
      const inserted = outdent ? 0 : 4;
      if (removed || inserted) edits.push({position: lineOffset, removed, inserted});
      lineOffset += line.length + 1;
      return outdent ? line.slice(removed) : `${' '.repeat(inserted)}${line}`;
    });
    const mapSelection = position => {
      let adjustment = 0;
      for (const edit of edits) {
        if (position < edit.position) break;
        if (position >= edit.position + edit.removed) {
          adjustment += edit.inserted - edit.removed;
        } else {
          return edit.position + adjustment + edit.inserted;
        }
      }
      return position + adjustment;
    };
    textarea.value = `${value.slice(0, firstLineStart)}${updatedLines.join('\n')}${value.slice(blockEnd)}`;
    textarea.setSelectionRange(mapSelection(selectionStart), mapSelection(selectionEnd));
  }
  function handleEditorKeydown(event, textarea, onChange) {
    if (event.isComposing || event.keyCode === 229) return false;
    if (event.key === '/' && (event.metaKey || event.altKey)) {
      event.preventDefault();
      if (toggleLineComments(textarea)) onChange();
      return true;
    }
    if (event.key === 'Tab') {
      event.preventDefault();
      changeEditorIndent(textarea, event.shiftKey);
      onChange();
      return true;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      insertIndentedNewline(textarea);
      onChange();
      return true;
    }
    return false;
  }
  let editorPaintTimer = null;
  let editorDraftDirty = false;
  let paintedSql = null;
  let editorLineStarts = [0];
  let editorGutterWindow = '';
  let editorCompletionAnchor = '';
  function editorLineHeight() {
    return Math.round(state.editorFontSize * 1.65);
  }
  function editorLineAt(offset) {
    let start = 0;
    let end = editorLineStarts.length;
    while (start + 1 < end) {
      const middle = Math.floor((start + end) / 2);
      if (editorLineStarts[middle] <= offset) start = middle;
      else end = middle;
    }
    return start + 1;
  }
  function syncEditorGutter(textarea) {
    const gutter = $('#dbwGutter');
    const height = editorLineHeight();
    const first = Math.min(editorLineStarts.length - 1, Math.floor(textarea.scrollTop / height));
    const start = Math.max(0, Math.floor(first / 8) * 8 - 8);
    const end = Math.min(editorLineStarts.length, start + Math.ceil(textarea.clientHeight / height) + 24);
    const key = `${start}:${end}:${editorLineStarts.length}:${height}`;
    if (key !== editorGutterWindow) {
      const numbers = Array.from({length: end - start}, (_, index) => `<span>${start + index + 1}</span>`).join('');
      gutter.innerHTML = `<div style="height:${start * height}px"></div>${numbers}<div style="height:${(editorLineStarts.length - end) * height}px"></div>`;
      editorGutterWindow = key;
    }
    gutter.scrollTop = textarea.scrollTop;
  }
  function paintEditor() {
    const textarea = $('#dbwSql');
    const editorBody = $('.dbw-editor-body');
    const value = textarea.value;
    if (activeQuery().sql !== value) editorDraftDirty = true;
    if (paintedSql !== value) editorBody.classList.add('dbw-editor-live-text');
    activeQuery().sql = value;
    if (editorPaintTimer) window.clearTimeout(editorPaintTimer);
    editorPaintTimer = window.setTimeout(() => {
      editorPaintTimer = null;
      const changed = paintedSql !== value;
      if (changed) {
        editorLineStarts = [0];
        for (let index = value.indexOf('\n'); index >= 0; index = value.indexOf('\n', index + 1)) {
          editorLineStarts.push(index + 1);
        }
      }
      // Keep the native textarea responsive for large scripts and bound the syntax overlay.
      const plain = value.length > 16000 || editorLineStarts.length > 500 || !window.managerSyntaxHighlight;
      const highlight = $('.dbw-editor-highlight');
      if (changed) highlight.innerHTML = plain ? '' : `${window.managerSyntaxHighlight(value, 'sql')}\n`;
      if (plain) editorBody.classList.add('dbw-editor-live-text');
      else editorBody.classList.remove('dbw-editor-live-text');
      paintedSql = value;
      syncEditorGutter(textarea);
      if (!plain) {
        highlight.scrollTop = textarea.scrollTop;
        highlight.scrollLeft = textarea.scrollLeft;
      }
      $('#dbwEditorPosition').textContent = `第${editorLineAt(textarea.selectionStart)}行`;
      if (editorDraftDirty) {
        editorDraftDirty = false;
        workspace.changed();
      }
      const anchor = `${state.database}:${textarea.selectionStart}:${textarea.selectionEnd}`;
      if (changed || editorCompletionAnchor !== anchor) {
        editorCompletionAnchor = anchor;
        updateCompletions();
      }
    }, 250);
  }
  function hideCompletions() {
    if (state.completionTimer) window.clearTimeout(state.completionTimer);
    state.completionTimer = null;
    state.completionRequestId += 1;
    const menu = $('#dbwSqlCompletions');
    menu.hidden = true;
    menu.replaceChildren();
    state.completionItems = [];
  }
  function updateCompletions() {
    const textarea = $('#dbwSql');
    const source = textarea.value;
    const cursor = textarea.selectionStart;
    if (cursor !== textarea.selectionEnd) { hideCompletions(); return; }
    const before = source.slice(Math.max(0, cursor - 1024), cursor);
    const word = /[\w$#]+$/.exec(before)?.[0] || '';
    if (state.completionSuppressedWord && word === state.completionSuppressedWord) { hideCompletions(); return; }
    state.completionSuppressedWord = '';
    const qualifier = /([\w$#]+)\s*\.\s*[\w$#]*$/.exec(before)?.[1];
    if (!word && !qualifier) { hideCompletions(); return; }
    const aliasPattern = /\b(?:FROM|JOIN)\s+([\w$#.`"]+)(?:\s+(?:AS\s+)?([\w$#]+))?/gi;
    const aliasSource = qualifier ? source.slice(0, cursor) : '';
    let table = qualifier;
    let alias;
    while ((alias = aliasPattern.exec(aliasSource))) {
      if ((alias[2] || alias[1].split(".").pop()).replace(/^[`"]|[`"]$/g, "").toLowerCase() === qualifier.toLowerCase()) {
        table = alias[1].replace(/^[`"]|[`"]$/g, "").split(".").pop();
      }
    }
    const afterTableKeyword = /\b(?:FROM|JOIN|UPDATE|INTO)\s+[\w$#]*$/i.test(before);
    if (state.completionTimer) window.clearTimeout(state.completionTimer);
    const requestId = ++state.completionRequestId;
    const requestDatabase = state.database;
    const menu = $('#dbwSqlCompletions');
    menu.hidden = true;
    menu.replaceChildren();
    state.completionItems = [];
    state.completionTimer = window.setTimeout(async () => {
      state.completionTimer = null;
      try {
        const data = await postApi('/myai/apijson/manager/r/09', {
          database: requestDatabase,
          prefix: word,
          table: table || '',
          tables_only: afterTableKeyword,
        });
        if (requestId !== state.completionRequestId || requestDatabase !== state.database || textarea.value !== source || textarea.selectionStart !== cursor || textarea.selectionEnd !== cursor) return;
        const candidates = [...(data.tables || []), ...(data.columns || [])]
          .map(item => ({label: item.name, type: item.type, description: item.description || ''}))
          .filter(item => item.label && item.label.toLocaleLowerCase().startsWith(word.toLocaleLowerCase()))
          .filter((item, index, list) => list.findIndex(other => other.label.toLocaleLowerCase() === item.label.toLocaleLowerCase()) === index)
          .sort((left, right) => left.label.localeCompare(right.label))
          .slice(0, 12);
        state.completionItems = candidates;
        state.completionIndex = 0;
        if (!candidates.length) return;
        const lineText = source.slice(source.lastIndexOf('\n', cursor - 1) + 1, cursor);
        const line = editorLineAt(cursor) - 1;
        const style = getComputedStyle(textarea);
        const canvas = document.createElement('canvas');
        const context = canvas.getContext('2d');
        context.font = style.font;
        const cursorX = 48 + parseFloat(style.paddingLeft) + context.measureText(lineText).width - textarea.scrollLeft;
        const lineHeight = parseFloat(style.lineHeight) || 20;
        menu.style.left = `${Math.max(48, Math.min(cursorX, textarea.clientWidth - 330))}px`;
        menu.style.top = `${11 + (line + 1) * lineHeight - textarea.scrollTop}px`;
        menu.replaceChildren();
        state.completionItems.forEach((item, index) => {
          const option = document.createElement('button');
          option.type = 'button';
          option.className = index === 0 ? 'is-active' : '';
          const name = document.createElement('span');
          name.textContent = item.label;
          const type = document.createElement('small');
          type.textContent = item.description || item.type;
          if (item.description) option.title = `${item.label} · ${item.description}`;
          option.append(name, type);
          option.addEventListener('mousedown', event => { event.preventDefault(); acceptCompletion(index); });
          menu.append(option);
        });
        menu.hidden = !state.completionItems.length;
      } catch (_) {
        if (requestId === state.completionRequestId) hideCompletions();
      }
    }, 150);
  }
  function acceptCompletion(index = state.completionIndex) {
    const item = state.completionItems[index];
    if (!item) return false;
    const textarea = $('#dbwSql');
    const cursor = textarea.selectionStart;
    const word = /[\w$#]+$/.exec(textarea.value.slice(0, cursor))?.[0] || '';
    state.completionSuppressedWord = item.label;
    textarea.setRangeText(item.label, cursor - word.length, cursor, 'end');
    hideCompletions();
    paintEditor();
    return true;
  }
  function setEditorFontSize(size) {
    state.editorFontSize = Math.max(8, Math.min(24, size));
    const editorBody = $('.dbw-editor-body');
    editorBody.style.setProperty('--dbw-editor-font-size', `${state.editorFontSize}px`);
    editorBody.style.setProperty('--dbw-editor-line-height', `${editorLineHeight()}px`);
    syncEditorGutter($('#dbwSql'));
    $('#dbwFontSizeLabel').textContent = `${state.editorFontSize}px`;
    $('#dbwFontSizeDown').disabled = state.editorFontSize === 8;
    $('#dbwFontSizeUp').disabled = state.editorFontSize === 24;
  }
  function setResultFontSize(size) {
    state.resultFontSize = Math.max(8, Math.min(24, size));
    const content = $('#dbwResultContent');
    const scrollRow = content.scrollTop / (resultGrid?.rowHeight || 32);
    const rowHeight = resultRowHeight();
    content.style.setProperty('--dbw-result-font-size', `${state.resultFontSize}px`);
    content.style.setProperty('--dbw-result-row-height', `${rowHeight}px`);
    if (resultGrid) {
      const targetScrollTop = scrollRow * rowHeight;
      renderResultRows(undefined, false, targetScrollTop);
      content.scrollTop = targetScrollTop;
    }
    $('#dbwResultFontSizeLabel').textContent = `${state.resultFontSize}px`;
    $('#dbwResultFontSizeDown').disabled = state.resultFontSize === 8;
    $('#dbwResultFontSizeUp').disabled = state.resultFontSize === 24;
  }
  function setEditorPaneHeight(height) {
    const workspace = $('#dbwQueryWorkspace');
    const mobile = window.matchMedia('(max-width: 760px)').matches;
    const narrow = window.matchMedia('(max-width: 900px)').matches;
    const minimumEditor = mobile ? 240 : narrow ? 200 : 180;
    const minimumResult = mobile ? 220 : narrow ? 170 : 150;
    const splitter = $('#dbwQuerySplitter');
    const available = workspace.clientHeight - $('.dbw-query-bar').offsetHeight - splitter.offsetHeight - minimumResult - 3;
    const maximumEditor = Math.max(minimumEditor, available);
    const nextHeight = Math.round(Math.max(minimumEditor, Math.min(maximumEditor, height)));
    workspace.style.setProperty('--dbw-editor-pane-height', `${nextHeight}px`);
    splitter.setAttribute('aria-valuemin', String(minimumEditor));
    splitter.setAttribute('aria-valuemax', String(maximumEditor));
    splitter.setAttribute('aria-valuenow', String(nextHeight));
  }
  function selectSql() {
    const textarea = $('#dbwSql');
    if (textarea.selectionStart !== textarea.selectionEnd) {
      const selected = textarea.value.slice(textarea.selectionStart, textarea.selectionEnd).trim();
      if (selected) return selected;
    }
    return textarea.value.trim();
  }
  function sqlIdentifier(name) {
    return `\`${String(name).replaceAll('`', '``')}\``;
  }
  function objectSql(item) {
    const type = String(item.type || '').toUpperCase();
    if (type === 'PROCEDURE') return `CALL ${sqlIdentifier(item.name)}();`;
    if (type === 'FUNCTION' || type.startsWith('PACKAGE')) return '';
    return `SELECT * FROM ${sqlIdentifier(item.name)};`;
  }
  function insertSqlAtCursor(sql) {
    const textarea = $('#dbwSql');
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const prefix = start > 0 && textarea.value[start - 1] !== '\n' ? '\n' : '';
    const suffix = end < textarea.value.length && textarea.value[end] !== '\n' ? '\n' : '';
    const inserted = `${prefix}${sql}${suffix}`;
    textarea.setRangeText(inserted, start, end, 'end');
    paintEditor();
    textarea.focus();
    paintEditor();
  }
  function handleObjectClick(item, group, button) {
    if (!$('#dbwObjectEditor').hidden) {
      openObject(item);
      return;
    }
    state.selectedObject = `${group}:${item.name}`;
    root.querySelectorAll('.dbw-object-item.is-selected').forEach(node => node.classList.remove('is-selected'));
    button.classList.add('is-selected');
    const sql = objectSql(item);
    if (sql) insertSqlAtCursor(sql);
  }
  function trimSqlWordSelection(textarea) {
    const start = textarea.selectionStart;
    const selected = textarea.value.slice(start, textarea.selectionEnd);
    if (!selected || /[\r\n]/.test(selected)) return;
    const leading = /^[\t ]*/.exec(selected)[0].length;
    const trailing = /[\t ]*$/.exec(selected)[0].length;
    if (leading + trailing >= selected.length) return;
    textarea.setSelectionRange(start + leading, textarea.selectionEnd - trailing);
  }
  function findSqlIdentifierAt(sql, offset) {
    const value = String(sql || '');
    for (let index = 0; index < value.length;) {
      const start = index;
      const quote = value[index];
      if (quote === '`' || quote === '"') {
        index += 1;
        let identifier = '';
        while (index < value.length) {
          if (value[index] === quote) {
            if (value[index + 1] === quote) {
              identifier += quote;
              index += 2;
              continue;
            }
            index += 1;
            break;
          }
          identifier += value[index++];
        }
        if (offset >= start && offset <= index) return identifier || null;
        continue;
      }
      if (/[A-Za-z_$#]/.test(value[index])) {
        index += 1;
        while (index < value.length && /[\w$#]/.test(value[index])) index += 1;
        if (offset >= start && offset <= index) return value.slice(start, index);
        continue;
      }
      index += 1;
    }
    return null;
  }
  function handleSqlEditorClick(event) {
    if (!event.metaKey && !event.altKey) return false;
    const textarea = $('#dbwSql');
    const name = findSqlIdentifierAt(textarea.value, textarea.selectionStart);
    if (!name) return false;
    const normalized = name.toLocaleLowerCase();
    const item = Object.values(state.objects).flat().find(object => String(object.name || '').toLocaleLowerCase() === normalized);
    if (!item) return false;
    event.preventDefault();
    openObject(item);
    return true;
  }
  function isAiSqlSlashTrigger(event, textarea) {
    if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey || event.isComposing || event.keyCode === 229) return false;
    if (textarea.selectionStart !== textarea.selectionEnd) return false;
    const caret = textarea.selectionStart;
    const lineStart = textarea.value.lastIndexOf('\n', caret - 1) + 1;
    const nextLine = textarea.value.indexOf('\n', caret);
    const lineEnd = nextLine < 0 ? textarea.value.length : nextLine;
    return caret === lineStart && textarea.value.slice(lineStart, lineEnd) === '';
  }
  function replaceAiSqlLine(sql, range, replacement) {
    if (!range || String(sql || '') !== range.source) return null;
    return `${sql.slice(0, range.start)}${replacement}${sql.slice(range.end)}`;
  }
  function setEditor(value) {
    $('#dbwSql').value = value;
    paintEditor();
    $('#dbwSql').focus();
    $('#dbwSql').setSelectionRange(0, 0);
    paintEditor();
  }
  function setConnectionState(label, status) {
    const node = $('#dbwConnectionState');
    node.classList.toggle('is-connected', status === 'connected');
    node.classList.toggle('is-error', status === 'error');
    node.lastElementChild.textContent = label;
  }
  function makeReplaceableDdl(objectType, ddl) {
    const type = String(objectType || '').toUpperCase();
    const source = String(ddl || '');
    if (type !== 'VIEW') return source;
    return source.replace(/^(\s*CREATE\s+)(?!OR\s+REPLACE\b)/i, '$1OR REPLACE ');
  }
  function isMysqlProcedureDdl(sql) {
    return /^\s*CREATE\s+(?:DEFINER\s*=\s*(?:`[^`]*`|'[^']*'|[^\s@]+)(?:\s*@\s*(?:`[^`]*`|'[^']*'|[^\s]+))?\s+)?PROCEDURE\b/i.test(String(sql || ''));
  }
  function syncDdlEditorScroll() {
    const editor = $('#dbwDdlEditor');
    const highlight = $('.dbw-ddl-editor-highlight');
    highlight.scrollTop = editor.scrollTop;
    highlight.scrollLeft = editor.scrollLeft;
    $('#dbwDdlEditorGutter').scrollTop = editor.scrollTop;
  }
  function paintDdlEditor() {
    const editor = $('#dbwDdlEditor');
    const highlight = $('#dbwDdlEditorHighlight');
    $('#dbwDdlEditorGutter').innerHTML = editor.value.split('\n').map((_, index) => `<span>${index + 1}</span>`).join('');
    if (window.managerSyntaxHighlight) highlight.innerHTML = `${window.managerSyntaxHighlight(editor.value, 'sql')}\n`;
    else highlight.textContent = `${editor.value}\n`;
    syncDdlEditorScroll();
  }
  async function formatViewDdl(ddl) {
    const match = /^([\s\S]*?\bAS\s+)((?:SELECT|WITH)\b[\s\S]*)$/i.exec(String(ddl || ''));
    if (!match) return ddl;
    try {
      const data = await postApi('/myai/apijson/manager/common-tools/database/format', {
        database: state.database, sql: match[2],
      });
      return `${match[1]}${data.sql}`;
    } catch (_) {
      return ddl;
    }
  }
  function createObjectButton(item, group) {
    const row = document.createElement('div');
    row.className = 'dbw-object-row';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'dbw-object-item';
    button.classList.toggle('is-selected', state.selectedObject === `${group}:${item.name}`);
    button.title = '单击生成查询预览，双击打开属性或创建脚本';
    const icon = document.createElement('span');
    icon.className = 'dbw-object-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.classList.add(`dbw-object-icon-${group}`);
    const paths = {
      tables: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M9 9v11"/>',
      views: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 8h18"/><path d="M6 14s2-3 6-3 6 3 6 3-2 3-6 3-6-3-6-3Z"/><circle cx="12" cy="14" r="1"/>',
      routines: '<path d="m8 7-5 5 5 5m8-10 5 5-5 5M14 4l-4 16"/>',
    };
    icon.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[group]}</svg>`;
    const name = document.createElement('span');
    name.className = 'dbw-object-name';
    name.textContent = item.name;
    button.append(icon, name);
    button.addEventListener('click', () => handleObjectClick(item, group, button));
    button.addEventListener('dblclick', () => openObject(item));
    tableActions.bindObject(button, item, group);
    row.append(button);
    return row;
  }
  function renderObjects() {
    const query = $('#dbwObjectFilter').value.trim().toLocaleLowerCase();
    const filterChanged = state.objectFilterQuery !== query;
    if (filterChanged) {
      state.objectFilterQuery = query;
      state.objectRenderCounts = {tables: 100, views: 100, routines: 100};
    }
    const groups = [
      ['tables', '表'],
      ['views', '视图'],
      ['routines', '存储过程与函数'],
    ];
    const tree = $('#dbwObjectTree');
    const previousGroups = filterChanged ? new Map() : new Map(
      [...tree.querySelectorAll('.dbw-object-group')].map(details => [details.dataset.objectGroup, details.open]),
    );
    const previousScrollTop = tree.scrollTop;
    tree.replaceChildren();
    let total = 0;
    let visible = 0;
    for (const [key, label] of groups) {
      const items = state.objects[key] || [];
      total += items.length;
      const matching = items.filter(item => item.name.toLocaleLowerCase().includes(query));
      visible += matching.length;
      const details = document.createElement('details');
      details.className = 'dbw-object-group';
      details.dataset.objectGroup = key;
      details.open = previousGroups.has(key) ? previousGroups.get(key) : true;
      const summary = document.createElement('summary');
      summary.append(document.createTextNode(label));
      const count = document.createElement('span');
      count.className = 'dbw-object-group-count';
      count.textContent = String(matching.length);
      summary.append(count);
      const list = document.createElement('div');
      list.className = 'dbw-object-list';
      matching.slice(0, state.objectRenderCounts[key]).forEach(item => list.append(createObjectButton(item, key)));
      if (matching.length > state.objectRenderCounts[key]) {
        const more = document.createElement('button');
        more.type = 'button';
        more.className = 'dbw-object-more';
        more.textContent = `显示更多（剩余${matching.length - state.objectRenderCounts[key]}）`;
        more.addEventListener('click', () => {
          state.objectRenderCounts[key] += 100;
          renderObjects();
        });
        list.append(more);
      }
      details.append(summary, list);
      tree.append(details);
    }
    $('#dbwObjectCount').textContent = query ? `${visible}/${total}` : String(total);
    if (!total) {
      const empty = document.createElement('div');
      empty.className = 'dbw-empty';
      empty.textContent = '当前账号没有可见的表、视图或存储过程。';
      tree.append(empty);
    } else if (query && !visible) {
      const empty = document.createElement('div');
      empty.className = 'dbw-empty';
      empty.textContent = '没有匹配的数据库对象。';
      tree.append(empty);
    }
    if (!filterChanged) tree.scrollTop = previousScrollTop;
  }
  let metadataBeforeRefresh = null;
  function setObjectRefreshProgress(value, label) {
    const metadata = $('#dbwMetadataUpdated');
    let progress = metadata.querySelector('.dbw-object-refresh-progress');
    if (!progress) {
      metadataBeforeRefresh = {text: metadata.textContent, title: metadata.title};
      metadata.replaceChildren();
      progress = document.createElement('div');
      progress.className = 'dbw-object-refresh-progress';
      progress.setAttribute('role', 'progressbar');
      progress.setAttribute('aria-label', '刷新数据库对象列表');
      progress.setAttribute('aria-valuemin', '0');
      progress.setAttribute('aria-valuemax', '100');
      const text = document.createElement('span');
      text.className = 'dbw-object-refresh-label';
      const track = document.createElement('span');
      track.className = 'dbw-object-refresh-track';
      const fill = document.createElement('span');
      fill.className = 'dbw-object-refresh-fill';
      track.append(fill);
      progress.append(text, track);
      metadata.append(progress);
    }
    progress.setAttribute('aria-valuenow', String(value));
    progress.setAttribute('aria-valuetext', `${label} ${value}%`);
    progress.querySelector('.dbw-object-refresh-label').textContent = `${label} ${value}%`;
    progress.querySelector('.dbw-object-refresh-fill').style.width = `${value}%`;
  }
  function clearObjectRefreshProgress(restore = false) {
    const metadata = $('#dbwMetadataUpdated');
    if (!metadata.querySelector('.dbw-object-refresh-progress')) return;
    metadata.replaceChildren();
    if (restore && metadataBeforeRefresh) {
      metadata.textContent = metadataBeforeRefresh.text;
      metadata.title = metadataBeforeRefresh.title;
    }
    metadataBeforeRefresh = null;
  }
  function renderCacheTime(selector, metadata) {
    const updated = metadata?.updated_at ? new Date(metadata.updated_at).toLocaleString() : '';
    $(selector).textContent = metadata?.warning || (updated ? `元数据更新于${updated}` : '');
    $(selector).title = metadata?.warning || (metadata?.source === 'redis' ? '共享Redis缓存' : '数据库实时读取');
  }
  let closeButtonReady = false;
  async function loadObjects(refresh = false, {showDialog = true} = {}) {
    if (state.loadingObjects) return;
    if (refresh) hideCompletions();
    state.loadingObjects = true;
    $('#dbwRefreshObjects').disabled = true;
    $('#dbwDatabase').disabled = true;
    if (refresh) setObjectRefreshProgress(0, '正在刷新对象');
    else $('#dbwObjectTree').innerHTML = '<div class="dbw-empty">正在读取数据库对象…</div>';
    setConnectionState('连接中', '');
    try {
      const data = await postApi('/myai/apijson/manager/r/01', {database: state.database, refresh});
      if (refresh) setObjectRefreshProgress(65, '已读取对象清单');
      state.objectsLoaded = true;
      if (!refresh) renderCacheTime('#dbwMetadataUpdated', data._metadata_cache);
      state.objects = {tables: data.tables || [], views: data.views || [], routines: data.routines || []};
      state.objectFilterQuery = $('#dbwObjectFilter').value.trim().toLocaleLowerCase();
      state.objectRenderCounts = {tables: 100, views: 100, routines: 100};
      $('#dbwConnectionLabel').textContent = $('#dbwDatabase').selectedOptions[0]?.textContent || '未选择业务数据源';
      $('#dbwStatusDatabase').textContent = state.database.toUpperCase();
      renderObjects();
      if (refresh) {
        setObjectRefreshProgress(90, '正在更新对象列表');
        await new Promise(resolve => requestAnimationFrame(resolve));
        setObjectRefreshProgress(100, '对象列表已更新');
        await new Promise(resolve => setTimeout(resolve, 450));
        clearObjectRefreshProgress();
        renderCacheTime('#dbwMetadataUpdated', data._metadata_cache);
      }
      setConnectionState('已连接', 'connected');
      if (showDialog && data._metadata_cache?.warning) await setStatus(data._metadata_cache.warning, true);
      return true;
    } catch (error) {
      renderObjects();
      if (refresh) clearObjectRefreshProgress(true);
      setConnectionState('连接失败', 'error');
      if (showDialog) setStatus(`${error.message}\n原有对象列表和共享缓存已保留。`, true);
      return false;
    } finally {
      state.loadingObjects = false;
      closeButtonReady = true;
      syncDatabaseWorkbenchCloseButton();
      $('#dbwRefreshObjects').disabled = false;
      $('#dbwDatabase').disabled = state.objectBusy;
    }
  }
  function setObjectStatus(message, error = false) {
    return setStatus(message, error);
  }
  function objectPayload() {
    return {
      name: $('#dbwTableName').value.trim(),
      comment: $('#dbwTableComment').value,
      columns: state.object.proposed.columns.map(column => ({...column})),
      add_indexes: state.object.proposed.add_indexes.map(index => ({...index})),
      add_constraints: state.object.proposed.add_constraints.map(constraint => ({...constraint})),
    };
  }
  function invalidateSchemaPreview() {
    $('#dbwApplySchema').disabled = false;
  }
  function addColumnControl(row, column, key, type, value, options = {}) {
    const cell = document.createElement('td');
    const control = document.createElement(type === 'checkbox' ? 'input' : type === 'textarea' ? 'textarea' : 'input');
    if (type === 'checkbox') {
      control.type = 'checkbox';
      control.checked = Boolean(value);
      control.setAttribute('aria-label', options.label);
      cell.className = 'dbw-checkbox-cell';
    } else {
      if (type !== 'textarea') control.type = 'text';
      control.value = value == null ? '' : String(value);
      control.placeholder = options.placeholder || '';
      control.setAttribute('aria-label', options.label);
      if (type === 'textarea') control.rows = 1;
      cell.className = options.wide ? 'dbw-column-wide-cell' : '';
    }
    control.disabled = Boolean(options.disabled);
    const update = () => {
      state.object.proposed.columns[row][key] = type === 'checkbox' ? control.checked : control.value;
      if (key === 'name') renderStructureColumnOptions();
      invalidateSchemaPreview();
    };
    control.addEventListener(type === 'checkbox' ? 'change' : 'input', update);
    cell.append(control);
    return cell;
  }
  function renderColumns() {
    const body = $('#dbwColumnEditorBody');
    body.replaceChildren();
    const keyColumns = new Set((state.object.detail.unique_keys || []).flatMap(key => key.columns.map(name => name.toLocaleLowerCase())));
    state.object.proposed.columns.forEach((column, index) => {
      const row = document.createElement('tr');
      row.classList.toggle('is-deleted', Boolean(column.deleted));
      row.classList.toggle('is-protected', keyColumns.has(String(column.original_name || '').toLocaleLowerCase()));
      row.classList.toggle('is-generated', Boolean(column.generated));
      const nameCell = addColumnControl(index, column, 'name', 'text', column.name, {label: '字段名', disabled: Boolean(column.deleted || column.generated || keyColumns.has(String(column.original_name || '').toLocaleLowerCase()))});
      if (keyColumns.has(String(column.original_name || '').toLocaleLowerCase())) nameCell.classList.add('dbw-key-cell');
      const typeCell = addColumnControl(index, column, 'type', 'text', column.type, {label: '数据类型', disabled: Boolean(column.deleted || column.generated)});
      const nullableCell = addColumnControl(index, column, 'nullable', 'checkbox', column.nullable, {label: '允许NULL', disabled: Boolean(column.deleted || column.generated)});
      const defaultCell = addColumnControl(index, column, 'default', 'text', column.default, {label: '默认值', disabled: Boolean(column.deleted || column.generated), placeholder: '无'});
      const autoIncrementCell = addColumnControl(index, column, 'auto_increment', 'checkbox', column.auto_increment, {label: '自增', disabled: Boolean(column.deleted || column.generated)});
      const commentCell = addColumnControl(index, column, 'comment', 'text', column.comment, {label: '字段描述', disabled: Boolean(column.deleted || column.generated), wide: true});
      const actionCell = document.createElement('td');
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'dbw-column-remove';
      action.textContent = column.deleted ? '恢复' : '删除';
      action.disabled = keyColumns.has(String(column.original_name || '').toLocaleLowerCase());
      action.title = action.disabled ? '主键或唯一键字段需先调整约束' : column.generated ? '删除生成字段' : '删除字段';
      action.addEventListener('click', () => {
        if (column.deleted) delete column.deleted;
        else column.deleted = true;
        renderColumns();
        invalidateSchemaPreview();
      });
      actionCell.append(action);
      row.append(nameCell, typeCell, nullableCell, defaultCell, autoIncrementCell, commentCell, actionCell);
      if (keyColumns.has(String(column.original_name || '').toLocaleLowerCase())) {
        const badge = document.createElement('span');
        badge.className = 'dbw-key-badge';
        badge.textContent = (state.object.detail.unique_keys || []).some(key => key.primary && key.columns.some(name => name.toLocaleLowerCase() === String(column.original_name || '').toLocaleLowerCase())) ? '主键' : '唯一键';
        badge.setAttribute('aria-label', badge.textContent);
        nameCell.append(badge);
      }
      body.append(row);
    });
    renderStructureColumnOptions();
  }
  function renderMetadataList(selector, items, describe, emptyText) {
    const container = $(selector);
    container.replaceChildren();
    if (!items?.length) {
      const empty = document.createElement('p');
      empty.className = 'dbw-metadata-empty';
      empty.textContent = emptyText;
      container.append(empty);
      return;
    }
    items.forEach(item => {
      const card = document.createElement('article');
      card.className = 'dbw-metadata-card';
      const heading = document.createElement('div');
      heading.className = 'dbw-metadata-card-heading';
      const name = document.createElement('strong');
      name.textContent = item.name || '未命名对象';
      heading.append(name);
      if (item.type || item.unique || item.status) {
        const badge = document.createElement('span');
        badge.className = 'dbw-metadata-badge';
        badge.textContent = item.type || (item.unique ? '唯一索引' : item.status);
        heading.append(badge);
      }
      const detail = document.createElement('p');
      detail.textContent = describe(item);
      card.append(heading, detail);
      container.append(card);
    });
  }
  function structureColumns(value) {
    return String(value || '').split(',').map(name => name.trim()).filter(Boolean);
  }
  function renderStructureColumnOptions() {
    const select = $('#dbwStructureColumns');
    const selected = new Set(Array.from(select.selectedOptions, option => option.value));
    const menu = $('#dbwStructureColumnsMenu');
    const columns = state.object?.proposed.columns.filter(column => !column.deleted && String(column.name || '').trim()) || [];
    select.replaceChildren();
    menu.replaceChildren();
    const options = document.createElement('div');
    options.className = 'dbw-structure-multi-options';
    if (columns.length >= 8) {
      const search = document.createElement('input');
      search.className = 'dbw-structure-multi-search';
      search.type = 'search';
      search.placeholder = '搜索字段…';
      search.setAttribute('aria-label', '搜索本表字段');
      menu.append(search);
    }
    menu.append(options);
    columns.forEach(column => {
      const option = document.createElement('option');
      option.value = column.name;
      option.textContent = column.name;
      option.selected = selected.has(column.name);
      select.append(option);
      const label = document.createElement('label');
      label.className = 'dbw-structure-multi-option';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = column.name;
      checkbox.checked = option.selected;
      const name = document.createElement('span');
      name.textContent = column.name;
      label.append(checkbox, name);
      options.append(label);
    });
    if (!columns.length) {
      const option = document.createElement('option');
      option.disabled = true;
      option.textContent = '当前表没有可选字段';
      select.append(option);
      const empty = document.createElement('p');
      empty.className = 'dbw-structure-multi-empty';
      empty.textContent = option.textContent;
      options.append(empty);
    }
    updateStructureColumnsSummary();
  }
  function updateStructureColumnsSummary() {
    const select = $('#dbwStructureColumns');
    const selected = Array.from(select.selectedOptions, option => option.value);
    $('#dbwStructureColumnsSummary').textContent = selected.length ? selected.join('、') : '请选择字段';
    $('#dbwStructureColumnsPicker').dataset.empty = selected.length ? '0' : '1';
  }
  function closeStructureColumnsMenu() {
    $('#dbwStructureColumnsMenu').hidden = true;
    $('#dbwStructureColumnsToggle').setAttribute('aria-expanded', 'false');
  }
  function updateStructureForm() {
    const kind = $('#dbwStructureKind').value;
    const isIndex = kind === 'index' || kind === 'unique_index';
    $('#dbwStructureNameField').hidden = false;
    $('#dbwStructureColumnsField').hidden = kind === 'check';
    $('#dbwStructureExpressionField').hidden = kind !== 'check';
    $('#dbwStructureReferenceTableField').hidden = kind !== 'foreign_key';
    $('#dbwStructureReferenceColumnsField').hidden = kind !== 'foreign_key';
    $('#dbwStructureName').placeholder = isIndex ? '索引名称' : kind === 'primary' ? '主键名称（可选）' : '约束名称';
    $('#dbwStructureName').maxLength = 64;
  }
  function renderPendingStructures() {
    const container = $('#dbwPendingStructures');
    container.replaceChildren();
    if (!state.object) return;
    const items = [
      ...state.object.proposed.add_indexes.map((item, index) => ({...item, group: 'add_indexes', index, label: item.unique ? '唯一索引' : '普通索引'})),
      ...state.object.proposed.add_constraints.map((item, index) => ({...item, group: 'add_constraints', index, label: ({primary: '主键', unique: '唯一约束', check: '检查约束', foreign_key: '外键'})[item.kind]})),
    ];
    if (!items.length) {
      const empty = document.createElement('p');
      empty.className = 'dbw-metadata-empty';
      empty.textContent = '尚未添加待应用的结构。';
      container.append(empty);
      return;
    }
    items.forEach(item => {
      const row = document.createElement('div');
      row.className = 'dbw-pending-structure';
      const description = document.createElement('span');
      const details = item.columns?.join(', ') || item.expression || '';
      const references = item.references_table ? ` → ${item.references_table} (${item.references_columns.join(', ')})` : '';
      description.textContent = `${item.label}${item.name ? ` ${item.name}` : ''}${details ? ` · ${details}` : ''}${references}`;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'dbw-pending-remove';
      remove.textContent = '移除';
      remove.setAttribute('aria-label', `移除待新增${item.label}`);
      remove.addEventListener('click', () => {
        state.object.proposed[item.group].splice(item.index, 1);
        renderPendingStructures();
        invalidateSchemaPreview();
      });
      row.append(description, remove);
      container.append(row);
    });
  }
  function addStructureDraft() {
    if (!state.object || state.object.detail.object_type !== 'TABLE') return;
    const kind = $('#dbwStructureKind').value;
    const name = $('#dbwStructureName').value.trim();
    const columns = Array.from($('#dbwStructureColumns').selectedOptions, option => option.value);
    const expression = $('#dbwStructureExpression').value.trim();
    const referencesTable = $('#dbwStructureReferenceTable').value.trim();
    const referencesColumns = structureColumns($('#dbwStructureReferenceColumns').value);
    const needsName = kind !== 'primary';
    const needsColumns = !['check'].includes(kind);
    if (needsName && !name) return setObjectStatus('请填写索引或约束名称', true);
    if (needsColumns && !columns.length) return setObjectStatus('请选择至少一个字段', true);
    if (new Set(columns.map(value => value.toLocaleLowerCase())).size !== columns.length) return setObjectStatus('字段不能重复', true);
    if (kind === 'check' && !expression) return setObjectStatus('请填写检查表达式', true);
    if (kind === 'foreign_key' && (!referencesTable || !referencesColumns.length)) return setObjectStatus('请填写外键引用表和引用字段', true);
    if (kind === 'foreign_key' && referencesColumns.length !== columns.length) return setObjectStatus('外键字段与引用字段数量必须一致', true);
    if (kind === 'index' || kind === 'unique_index') {
      state.object.proposed.add_indexes.push({name, columns, unique: kind === 'unique_index'});
    } else {
      const constraint = {kind, name, columns};
      if (kind === 'check') constraint.expression = expression;
      if (kind === 'foreign_key') Object.assign(constraint, {references_table: referencesTable, references_columns: referencesColumns});
      state.object.proposed.add_constraints.push(constraint);
    }
    $('#dbwStructureName').value = '';
    $('#dbwStructureColumns').selectedIndex = -1;
    $('#dbwStructureColumnsMenu').querySelectorAll('input[type="checkbox"]').forEach(checkbox => { checkbox.checked = false; });
    updateStructureColumnsSummary();
    closeStructureColumnsMenu();
    $('#dbwStructureExpression').value = '';
    $('#dbwStructureReferenceTable').value = '';
    $('#dbwStructureReferenceColumns').value = '';
    renderPendingStructures();
    invalidateSchemaPreview();
  }
  function selectObjectSection(sectionName) {
    state.objectSection = sectionName;
    root.querySelectorAll('[data-object-section]').forEach(button => {
      const active = button.dataset.objectSection === sectionName;
      button.classList.toggle('is-active', active);
      button.toggleAttribute('aria-current', active);
    });
    root.querySelectorAll('[data-object-section-panel]').forEach(panel => {
      panel.hidden = panel.dataset.objectSectionPanel !== sectionName;
    });
  }
  function renderObjectMetadata(detail) {
    const pendingMessage = detail.properties_error || (detail.properties_loading
      ? '正在读取元数据…'
      : detail.properties_loaded === false ? '打开此分类后读取元数据。' : '当前表没有索引。');
    renderMetadataList('#dbwIndexesList', detail.indexes, item => {
      const columns = (item.columns || []).join(', ') || '表达式或未返回列信息';
      const kind = [item.unique ? '唯一' : '普通', item.type, item.status].filter(Boolean).join(' · ');
      return `${columns}${kind ? ` · ${kind}` : ''}`;
    }, pendingMessage);
    renderMetadataList('#dbwConstraintsList', detail.constraints, item => {
      const columns = (item.columns || []).join(', ') || '未返回字段信息';
      const references = (item.references || []).join(', ');
      return [columns, item.status, references ? `引用${references}` : ''].filter(Boolean).join(' · ');
    }, detail.properties_loaded === false ? pendingMessage : '当前表没有可显示的键或约束。');
    renderMetadataList('#dbwForeignKeysList', detail.foreign_keys, item => {
      const columns = (item.columns || []).join(', ') || '未返回字段信息';
      const references = (item.references || []).join(', ') || '引用对象不可见';
      return `${columns} → ${references}${item.status ? ` · ${item.status}` : ''}`;
    }, detail.properties_loaded === false ? pendingMessage : '当前表没有外键。');
    const partitions = detail.partitions || {};
    const summary = [
      partitions.method && `分区方式${partitions.method}`,
      partitions.submethod && `子分区${partitions.submethod}`,
      partitions.count != null && `分区数${partitions.count}`,
      partitions.expression && `表达式${partitions.expression}`,
    ].filter(Boolean);
    $('#dbwPartitionSummary').textContent = summary.length ? summary.join(' · ') : detail.properties_loaded === false ? pendingMessage : '当前表没有分区定义。';
    renderMetadataList('#dbwPartitionsList', partitions.items, item => {
      const fields = [item.position != null && `序号${item.position}`, item.description && `范围${item.description}`, item.tablespace && `表空间${item.tablespace}`, item.rows != null && `约${item.rows}行`].filter(Boolean);
      return fields.join(' · ') || '分区元数据';
    }, detail.properties_loaded === false ? pendingMessage : '没有分区明细。');
  }
  function renderTableData(object = state.object) {
    if (!object) return;
    const preview = object.tableData;
    const content = $('#dbwTableDataContent');
    const refresh = $('#dbwRefreshTableData');
    content.replaceChildren();
    refresh.disabled = Boolean(preview.loading);
    $('#dbwTableDataCount').textContent = preview.loaded ? `已加载${preview.rows.length}${Number.isFinite(preview.totalCount) ? ` / 共${preview.totalCount}` : ''}行 · ${preview.durationMs} ms` : '';
    if (preview.loading || !preview.loaded || preview.error || !preview.rows.length) {
      const empty = document.createElement('div');
      empty.className = preview.error ? 'dbw-result-empty dbw-table-data-error' : 'dbw-result-empty';
      const message = document.createElement('strong');
      message.textContent = preview.loading ? '正在加载表数据…' : preview.error || (preview.loaded ? '表中没有数据' : '点击“数据”后加载表前50条记录');
      empty.append(message);
      content.append(empty);
      return;
    }
    const table = document.createElement('table');
    table.className = 'dbw-result-table';
    const head = document.createElement('thead');
    const headRow = document.createElement('tr');
    preview.columns.forEach(column => {
      const th = document.createElement('th');
      th.textContent = column;
      headRow.append(th);
    });
    head.append(headRow);
    const body = document.createElement('tbody');
    preview.rows.forEach(row => {
      const tr = document.createElement('tr');
      preview.columns.forEach(column => {
        const td = document.createElement('td');
        const value = row[column];
        td.textContent = value == null ? 'NULL' : displayValue(value);
        if (value == null) td.className = 'dbw-null';
        td.title = td.textContent;
        tr.append(td);
      });
      body.append(tr);
    });
    table.append(head, body);
    content.append(table);
  }
  async function loadTableData(force = false) {
    const object = state.object;
    if (!object || object.detail.object_type !== 'TABLE') return;
    const preview = object.tableData;
    if (preview.loading || (preview.loaded && !force)) return;
    preview.loading = true;
    preview.error = '';
    renderTableData(object);
    try {
      const sql = objectSql({name: object.detail.name, type: 'TABLE'});
      const result = await postApi('/myai/apijson/manager/common-tools/r/01', {
        database: state.database, sql, page: 1,
      });
      if (state.object !== object) return;
      preview.totalCount = result.total_count;
      preview.columns = Array.isArray(result.columns) ? result.columns : [];
      preview.rows = Array.isArray(result.rows) ? result.rows.slice(0, 50) : [];
      preview.durationMs = Number(result.duration_ms) || 0;
      preview.loaded = true;
    } catch (error) {
      if (state.object !== object) return;
      preview.error = error.message || '读取表数据失败';
    } finally {
      preview.loading = false;
      if (state.object === object) renderTableData(object);
    }
  }
  function setObjectTab(tabName) {
    state.objectTab = tabName;
    const isTable = state.object?.detail.object_type === 'TABLE';
    $('#dbwObjectProperties').hidden = !isTable || tabName !== 'properties';
    $('#dbwObjectDdlPanel').hidden = tabName !== 'ddl';
    root.querySelectorAll('[data-object-tab]').forEach(tab => {
      const active = tab.dataset.objectTab === tabName;
      tab.classList.toggle('is-active', active);
      tab.setAttribute('aria-selected', String(active));
      if (tab.dataset.objectTab === 'properties') tab.hidden = !isTable;
    });
  }
  function renderObjectDdl(detail) {
    const ddlCode = $('#dbwDdlCode');
    if (detail.ddl && window.managerSyntaxHighlight) ddlCode.innerHTML = window.managerSyntaxHighlight(detail.ddl, 'sql');
    else ddlCode.textContent = detail.ddl || detail.ddl_error || (detail.ddl_loaded === false ? '切换到此页时读取创建脚本。' : '数据库未返回创建脚本。');
    $('#dbwDdlGutter').innerHTML = ddlCode.textContent.split('\n').map((_, index) => `<span>${index + 1}</span>`).join('');
  }
  async function loadTableDdl(object = state.object) {
    if (!object || state.object !== object || object.detail.object_type !== 'TABLE' || object.detail.ddl_loaded !== false || object.ddlLoading) return;
    object.ddlLoading = true;
    const detail = object.detail;
    $('#dbwDdlCode').textContent = '正在读取创建脚本…';
    try {
      const result = await postApi('/myai/apijson/manager/r/13', {
        database: state.database, name: detail.name, object_type: detail.object_type,
      });
      if (state.object !== object) return;
      detail.ddl = result.ddl || '';
      detail.ddl_error = result.ddl_error || '';
      detail.ddl_loaded = Boolean(detail.ddl);
      renderObjectDdl(detail);
    } catch (error) {
      if (state.object !== object) return;
      detail.ddl_error = error.message || '读取创建脚本失败';
      renderObjectDdl(detail);
    } finally {
      object.ddlLoading = false;
    }
  }
  function showObject(detail) {
    state.object = {
      detail,
      proposed: {
        name: detail.name,
        comment: detail.comment || '',
        columns: (detail.columns || []).map(column => ({
          original_name: column.name,
          name: column.name,
          type: column.type,
          nullable: column.nullable,
          default: column.default == null ? '' : (detail.database === 'mysql' && column.default === '' ? "''" : String(column.default)),
          comment: column.comment || '',
          auto_increment: column.auto_increment,
          generated: column.generated,
          on_update: column.on_update || '',
          invisible: column.invisible,
        })),
        add_indexes: [],
        add_constraints: [],
      },
      tableData: {loaded: false, loading: false, error: '', columns: [], rows: [], durationMs: 0},
    };
    const isTable = detail.object_type === 'TABLE';
    const refreshButton = $('#dbwRefreshObject');
    if (isTable) $('#dbwApplySchema').before(refreshButton);
    else root.querySelector('.dbw-object-editor-header').append(refreshButton);
    renderCacheTime('#dbwObjectUpdated', detail._metadata_cache);
    $('#dbwObjectName').textContent = detail.name;
    $('#dbwObjectType').textContent = isTable ? '表属性' : detail.object_type;
    $('#dbwQueryWorkspace').hidden = true;
    $('#dbwObjectEditor').hidden = false;
    $('#dbwObjectProperties').hidden = !isTable;
    $('#dbwTableName').value = detail.name;
    $('#dbwTableComment').value = detail.comment || '';
    $('#dbwTableEngine').textContent = detail.engine ? `引擎${detail.engine}` : '';
    $('#dbwTableCharset').textContent = detail.charset ? `字符集${detail.charset}` : '';
    $('#dbwTableAutoIncrement').textContent = detail.auto_increment ? `自增值${detail.auto_increment}` : '';
    $('#dbwTableTablespace').textContent = detail.tablespace ? `表空间${detail.tablespace}` : '';
    $('#dbwApplySchema').disabled = false;
    $('#dbwDdlToolbar').classList.toggle('is-actions-right', !isTable);
    renderObjectDdl(detail);
    const editableDdl = ['VIEW', 'PROCEDURE'].includes(detail.object_type);
    $('#dbwDdlContent').hidden = editableDdl;
    $('#dbwDdlEditorWrap').hidden = !editableDdl;
    $('#dbwDdlEditor').value = detail.ddl || '';
    paintDdlEditor();
    $('#dbwSaveDdl').hidden = !editableDdl;
    $('#dbwDdlStatus').textContent = '';
    updateStructureForm();
    $('#dbwObjectTabs').classList.toggle('is-routine', !isTable);
    if (isTable) {
      renderColumns();
      renderObjectMetadata(detail);
      renderPendingStructures();
    }
    selectObjectSection(state.objectSection);
    setObjectTab(!isTable && state.objectTab === 'properties' ? 'ddl' : state.objectTab);
    if (isTable) renderTableData();
    if (isTable && state.objectSection === 'data') loadTableData();
    tableActions.syncExportButtons();
    state.object.originalPayload = isTable ? JSON.stringify(objectPayload()) : '';
  }
  async function openObject(item, refresh = false) {
    if (state.objectBusy || state.loadingObjects) return;
    const group = item.type === 'VIEW' ? 'views' : item.type === 'BASE TABLE' || item.type === 'TABLE' ? 'tables' : 'routines';
    if (!refresh && !$('#dbwObjectEditor').hidden && state.selectedObject === `${group}:${item.name}`) return;
    state.objectBusy = true;
    $('#dbwRefreshObject').disabled = true;
    $('#dbwDatabase').disabled = true;
    try {
      const detail = await postApi('/myai/apijson/manager/r/02', {
        database: state.database, name: item.name, object_type: item.type, refresh,
      });
      if (detail.object_type === 'VIEW') detail.ddl = await formatViewDdl(detail.ddl);
      detail.ddl = makeReplaceableDdl(detail.object_type, detail.ddl);
      state.selectedObject = `${item.type === 'VIEW' ? 'views' : item.type === 'BASE TABLE' || item.type === 'TABLE' ? 'tables' : 'routines'}:${item.name}`;
      showObject(detail);
      renderObjects();
      if (detail._metadata_cache?.warning) await setStatus(detail._metadata_cache.warning, true);
    } catch (error) {
      setStatus(error.message, true);
    } finally {
      state.objectBusy = false;
      $('#dbwRefreshObject').disabled = false;
      $('#dbwDatabase').disabled = state.loadingObjects;
    }
  }
  async function executeDdlWithConfirmation(database, sql) {
    let confirmed = false;
    const dataSourceId = state.dataSource;
    let version;
    while (true) {
      try {
        return await postApi('/myai/apijson/manager/common-tools/r/01', {database, sql, confirm_write: confirmed,
          data_source_id: dataSourceId, data_source_version: version});
      } catch (error) {
        if (error.status !== 409 || !error.data?.requires_confirmation || confirmed) throw error;
        const type = String(error.data.statement_type || 'SQL').toUpperCase();
        const warning = /^(DELETE|TRUNCATE|DROP|ALTER)$/.test(type) ? '危险操作：可能永久删除或修改数据库对象，无法通过界面撤销。' : '该操作会修改数据库。';
        if (!await confirmAction(`${warning}\n\n${String(error.data.sql || sql)}\n\n确认执行${type}？`)) return null;
        confirmed = true;
        version = error.data.data_source_version;
      }
    }
  }
  async function saveObjectDdl() {
    const object = state.object;
    if (!object || state.objectBusy || state.loadingObjects || state.running) return;
    const detail = object.detail;
    if (detail.object_type !== 'VIEW') return;
    const sql = $('#dbwDdlEditor').value.trim();
    if (!sql) {
      $('#dbwDdlStatus').textContent = '创建脚本不能为空';
      return;
    }

    state.objectBusy = true;
    $('#dbwSaveDdl').disabled = true;
    $('#dbwDatabase').disabled = true;
    $('#dbwDdlStatus').textContent = '保存中…';
    let executionCompleted = false;
    try {
      const result = await executeDdlWithConfirmation(state.database, sql);
      if (!result) {
        $('#dbwDdlStatus').textContent = '已取消保存';
        return;
      }
      executionCompleted = true;
      const updated = await postApi('/myai/apijson/manager/r/02', {
        database: state.database, name: detail.name, object_type: detail.object_type, refresh: true,
      });
      if (updated.object_type === 'VIEW') updated.ddl = await formatViewDdl(updated.ddl);
      updated.ddl = makeReplaceableDdl(updated.object_type, updated.ddl);
      state.selectedObject = `${updated.object_type === 'VIEW' ? 'views' : 'routines'}:${updated.name}`;
      showObject(updated);
      renderObjects();
      $('#dbwDdlStatus').textContent = result.cache_warning || `保存成功 · ${result.duration_ms || 0} ms`;
    } catch (error) {
      if (error.data?.restored) {
        if (error.data.recovery_ddl) detail.ddl = error.data.recovery_ddl;
        $('#dbwDdlStatus').textContent = '新脚本失败，旧过程已恢复';
        await setObjectStatus(`新脚本创建失败，旧过程已自动恢复。编辑框仍保留本次修改，可修正后重试。\n${error.message}`, true);
      } else if (error.data?.partial) {
        $('#dbwDdlStatus').textContent = '自动恢复失败，请人工检查';
        await setObjectStatus(`${error.message}\n\n旧过程脚本，可用于手动恢复：\n${error.data.recovery_ddl || ''}`, true);
      } else if (executionCompleted) {
        $('#dbwDdlStatus').textContent = '脚本已执行，刷新对象信息失败';
        await setObjectStatus(`脚本已执行，但重新读取对象信息失败。\n${error.message}`, true);
      } else {
        $('#dbwDdlStatus').textContent = '保存失败';
        await setObjectStatus(error.message, true);
      }
    } finally {
      state.objectBusy = false;
      $('#dbwSaveDdl').disabled = false;
      $('#dbwDatabase').disabled = state.loadingObjects;
    }
  }
  async function confirmMetadataRefresh() {
    if (state.object?.detail.object_type !== 'TABLE') return true;
    if (JSON.stringify(objectPayload()) === state.object.originalPayload) return true;
    return confirmAction('刷新将丢弃当前未保存的表结构修改，确认继续？');
  }
  async function refreshObject() {
    if (!state.object || state.objectBusy || state.loadingObjects || !await confirmMetadataRefresh()) return;
    const detail = state.object.detail;
    await openObject({name: detail.name, type: detail.object_type}, true);
  }
  async function refreshObjects() {
    if (state.loadingObjects || state.objectBusy) return;
    const detail = $('#dbwObjectEditor').hidden ? null : state.object?.detail;
    if (detail && !await confirmMetadataRefresh()) return;
    if (!await loadObjects(true) || !detail) return;
    const exists = Object.values(state.objects).some(items => items.some(item => item.name === detail.name && (item.type === detail.object_type || (item.type === 'BASE TABLE' && detail.object_type === 'TABLE'))));
    if (exists) await openObject({name: detail.name, type: detail.object_type});
    else {
      state.object = null;
      $('#dbwObjectEditor').hidden = true;
      $('#dbwQueryWorkspace').hidden = false;
    }
  }
  async function applySchema() {
    if (!state.object || state.object.detail.object_type !== 'TABLE' || state.objectBusy || state.loadingObjects) return;
    state.objectBusy = true;
    $('#dbwApplySchema').disabled = true;
    $('#dbwRefreshObject').disabled = true;
    $('#dbwDatabase').disabled = true;
    const proposed = objectPayload();
    const database = state.database;
    const table = state.object.detail.name;
    try {
      let confirmed = false;
      let result;
      while (true) {
        try {
          result = await postApi('/myai/apijson/manager/r/05', {
            database, table, proposed, confirm_write: confirmed,
          });
          break;
        } catch (error) {
          if (error.status !== 409 || !error.data?.requires_confirmation || confirmed) throw error;
          const drops = proposed.columns.filter(column => column.deleted).length;
          const addsConstraints = proposed.add_constraints.length > 0 || proposed.add_indexes.some(index => index.unique);
          const warning = [
            drops && '删除字段会永久丢失该字段的数据。',
            addsConstraints && '新增主键、唯一性或外键约束会检查已有数据；数据不满足约束时，DDL会失败。多条DDL无法统一回滚。',
          ].filter(Boolean).join('\n\n');
          const script = String(error.data.sql || '');
          if (!await confirmAction(`确认向${database.toUpperCase()}应用以下表结构修改？${warning}\n\n${script}`)) {
            setObjectStatus('结构修改已取消');
            return;
          }
          confirmed = true;
        }
      }
      const newName = proposed.name;
      state.selectedObject = `tables:${newName}`;
      const messages = [result.message || '表结构已更新', result.cache_warning];
      if (!await loadObjects(false, {showDialog: false})) {
        messages.push('对象列表刷新失败，请手动刷新');
      }
      try {
        const detail = await postApi('/myai/apijson/manager/r/02', {
          database, name: newName, object_type: 'TABLE',
        });
        showObject(detail);
      } catch (error) {
        messages.push(`对象详情刷新失败，请手动刷新：${error.message}`);
      }
      workbenchDialog(messages.filter(Boolean).join('\n'), {
        title: result.affected_statements === 0 ? '提示' : '保存成功',
      });
      return;
    } catch (error) {
      setObjectStatus(error.data?.partial ? `部分DDL已执行（${error.data.affected_statements || 0}条）；请刷新确认当前结构。\n${error.message}` : error.message, true);
    } finally {
      state.objectBusy = false;
      $('#dbwApplySchema').disabled = false;
      $('#dbwRefreshObject').disabled = false;
      $('#dbwDatabase').disabled = state.loadingObjects;
    }
  }
  function visibleQueryIndexes(widths, available, activeIndex, gap) {
    const visible = [];
    let used = 0;
    widths.forEach((width, index) => {
      if (used + (visible.length ? gap : 0) + width <= available) {
        used += (visible.length ? gap : 0) + width;
        visible.push(index);
      }
    });
    if (activeIndex >= 0 && !visible.includes(activeIndex)) {
      while (visible.length && used + gap + widths[activeIndex] > available) {
        used -= widths[visible.pop()] + (visible.length ? gap : 0);
      }
      visible.push(activeIndex);
    }
    return visible.sort((a, b) => a - b);
  }
  const overflowButton = $('#dbwQueryOverflow');
  const overflowMenu = $('#dbwQueryOverflowMenu');
  function hideQueryOverflow() {
    overflowMenu.hidden = true;
    overflowButton.setAttribute('aria-expanded', 'false');
  }
  function selectQuery(query) {
    activeQuery().sql = $('#dbwSql').value;
    state.activeId = query.id;
    $('#dbwSql').value = query.sql;
    hideQueryOverflow();
    renderQueryTabs();
    paintEditor();
    renderResult();
  }
  function layoutQueryTabs() {
    const tabs = $('#dbwQueryTabs');
    if (!tabs.clientWidth) return;
    hideQueryOverflow();
    const wrappers = [...tabs.querySelectorAll(':scope > .dbw-query-tab-wrap')];
    wrappers.forEach(node => { node.hidden = false; });
    overflowButton.hidden = true;
    const widths = wrappers.map(node => node.getBoundingClientRect().width);
    const style = getComputedStyle(tabs);
    const gap = parseFloat(style.columnGap) || 0;
    const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    const total = widths.reduce((sum, width) => sum + width, 0) + Math.max(0, widths.length - 1) * gap;
    if (total <= tabs.clientWidth - padding) return;
    overflowButton.hidden = false;
    const visible = visibleQueryIndexes(widths, tabs.clientWidth - padding, state.queries.findIndex(query => query.id === state.activeId), gap);
    overflowMenu.replaceChildren();
    wrappers.forEach((node, index) => {
      node.hidden = !visible.includes(index);
      if (!node.hidden) return;
      const query = state.queries[index];
      const item = document.createElement('button');
      item.type = 'button';
      item.setAttribute('role', 'menuitem');
      item.textContent = query.name;
      item.title = query.name;
      item.addEventListener('click', () => {
        selectQuery(query);
        tabs.querySelector('.is-active').focus();
      });
      overflowMenu.append(item);
    });
  }
  overflowButton.addEventListener('click', () => {
    if (!overflowMenu.hidden) { hideQueryOverflow(); return; }
    hideQueryMenu();
    overflowMenu.hidden = false;
    overflowButton.setAttribute('aria-expanded', 'true');
    const anchor = overflowButton.getBoundingClientRect();
    overflowMenu.style.left = `${Math.max(8, Math.min(anchor.right - overflowMenu.offsetWidth, window.innerWidth - overflowMenu.offsetWidth - 8))}px`;
    overflowMenu.style.top = `${Math.max(8, Math.min(anchor.bottom + 6, window.innerHeight - overflowMenu.offsetHeight - 8))}px`;
    overflowMenu.querySelector('button')?.focus();
  });
  overflowMenu.addEventListener('keydown', event => {
    const items = [...overflowMenu.querySelectorAll('button')];
    const index = items.indexOf(document.activeElement);
    if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      items[next]?.focus();
    }
  });
  document.addEventListener('pointerdown', event => {
    if (!overflowMenu.contains(event.target) && !overflowButton.contains(event.target)) hideQueryOverflow();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !overflowMenu.hidden) { hideQueryOverflow(); overflowButton.focus(); }
  });
  new ResizeObserver(layoutQueryTabs).observe($('.dbw-query-bar'));
  function renderQueryTabs() {
    const tabs = $('#dbwQueryTabs');
    tabs.replaceChildren();
    state.queries.forEach(query => {
      const wrapper = document.createElement('div');
      wrapper.className = 'dbw-query-tab-wrap';
      wrapper.classList.toggle('is-pinned', Boolean(query.pinned));
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.className = 'dbw-query-tab';
      tab.dataset.glassTabKey = query.id;
      tab.classList.toggle('is-active', query.id === state.activeId);
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', String(query.id === state.activeId));
      const dot = document.createElement('span');
      dot.className = 'dbw-query-tab-dot';
      dot.setAttribute('aria-hidden', 'true');
      const label = document.createElement('span');
      label.className = 'dbw-query-tab-label';
      label.textContent = query.name;
      tab.title = query.name;
      tab.append(dot, label);
      tab.addEventListener('click', () => {
        selectQuery(query);
      });
      tab.addEventListener('contextmenu', event => showQueryMenu(event, query));
      tab.addEventListener('keydown', event => {
        if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) showQueryMenu(event, query, true);
      });
      const close = document.createElement('button');
      close.type = 'button';
      close.className = 'dbw-query-close';
      close.setAttribute('aria-label', `关闭${query.name}`);
      close.title = `关闭${query.name}`;
      close.textContent = '×';
      close.addEventListener('click', () => closeQuery(query.id));
      wrapper.append(tab, close);
      tabs.append(wrapper);
    });
    layoutQueryTabs();
    workspace.changed();
  }
  const queryMenu = $('#dbwQueryMenu');
  function hideQueryMenu() { queryMenu.hidden = true; }
  function showQueryMenu(event, query, keyboard = false) {
    event.preventDefault();
    hideQueryMenu();
    const pinAction = queryMenu.querySelector('[data-query-action="pin"]');
    pinAction.textContent = query.pinned ? '取消置顶' : '置顶查询';
    queryMenu.hidden = false;
    const anchor = event.currentTarget.getBoundingClientRect();
    const x = keyboard ? anchor.left : event.clientX;
    const y = keyboard ? anchor.bottom : event.clientY;
    queryMenu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - queryMenu.offsetWidth - 8))}px`;
    queryMenu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - queryMenu.offsetHeight - 8))}px`;
    queryMenu.querySelector('[data-query-action="rename"]').onclick = async () => {
      hideQueryMenu();
      const value = await workbenchDialog('请输入新的查询名称', {input: true, confirm: true, value: query.name, title: '修改名称'});
      if (typeof value !== 'string') return;
      const name = value.trim();
      if (!name) { await workbenchDialog('查询名称不能为空', {error: true}); return; }
      if (name.length > 100) { await workbenchDialog('查询名称不能超过100个字符', {error: true}); return; }
      query.name = name;
      renderQueryTabs();
    };
    pinAction.onclick = () => {
      hideQueryMenu();
      query.pinned = !query.pinned;
      state.queries.sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
      renderQueryTabs();
    };
    queryMenu.querySelector('[data-query-action="rename"]').focus();
  }
  document.addEventListener('pointerdown', event => {
    if (!queryMenu.hidden && !queryMenu.contains(event.target)) hideQueryMenu();
  });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') hideQueryMenu(); });
  async function closeQuery(id) {
    if (state.running) { setStatus('请等待当前查询或数据保存完成后关闭页签'); return; }
    const index = state.queries.findIndex(query => query.id === id);
    if (index < 0) return;
    const query = state.queries[index];
    const hasPendingEdits = query.result && pendingEditCount(query.result);
    const message = hasPendingEdits
      ? `关闭${query.name}将丢弃未保存的数据修改，确认关闭？`
      : `确认关闭并删除查询页签“${query.name}”吗？`;
    if (!await confirmAction(message)) return;
    if (state.running || !state.queries.includes(query)) return;
    activeQuery().sql = $('#dbwSql').value;
    state.queries.splice(index, 1);
    if (!state.queries.length) {
      const nextId = state.nextId++;
      state.queries.push({id: nextId, name: `查询${nextId}`, sql: ''});
    }
    if (state.activeId === id) {
      state.activeId = state.queries[Math.min(index, state.queries.length - 1)].id;
      $('#dbwSql').value = activeQuery().sql;
      paintEditor();
      renderResult();
    }
    renderQueryTabs();
    setStatus(`已关闭${query.name}`);
  }
  function displayValue(value) {
    if (value == null) return '';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
  }
  function compareValues(left, right) {
    if (left == null) return right == null ? 0 : 1;
    if (right == null) return -1;
    const a = typeof left === 'number' ? left : String(left).trim() ? Number(left) : NaN;
    const b = typeof right === 'number' ? right : String(right).trim() ? Number(right) : NaN;
    if (Number.isFinite(a) && Number.isFinite(b)) return a - b;
    return displayValue(left).localeCompare(displayValue(right), undefined, {numeric: true, sensitivity: 'base'});
  }
  function rowValue(row, name) {
    if (Object.prototype.hasOwnProperty.call(row, name)) return row[name];
    const key = Object.keys(row).find(value => value.toLocaleLowerCase() === String(name).toLocaleLowerCase());
    return key === undefined ? undefined : row[key];
  }
  function columnEditInfo(editability, name) {
    return (editability?.columns || []).find(column => column.result_name.toLocaleLowerCase() === String(name).toLocaleLowerCase());
  }
  function rowHasEditKey(row, editability) {
    return Boolean(editability?.key_result_columns?.length)
      && editability.key_result_columns.every(column => rowValue(row, column) !== null && rowValue(row, column) !== undefined);
  }
  let activeCellEditorCommit = null;
  function commitCellEdit(result, rowIndex, row, resultColumn, sourceColumn, original, entered) {
    const value = entered === '\\N' ? null : entered;
    if (row.__dbwNew === true) {
      row[resultColumn] = value;
      return;
    }
    result.pendingChanges ||= Object.create(null);
    const rowChanges = result.pendingChanges[rowIndex] ||= Object.create(null);
    if (value === original || (value !== null && original !== null && displayValue(value) === displayValue(original))) {
      delete rowChanges[resultColumn];
      if (!Object.keys(rowChanges).length) delete result.pendingChanges[rowIndex];
    } else {
      rowChanges[resultColumn] = {sourceColumn, original, value};
    }
  }
  async function expandCellEditor(result, rowIndex, row, resultColumn, sourceColumn, value, editable) {
    const original = row.__dbwNew === true
      ? rowValue(row, resultColumn)
      : result.pendingChanges?.[rowIndex]?.[resultColumn]?.original ?? rowValue(row, resultColumn);
    const content = value == null ? 'NULL' : displayValue(value);
    const entered = await workbenchDialog(`单元格内容${editable ? '，修改后点击确定暂存' : ''}`, {
      textarea: true, confirm: editable, value: content, title: `查看/编辑：${resultColumn}`,
    });
    if (!editable || entered === false || entered === null) return;
    commitCellEdit(result, rowIndex, row, resultColumn, sourceColumn, original, entered);
    renderResult();
  }
  function stageCellEdit(td, result, rowIndex, row, resultColumn, sourceColumn, displayed) {
    if (td.querySelector('.dbw-cell-editor')) return;
    const newRow = row.__dbwNew === true;
    const existing = result.pendingChanges?.[rowIndex]?.[resultColumn];
    const original = existing ? existing.original : rowValue(row, resultColumn);
    const input = document.createElement('input');
    input.className = 'dbw-cell-editor';
    input.value = displayed == null ? '' : displayValue(displayed);
    input.placeholder = '输入 \\N设为空值';
    input.setAttribute('aria-label', `编辑${resultColumn}`);
    let finished = false;
    const finish = (commit, rerender = true) => {
      if (finished) return;
      finished = true;
      activeCellEditorCommit = null;
      if (commit) {
        commitCellEdit(result, rowIndex, row, resultColumn, sourceColumn, original, input.value);
      }
      input.remove();
      td.classList.remove('is-editing');
      if (rerender) renderResult();
    };
    activeCellEditorCommit = () => finish(true, false);
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); input.blur(); }
      if (event.key === 'Escape') { event.preventDefault(); finish(false); }
    });
    input.addEventListener('blur', () => finish(true));
    // Keep the original content in layout so automatic column widths do not change.
    td.classList.add('is-editing');
    td.append(input);
    input.focus();
    input.select();
  }
  function pendingEditCount(result) {
    return Object.values(result?.pendingChanges || {}).reduce((count, changes) => count + Object.keys(changes).length, 0)
      + (result?.pendingInserts?.length || 0) + (result?.pendingDeletes?.length || 0);
  }
  function updateDeleteRowButton(result) {
    const button = $('#dbwDeleteResultRow');
    const selectedIndexes = (result?.selectedRowIndexes || (Number.isInteger(result?.selectedRowIndex) ? [result.selectedRowIndex] : []))
      .filter(index => Number.isInteger(index) && result.rows[index]);
    const deletableIndexes = selectedIndexes.filter(index => rowHasEditKey(result.rows[index], result.editability || {}));
    const canDelete = Boolean(result?.editability?.can_delete && deletableIndexes.length);
    const unavailable = state.running
      ? '查询或保存正在进行，请稍后再试。'
      : !result?.editability?.can_delete
        ? '当前查询结果未包含主键或唯一键，无法安全删除。'
        : !selectedIndexes.length
          ? '请先单击选择要删除的行。'
          : !deletableIndexes.length
            ? '所选行缺少有效的主键或唯一键，无法安全删除。'
            : '';
    const pending = canDelete && deletableIndexes.every(index => (result.pendingDeletes || []).includes(index));
    button.textContent = deletableIndexes.length > 1 ? `${pending ? '恢复' : '删除'} ${deletableIndexes.length}行` : pending ? '恢复' : '删除';
    button.disabled = false;
    button.setAttribute('aria-disabled', String(Boolean(unavailable)));
    button.title = unavailable || (pending ? `恢复所选${deletableIndexes.length}行` : `暂存删除所选${deletableIndexes.length}行`);
  }
  function updateResultActions(result) {
    const addButton = $('#dbwAddResultRow');
    const addUnavailable = state.running
      ? '查询或保存正在进行，请稍后再试。'
      : !result?.editability?.can_insert
        ? '当前查询结果没有可手动填写的字段，无法新增行。'
        : '';
    addButton.disabled = false;
    addButton.setAttribute('aria-disabled', String(Boolean(addUnavailable)));
    addButton.title = addUnavailable;
    const saveButton = $('#dbwSaveRows');
    const saveUnavailable = state.running
      ? '查询或保存正在进行，请稍后再试。'
      : !pendingEditCount(result)
        ? '请先新增、修改或标记删除数据行。'
        : '';
    saveButton.disabled = false;
    saveButton.setAttribute('aria-disabled', String(Boolean(saveUnavailable)));
    saveButton.title = saveUnavailable;
    updateDeleteRowButton(result);
  }
  function selectResultRows(result, index, event, visibleIndexes) {
    const selected = new Set(result.selectedRowIndexes || (Number.isInteger(result.selectedRowIndex) ? [result.selectedRowIndex] : []));
    if (event.shiftKey && Number.isInteger(result.selectedRowIndex)) {
      const anchor = visibleIndexes.indexOf(result.selectedRowIndex);
      const target = visibleIndexes.indexOf(index);
      if (anchor >= 0 && target >= 0) {
        for (const rowIndex of visibleIndexes.slice(Math.min(anchor, target), Math.max(anchor, target) + 1)) selected.add(rowIndex);
      }
    } else if (event.ctrlKey || event.metaKey) {
      selected.has(index) ? selected.delete(index) : selected.add(index);
      result.selectedRowIndex = index;
    } else {
      selected.clear();
      selected.add(index);
      result.selectedRowIndex = index;
    }
    result.selectedRowIndexes = [...selected].sort((a, b) => a - b);
    return selected;
  }
  let resultGrid = null;
  function resultRowHeight() {
    return Math.max(32, Math.ceil(state.resultFontSize * 1.2) + 15);
  }
  function updateResultPagination(result) {
    $('#dbwResultPagination').hidden = !result?.hasMore;
    if (!result?.hasMore) return;
    const more = $('#dbwLoadMoreRows');
    const all = $('#dbwLoadAllRows');
    more.textContent = result.loading ? '正在加载…' : `${result.error ? '重试' : '继续'}加载${result.pageSize}行`;
    more.disabled = state.running || result.loadingAll;
    all.hidden = !isReadOnlySql(result.sql);
    all.textContent = result.loadingAll ? '停止加载' : '查看全部';
    all.disabled = state.running && !result.loadingAll;
  }
  function applyResultColumnWidths(table, widths) {
    const colgroup = document.createElement('colgroup');
    widths.forEach(width => {
      const col = document.createElement('col');
      col.style.width = `${width}px`;
      colgroup.append(col);
    });
    table.style.tableLayout = 'fixed';
    table.style.width = `${widths.reduce((sum, width) => sum + width, 0)}px`;
    table.style.minWidth = '0';
    table.prepend(colgroup);
  }
  function lockResultColumnWidths(grid) {
    if (grid.result.columnWidths) return;
    const widths = [...grid.table.querySelectorAll('thead th')].map(cell => cell.offsetWidth);
    if (!widths.every(Boolean)) return;
    grid.result.columnWidths = widths;
    applyResultColumnWidths(grid.table, widths);
  }
  function addResultColumnResize(th, table, result, columnIndex) {
    const handle = document.createElement('span');
    handle.className = 'dbw-result-column-resize';
    handle.setAttribute('aria-hidden', 'true');
    let startX;
    let startWidth;
    handle.addEventListener('pointerdown', event => {
      if (event.button !== 0 || !event.isPrimary) return;
      lockResultColumnWidths({table, result});
      if (!result.columnWidths) return;
      event.preventDefault();
      startX = event.clientX;
      startWidth = result.columnWidths[columnIndex];
      handle.setPointerCapture(event.pointerId);
    });
    handle.addEventListener('pointermove', event => {
      if (!handle.hasPointerCapture(event.pointerId)) return;
      const width = Math.max(64, Math.round(startWidth + event.clientX - startX));
      const widths = result.columnWidths;
      widths[columnIndex] = width;
      table.firstElementChild.children[columnIndex].style.width = `${width}px`;
      table.style.width = `${widths.reduce((sum, value) => sum + value, 0)}px`;
    });
    th.append(handle);
  }
  function handleResultCell(grid, event) {
    const cell = event.target.closest('td');
    const tr = cell?.parentElement;
    if (!tr || tr.parentElement !== grid.body || tr.classList.contains('dbw-result-spacer')) return;
    const {result} = grid;
    const index = Number(tr.dataset.dbwRowIndex ?? -1);
    const expand = event.target.closest('.dbw-cell-expand');
    if (event.type === 'click' && !expand) {
      if (index < 0 || event.target.closest('button,input')) return;
      const orderedIndexes = event.shiftKey ? grid.rows.map(item => item.index) : [];
      grid.selected = selectResultRows(result, index, event, orderedIndexes);
      grid.mounted.forEach(node => node.classList.toggle('is-selected', grid.selected.has(Number(node.dataset.dbwRowIndex))));
      updateDeleteRowButton(result);
      return;
    }
    const columnIndex = cell.cellIndex - 1;
    const editable = cell.classList.contains('dbw-cell-editable');
    if (columnIndex < 0 || (event.type === 'dblclick' && (expand || !editable))) return;
    const row = index < 0 ? result.pendingInserts[Number(tr.dataset.dbwNewIndex)] : result.rows[index];
    if (!row) return;
    const column = result.columns[columnIndex];
    const mapping = grid.mappings[columnIndex];
    const pending = result.pendingChanges?.[index]?.[column];
    const value = pending ? pending.value : row[column];
    if (expand) expandCellEditor(result, index, row, column, mapping?.source_name, value, editable);
    else stageCellEdit(cell, result, index, row, column, mapping.source_name, value);
  }
  function createResultGrid(result) {
    const table = document.createElement('table');
    table.className = 'dbw-result-table';
    if (result.columnWidths) applyResultColumnWidths(table, result.columnWidths);
    const head = table.createTHead();
    const headRow = head.insertRow();
    headRow.setAttribute('aria-rowindex', '1');
    const rowNumberHeader = document.createElement('th');
    rowNumberHeader.className = 'dbw-row-number';
    rowNumberHeader.textContent = '行号';
    headRow.append(rowNumberHeader);
    const headers = result.columns.map((column, index) => {
      const th = document.createElement('th');
      const sort = document.createElement('button');
      sort.type = 'button';
      sort.textContent = column;
      sort.addEventListener('click', () => sortResultBy(result, column, result.sortColumn === column ? -result.sortDirection : 1));
      th.addEventListener('contextmenu', event => {
        event.preventDefault();
        showResultHeaderMenu(event, result, column);
      });
      th.append(sort);
      addResultColumnResize(th, table, result, index + 1);
      headRow.append(th);
      return sort;
    });
    const body = table.createTBody();
    const spacers = [0, 1].map(() => {
      const tr = body.insertRow();
      tr.className = 'dbw-result-spacer';
      tr.setAttribute('aria-hidden', 'true');
      tr.insertCell().colSpan = result.columns.length + 1;
      return tr;
    });
    const grid = {result, table, headers, body, spacers, mounted: new Map(), mappings: [], rows: []};
    body.addEventListener('click', event => handleResultCell(grid, event));
    body.addEventListener('dblclick', event => handleResultCell(grid, event));
    return grid;
  }
  function paintResultRow(grid, tr, item, displayIndex) {
    const {row, index, newIndex} = item;
    const {result} = grid;
    const editability = result.editability;
    const rowNumber = tr.cells[0];
    rowNumber.textContent = String(displayIndex + 1);
    tr.setAttribute('aria-rowindex', String(displayIndex + 2));
    if (index < 0) tr.dataset.dbwNewIndex = String(newIndex);
    else tr.dataset.dbwRowIndex = String(index);
    tr.classList.toggle('dbw-new-row', index < 0);
    tr.classList.toggle('is-selected', grid.selected.has(index));
    const deleted = grid.deleted.has(index);
    tr.classList.toggle('is-pending-delete', deleted);
    const canUpdate = index >= 0 && editability?.can_update && !deleted && rowHasEditKey(row, editability);
    result.columns.forEach((column, columnIndex) => {
      const td = tr.cells[columnIndex + 1];
      const valueNode = td.firstElementChild;
      const expand = valueNode.nextElementSibling;
      const pending = index < 0 ? null : result.pendingChanges?.[index]?.[column];
      const value = pending ? pending.value : row[column];
      const text = value == null ? 'NULL' : displayValue(value);
      if (valueNode.textContent !== text) valueNode.textContent = text;
      const mapping = grid.mappings[columnIndex];
      const editable = Boolean(editability?.editable && mapping?.editable
        && (index < 0 ? editability.can_insert && mapping.insertable : canUpdate));
      td.classList.toggle('dbw-null', value == null);
      td.classList.toggle('dbw-cell-editable', editable);
      td.classList.toggle('is-pending', editable && Boolean(pending));
      const title = editable ? `${text} · 双击编辑` : text;
      if (td.title !== title) td.title = title;
      const expandTitle = editable ? '展开并编辑单元格内容' : '展开单元格内容';
      if (expand.title !== expandTitle) {
        expand.title = expandTitle;
        expand.setAttribute('aria-label', `${editable ? '展开并编辑' : '展开'} ${column}单元格内容`);
      }
    });
  }
  function renderResultRows(updatedRows, refresh = false, targetScrollTop) {
    const grid = resultGrid;
    const content = $('#dbwResultContent');
    if (!grid || !content.clientHeight) return;
    const height = resultRowHeight();
    const first = Math.max(0, Math.min(grid.rows.length - 1, Math.floor((targetScrollTop ?? content.scrollTop) / height)));
    // Align windows to pairs so the alternating row colors stay stable.
    const start = Math.floor(Math.max(0, first - 4) / 2) * 2;
    const end = Math.min(grid.rows.length, first + Math.ceil(content.clientHeight / height) + 5);
    if (!refresh && height === grid.rowHeight && start === grid.start && end === grid.end && grid.rowCount === grid.rows.length) return;
    const visible = grid.rows.slice(start, end);
    const retain = new Set(visible.map(item => item.row));
    for (const [row, tr] of grid.mounted) {
      if (retain.has(row)) continue;
      if (activeCellEditorCommit && tr.contains(document.activeElement)) {
        activeCellEditorCommit();
        updateResultActions(grid.result);
      }
      tr.remove();
      grid.mounted.delete(row);
    }
    const [top, bottom] = grid.spacers;
    top.style.height = `${start * height}px`;
    bottom.style.height = `${(grid.rows.length - end) * height}px`;
    let next = top.nextElementSibling;
    visible.forEach((item, i) => {
      let tr = grid.mounted.get(item.row);
      const isNew = !tr;
      if (isNew) {
        tr = document.createElement('tr');
        tr.insertCell().className = 'dbw-row-number';
        for (const column of grid.result.columns) {
          const td = tr.insertCell();
          td.className = 'dbw-cell-has-expand';
          const value = document.createElement('span');
          value.className = 'dbw-cell-value';
          const expand = document.createElement('button');
          expand.type = 'button';
          expand.className = 'dbw-cell-expand';
          expand.textContent = '…';
          td.append(value, expand);
        }
        grid.mounted.set(item.row, tr);
      }
      if (isNew || refresh) paintResultRow(grid, tr, item, start + i);
      if (tr !== next) grid.body.insertBefore(tr, next);
      next = tr.nextElementSibling;
      if (updatedRows?.has(item.row)) window.ManagerActionFeedback?.updatedRow(tr);
    });
    grid.start = start;
    grid.end = end;
    grid.rowHeight = height;
    grid.rowCount = grid.rows.length;
  }
  function renderResult(updatedRows, appendedRows) {
    tableActions.syncExportButtons();
    const result = activeQuery().result;
    const content = $('#dbwResultContent');
    const count = $('#dbwResultCount');
    const editability = result?.editability;
    const editabilityLabel = $('#dbwEditability');
    editabilityLabel.hidden = !result?.columns.length;
    editabilityLabel.textContent = result?.editabilityLoading
      ? '正在检查结果是否可编辑…'
      : editability?.editable
        ? editability.can_update
          ? '存在主键，支持双击编辑、新增、修改和删除'
          : '无唯一主键，支持新增，不支持修改或者删除'
        : editability?.reason || '当前结果只读';
    editabilityLabel.classList.toggle('is-editable', Boolean(editability?.editable && editability.can_update));
    editabilityLabel.classList.toggle('is-no-primary-key', Boolean(editability?.editable && !editability.can_update));
    $('#dbwEditActions').hidden = !editability?.editable;
    updateResultActions(result);
    updateResultPagination(result);
    if (!result?.columns.length) {
      resultGrid = null;
      count.textContent = '';
      const empty = document.createElement('div');
      empty.className = 'dbw-result-empty';
      if (!result) {
        empty.innerHTML = '<span class="dbw-result-empty-icon">↳</span><strong>查询结果将在这里显示</strong><span>从左侧选择表或视图，或输入SQL后运行</span>';
      } else {
        const strong = document.createElement('strong');
        strong.textContent = result.ddl ? `${result.ddl.message} · ${result.durationMs} ms` : '该语句不返回结果集';
        empty.append(strong);
        if (result.ddl) {
          empty.setAttribute('role', 'status');
          if (result.ddl.warning) {
            const warning = document.createElement('span');
            warning.textContent = result.ddl.warning;
            empty.append(warning);
          }
        }
      }
      content.replaceChildren(empty);
      return;
    }
    count.textContent = Number.isFinite(result.totalCount) ? `已加载${result.rows.length} / 共${result.totalCount}行`
      : result.hasMore ? `已加载${result.rows.length}行` : `${result.rows.length}行`;
    const appendOnly = appendedRows && resultGrid?.result === result && result.sortColumn == null && !result.pendingInserts?.length;
    if (resultGrid?.result !== result) {
      if (activeCellEditorCommit) activeCellEditorCommit();
      resultGrid = createResultGrid(result);
      const empty = document.createElement('div');
      empty.className = 'dbw-empty';
      empty.textContent = '暂无数据';
      resultGrid.empty = empty;
      content.replaceChildren(resultGrid.table, empty);
      content.scrollTop = 0;
      content.scrollLeft = 0;
    }
    const grid = resultGrid;
    if (grid.editability !== editability) {
      grid.editability = editability;
      grid.mappings = result.columns.map(column => columnEditInfo(editability, column));
    }
    grid.headers.forEach((sort, index) => {
      const column = result.columns[index];
      const title = grid.mappings[index]?.description || '';
      const text = `${column}${result.sortColumn === column ? (result.sortDirection === 1 ? '  ↑' : '  ↓') : ''}`;
      if (sort.textContent !== text) sort.textContent = text;
      if (sort.title !== title) sort.title = title;
    });
    grid.selected = new Set(result.selectedRowIndexes || (Number.isInteger(result.selectedRowIndex) ? [result.selectedRowIndex] : []));
    grid.deleted = new Set(result.pendingDeletes || []);
    if (appendOnly) {
      const offset = result.rows.length - appendedRows.length;
      appendedRows.forEach((row, index) => grid.rows.push({row, index: offset + index}));
    } else {
      grid.rows = result.rows.map((row, index) => ({row, index}));
      if (result.sortColumn != null) grid.rows.sort((a, b) =>
        compareValues(a.row[result.sortColumn], b.row[result.sortColumn]) * result.sortDirection || a.index - b.index);
      (result.pendingInserts || []).forEach((row, newIndex) => grid.rows.push({row, index: -1, newIndex}));
    }
    grid.table.setAttribute('aria-rowcount', String(grid.rows.length + 1));
    grid.empty.hidden = Boolean(grid.rows.length);
    renderResultRows(updatedRows, !appendOnly);
    if (grid.end < grid.rows.length && !result.columnWidths) {
      requestAnimationFrame(() => {
        if (resultGrid === grid) lockResultColumnWidths(grid);
      });
    }
  }
  async function saveRows(confirmWrite = false) {
    const result = activeQuery().result;
    if (state.running) {
      await workbenchDialog('查询或保存正在进行，请稍后再试。', {title: '暂不能保存'});
      return;
    }
    if (!result?.editability?.editable) {
      await workbenchDialog('当前查询结果不支持保存数据修改。', {title: '无法保存'});
      return;
    }
    if (!pendingEditCount(result)) {
      await workbenchDialog('请先新增、修改或标记删除数据行。', {title: '暂无待保存内容'});
      return;
    }
    state.running = true;
    updateResultActions(result);
    try {
      const edits = Object.entries(result.pendingChanges || {}).map(([rowIndex, changes]) => {
        const row = result.rows[Number(rowIndex)];
        if ((result.pendingDeletes || []).includes(Number(rowIndex))) return null;
        return {
          key_values: Object.fromEntries(result.editability.key_columns.map((column, index) => [
            column, rowValue(row, result.editability.key_result_columns[index]),
          ])),
          changes: Object.entries(changes).map(([resultColumn, change]) => ({
            column: change.sourceColumn,
            original: change.original,
            value: change.value,
          })),
        };
      }).filter(edit => edit?.changes.length);
      const inserts = (result.pendingInserts || []).map(row => Object.fromEntries(
        result.editability.columns.filter(item => item.insertable).map(item => [item.source_name, row[item.result_name] ?? null]),
      ));
      const deletes = (result.pendingDeletes || []).map(rowIndex => {
        const row = result.rows[rowIndex];
        return {key_values: Object.fromEntries(result.editability.key_columns.map((column, index) => [
          column, rowValue(row, result.editability.key_result_columns[index]),
        ]))};
      });
      let response;
      let confirmed = confirmWrite;
      let dataSourceVersion = pagedResult?.dataSourceVersion;
      while (true) {
        try {
          response = await postApi('/myai/apijson/manager/r/06', {
            database: result.database,
            table: result.editability.table,
            key_columns: result.editability.key_columns,
            edits,
            inserts,
            deletes,
            confirm_write: confirmed,
          });
          break;
        } catch (error) {
          if (error.status !== 409 || !error.data?.requires_confirmation || confirmed) throw error;
          const sql = String(error.data.sql || '').slice(0, 5000);
          if (!await confirmAction(`确认保存新增${inserts.length}行、修改${edits.length}行、删除${deletes.length}行？\n\n${sql}`)) {
            setStatus('数据修改已取消');
            return;
          }
          confirmed = true;
        }
      }
      const updatedRows = new Set();
      const deletedIndexes = new Set(result.pendingDeletes || []);
      Object.entries(result.pendingChanges || {}).forEach(([rowIndex, changes]) => {
        const row = result.rows[Number(rowIndex)];
        if (!deletedIndexes.has(Number(rowIndex))) updatedRows.add(row);
        Object.entries(changes).forEach(([column, change]) => {
          const resultColumn = result.editability.columns.find(item => item.result_name.toLocaleLowerCase() === column.toLocaleLowerCase())?.result_name;
          if (resultColumn) {
            const actual = Object.keys(row).find(key => key.toLocaleLowerCase() === resultColumn.toLocaleLowerCase());
            if (actual) row[actual] = change.value;
          }
        });
      });
      (result.pendingDeletes || []).slice().sort((a, b) => b - a).forEach(rowIndex => result.rows.splice(rowIndex, 1));
      (result.pendingInserts || []).forEach(draft => {
        const row = {};
        result.editability.columns.forEach(item => { row[item.result_name] = draft[item.result_name] ?? null; });
        result.rows.push(row);
        updatedRows.add(row);
      });
      result.pendingChanges = Object.create(null);
      result.pendingInserts = [];
      result.pendingDeletes = [];
      result.selectedRowIndex = null;
      result.selectedRowIndexes = [];
      if (activeQuery().result === result) renderResult(updatedRows);
      setStatus(response.message || '数据行操作已保存');
    } catch (error) {
      setStatus(error.message, true);
    } finally {
      state.running = false;
      updateResultActions(activeQuery().result);
    }
  }
  function sortResultBy(result, column, direction) {
    if (activeCellEditorCommit) activeCellEditorCommit();
    if (resultGrid?.result === result) lockResultColumnWidths(resultGrid);
    result.sortColumn = column;
    result.sortDirection = direction;
    renderResult();
  }
  async function copyResultHeaders(result, currentColumn = null) {
    const columns = result?.columns;
    if (!columns?.length) return;
    const headers = currentColumn === null ? columns : columns.includes(currentColumn) ? [currentColumn] : [];
    if (!headers.length) return;
    try {
      await copyManagerText(headers.join('\t'));
      $('#dbwExportStatus').textContent = currentColumn === null ? '表头已复制' : '当前表头已复制';
    } catch (error) {
      setStatus(`复制表头失败：${error.message}`, true);
    }
  }
  function showResultHeaderMenu(event, result, column) {
    document.querySelector('.dbw-result-header-menu')?.remove();
    const menu = document.createElement('div');
    menu.className = 'dbw-context-menu dbw-result-header-menu';
    menu.setAttribute('role', 'menu');
    menu.style.left = `${event.clientX}px`;
    menu.style.top = `${event.clientY}px`;
    const addAction = (label, action) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('role', 'menuitem');
      button.textContent = label;
      button.addEventListener('click', () => {
        menu.remove();
        action();
      });
      menu.append(button);
    };
    addAction('复制当前表头', () => copyResultHeaders(result, column));
    addAction('复制表头', () => copyResultHeaders(result));
    addAction('正序排列', () => sortResultBy(result, column, 1));
    addAction('倒序排列', () => sortResultBy(result, column, -1));
    document.body.append(menu);
    const bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.max(4, Math.min(event.clientX, window.innerWidth - bounds.width - 4))}px`;
    menu.style.top = `${Math.max(4, Math.min(event.clientY, window.innerHeight - bounds.height - 4))}px`;
    const dismiss = dismissEvent => {
      if (dismissEvent.type === 'keydown' && dismissEvent.key !== 'Escape') return;
      if (dismissEvent.type === 'pointerdown' && menu.contains(dismissEvent.target)) return;
      menu.remove();
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', dismiss);
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', dismiss);
  }
  async function loadAllRows(result) {
    if (state.running || result.loadingAll || !isReadOnlySql(result.sql)) return;
    const pagesPerBatch = Math.floor(2000 / result.pageSize);
    let endPage = (Math.floor(result.page / pagesPerBatch) + 1) * pagesPerBatch;
    result.loadingAll = true;
    updateResultPagination(result);
    try {
      while (result.loadingAll && result.hasMore && activeQuery().result === result) {
        if (result.page === endPage) {
          const loaded = (endPage * result.pageSize).toLocaleString();
          const confirmed = await confirmAction(`已加载到第 ${loaded} 行。是否继续加载接下来的最多 2,000 行？`);
          if (!confirmed || !result.loadingAll || activeQuery().result !== result || state.running) break;
          endPage += pagesPerBatch;
        }
        const previousPage = result.page;
        await runQuery(false, previousPage + 1, endPage - previousPage);
        if (result.page <= previousPage) break;
      }
    } finally {
      result.loadingAll = false;
      if (activeQuery().result === result) updateResultPagination(result);
    }
  }
  function isReadOnlySql(sql) {
    let source = String(sql || '').trimStart();
    while (source) {
      if (source.startsWith('--') || source.startsWith('#')) {
        const end = source.search(/\r?\n/);
        source = end < 0 ? '' : source.slice(end).trimStart();
      } else if (source.startsWith('/*')) {
        const end = source.indexOf('*/', 2);
        if (end < 0) return false;
        source = source.slice(end + 2).trimStart();
      } else {
        break;
      }
    }
    return /^(select|with)\b/i.test(source);
  }
  function createQueryId() {
    const cryptoApi = window.crypto;
    if (cryptoApi?.randomUUID) return cryptoApi.randomUUID().replace(/-/g, '');
    if (cryptoApi?.getRandomValues) {
      return Array.from(cryptoApi.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('');
    }
    return Array.from({length: 32}, () => Math.floor(Math.random() * 16).toString(16)).join('');
  }
  function setRunButton() {
    const button = $('#dbwRunSql');
    const canStop = state.running && state.activeQueryCanStop;
    const label = $('#dbwRunSqlLabel');
    const play = $('#dbwRunSqlPlay');
    const stop = $('#dbwRunSqlStop');
    button.disabled = state.running && (!canStop || state.stopRequested);
    label.textContent = !state.running ? '运行SQL' : canStop ? (state.stopRequested ? '正在停止…' : '停止执行') : '执行中…';
    button.setAttribute('aria-label', label.textContent);
    play.toggleAttribute('hidden', state.running);
    $('#dbwRunSqlLoading').toggleAttribute('hidden', !state.running || canStop);
    stop.toggleAttribute('hidden', !canStop);
  }
  async function stopRunningQuery() {
    const queryId = state.activeQueryId;
    if (!state.running || !state.activeQueryCanStop || !queryId || state.stopRequested) return;
    state.stopRequested = true;
    setRunButton();
    try {
      await postApi('/myai/apijson/manager/common-tools/r/01', {cancel_query_id: queryId});
      if (state.activeQueryId === queryId) setStatus('已发送停止信号，等待查询结束');
    } catch (error) {
      if (state.activeQueryId !== queryId) return;
      state.stopRequested = false;
      setRunButton();
      setStatus(error.message, true);
    }
  }
  async function runQuery(confirmWrite = false, page = 1, pageCount = 1) {
    if (state.running) return;
    const query = activeQuery();
    const pagedResult = page > 1 ? query.result : null;
    const sql = page > 1 ? pagedResult?.sql : selectSql();
    if (!sql) { setStatus('请输入SQL后再运行', true); return; }
    const editor = $('#dbwSql');
    const editorSelection = {
      value: editor.value,
      start: editor.selectionStart,
      end: editor.selectionEnd,
      scrollTop: editor.scrollTop,
    };
    const database = pagedResult?.database || state.database;
    const dataSourceId = pagedResult?.dataSourceId || state.dataSource;
    if (!dataSourceId) { setStatus('请选择业务数据源', true); return; }
    query.sql = $('#dbwSql').value;
    const canStop = isReadOnlySql(sql);
    const queryId = canStop ? createQueryId() : null;
    state.running = true;
    state.activeQueryId = queryId;
    state.activeQueryCanStop = canStop;
    state.stopRequested = false;
    setRunButton();
    updateResultActions(query.result);
    tableActions.syncExportButtons();
    if (pagedResult) {
      pagedResult.loading = true;
      pagedResult.error = '';
    }
    updateResultPagination(query.result);
    try {
      let data;
      let confirmed = confirmWrite;
      let dataSourceVersion = pagedResult?.dataSourceVersion;
      while (true) {
        try {
          const payload = {database, sql, confirm_write: confirmed, page,
            data_source_id: dataSourceId, data_source_version: dataSourceVersion};
          if (canStop) payload.page_size = pagedResult?.pageSize ?? QUERY_PAGE_SIZE;
          if (pageCount > 1) payload.page_count = pageCount;
          if (queryId) payload.query_id = queryId;
          data = await postApi('/myai/apijson/manager/common-tools/r/01', payload);
          break;
        } catch (error) {
          if (error.status !== 409 || !error.data?.requires_confirmation || confirmed) throw error;
          const type = String(error.data.statement_type || 'SQL').toUpperCase();
          const warning = type === 'CALL' ? '存储过程可能修改或删除数据，也可能执行DDL；请确认过程内容及影响。' : /^(DELETE|TRUNCATE|DROP|ALTER)$/.test(type) ? '危险操作：可能永久删除数据或数据库对象，无法通过界面撤销。' : '该操作会修改数据库。';
          const accepted = await confirmAction(`${warning}\n\n${String(error.data.sql || sql)}\n\n确认执行${type}？`);
          if (activeQuery() === query && editor.value === editorSelection.value) {
            editor.focus({preventScroll: true});
            editor.setSelectionRange(editorSelection.start, editorSelection.end);
            editor.scrollTop = editorSelection.scrollTop;
          }
          if (!accepted) {
            setStatus('写操作已取消');
            return;
          }
          confirmed = true;
          dataSourceVersion = error.data.data_source_version;
        }
      }
      if (state.dataSource !== dataSourceId) return;
      const statementType = data.statement_type || '';
      const isDdl = /^(create|alter|drop|truncate)\b/.test(statementType);
      const objectsRefreshed = isDdl && database === state.database ? await loadObjects(false, {showDialog: false}) : null;
      if (activeQuery() === query) $('#dbwExportStatus').textContent = '';
      const rows = Array.isArray(data.rows) ? data.rows : [];
      const columns = Array.isArray(data.columns) ? data.columns : [];
      const pageSize = data.page_size ?? 50;
      if (pagedResult) {
        if (query.result !== pagedResult) return;
        if (pagedResult.pageSize !== pageSize) throw new Error('分页设置已变化，请重新运行查询');
        pagedResult.rows.push(...rows);
        pagedResult.page = page + Math.max(0, Math.ceil(rows.length / pageSize) - 1);
        pagedResult.hasMore = Boolean(data.has_more && rows.length);
        pagedResult.durationMs = data.duration_ms || 0;
        pagedResult.loading = false;
        pagedResult.error = '';
        pagedResult.affectedRows = data.affected_rows || 0;
      } else {
        query.result = {
          rows, columns, sql, database, page, pageSize, totalCount: data.total_count,
          dataSourceId, dataSourceVersion: data.data_source_version,
          durationMs: data.duration_ms || 0, hasMore: Boolean(data.has_more),
          affectedRows: data.affected_rows || 0, sortColumn: null, sortDirection: 1,
          statementType, loading: false, error: '', pendingChanges: Object.create(null),
          editabilityLoading: columns.length > 0,
        };
        if (isDdl) {
          const createMessages = {'create table': '建表成功', 'create view': '视图创建成功', 'create procedure': '存储过程创建成功'};
          query.result.ddl = {
            message: createMessages[statementType] || 'SQL 执行成功',
            warning: [data.cache_warning, objectsRefreshed === false ? '对象列表刷新失败，请手动刷新' : ''].filter(Boolean).join('；'),
          };
        }
        if (columns.length) {
          const result = query.result;
          postApi('/myai/apijson/manager/r/03', {database, sql, columns}).then(editability => {
            if (query.result !== result) return;
            result.editability = editability;
            result.editabilityLoading = false;
            if (activeQuery() === query) renderResult();
          }).catch(() => {
            if (query.result !== result) return;
            result.editability = {editable: false, reason: '当前结果只读'};
            result.editabilityLoading = false;
            if (activeQuery() === query) renderResult();
          });
        }
      }
      if (activeQuery() === query) renderResult(undefined, pagedResult ? rows : null);
      if (page === 1 && columns.length && activeQuery() === query) {
        window.ManagerActionFeedback?.results($('#dbwResultContent'));
      }
      if (!isDdl) {
        const message = columns.length ? `已加载${query.result.rows.length}行 · ${query.result.durationMs} ms` : `执行完成 · 影响${data.affected_rows || 0}行 · ${data.duration_ms || 0} ms`;
        setStatus(message);
      }
    } catch (error) {
      if (pagedResult) {
        pagedResult.loading = false;
        pagedResult.error = error.data?.cancelled ? '' : error.message;
      } else if (!error.data?.cancelled && query.result?.ddl) {
        query.result = null;
        if (activeQuery() === query) renderResult();
      }
      setStatus(error.data?.cancelled ? 'SQL已停止' : error.message, !error.data?.cancelled);
    } finally {
      state.running = false;
      state.activeQueryId = null;
      state.activeQueryCanStop = false;
      state.stopRequested = false;
      setRunButton();
      updateResultActions(activeQuery().result);
      updateResultPagination(activeQuery().result);
      tableActions.syncExportButtons();
    }
  }
  async function formatSql() {
    const query = activeQuery();
    const textarea = $('#dbwSql');
    const source = textarea.value;
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const selected = start !== end && source.slice(start, end).trim() !== '';
    const input = selected ? source.slice(start, end) : source;
    const database = state.database;
    try {
      const data = await postApi('/myai/apijson/manager/common-tools/database/format', {database, sql: input});
      if (state.activeId !== query.id || state.database !== database || textarea.value !== source) {
        setStatus('SQL已变化，未覆盖当前内容，请重新格式化', true);
        return;
      }
      if (selected) {
        const leading = /^\s*/.exec(input)[0];
        const trailing = /\s*$/.exec(input)[0];
        const replacement = leading + data.sql.trim() + trailing;
        textarea.setRangeText(replacement, start, end, 'select');
        query.sql = textarea.value;
        textarea.focus();
        textarea.setSelectionRange(start, start + replacement.length);
        paintEditor();
      } else {
        query.sql = data.sql;
        setEditor(data.sql);
      }
      setStatus(selected ? '选中SQL已格式化' : 'SQL已格式化');
    } catch (error) {
      setStatus(error.message, true);
    }
  }
  function newQuery(notify = true) {
    activeQuery().sql = $('#dbwSql').value;
    const id = state.nextId++;
    state.queries.push({id, name: `查询${id}`, sql: ''});
    state.activeId = id;
    $('#dbwSql').value = '';
    renderQueryTabs();
    paintEditor();
    renderResult();
    if (notify) setStatus('新查询已创建');
  }
  function clearAiSqlStatusPolling() {
    state.aiSqlStatusRequestId += 1;
    if (state.aiSqlStatusTimer) clearTimeout(state.aiSqlStatusTimer);
    state.aiSqlStatusTimer = null;
  }
  function setAiSqlIndexStatus(message, error = false) {
    const status = $('#dbwAiSqlIndexStatus');
    status.textContent = String(message || '');
    status.classList.toggle('is-error', error);
  }
  function closeAiSqlInline() {
    clearAiSqlStatusPolling();
    state.aiSqlRange = null;
    state.aiSqlIndexReady = false;
    $('#dbwAiSqlInline').hidden = true;
    $('#dbwAiSqlQuestion').value = '';
  }
  function resizeAiSqlQuestion() {
    const input = $('#dbwAiSqlQuestion');
    input.style.height = '28px';
    const scrollHeight = input.scrollHeight;
    const height = Math.min(scrollHeight, 90);
    input.style.height = `${height}px`;
    input.style.overflowY = scrollHeight > 90 ? 'auto' : 'hidden';
  }
  function handleAiSqlOutsideClick(event) {
    const panel = $('#dbwAiSqlInline');
    if (event.target.closest?.('#dbwOpenAiSql')) return;
    if (!panel.hidden && !panel.contains(event.target)) closeAiSqlInline();
  }
  async function loadAiSqlIndexStatus(requestId = state.aiSqlStatusRequestId) {
    if ($('#dbwAiSqlInline').hidden || requestId !== state.aiSqlStatusRequestId) return;
    try {
      const status = await postApi('/myai/apijson/manager/r/16/status', {database: state.database});
      if ($('#dbwAiSqlInline').hidden || requestId !== state.aiSqlStatusRequestId) return;
      const ready = status.status === 'ready' && status.can_generate;
      state.aiSqlIndexReady = ready;
      $('#dbwAiSqlRefresh').hidden = status.status !== 'failed';
      if (ready) {
        setAiSqlIndexStatus(`元数据就绪 · ${status.object_count || 0}张表/视图 · ${status.column_count || 0}个字段 · ${status.updated_at || '时间未知'}`);
      } else if (status.status === 'queued' || status.status === 'building') {
        setAiSqlIndexStatus(status.status === 'queued' ? '元数据索引已排队，正在后台构建…' : '正在读取数据库结构并构建向量索引…');
      } else if (status.status === 'stale') {
        setAiSqlIndexStatus(status.error || '结构发生变化，正在刷新索引…');
      } else if (status.status === 'failed') {
        setAiSqlIndexStatus(status.error || '元数据索引失败，可重试刷新。', true);
      } else {
        setAiSqlIndexStatus('正在准备元数据索引…');
      }
      if (['queued', 'building', 'missing', 'stale'].includes(status.status)) {
        state.aiSqlStatusTimer = setTimeout(() => loadAiSqlIndexStatus(requestId), 1200);
      }
    } catch (error) {
      if ($('#dbwAiSqlInline').hidden || requestId !== state.aiSqlStatusRequestId) return;
      state.aiSqlIndexReady = false;
      $('#dbwAiSqlRefresh').hidden = false;
      setAiSqlIndexStatus(error.message, true);
    }
  }
  function openAiSqlInline(offset = $('#dbwSql').selectionStart) {
    if (!$('#dbwAiSqlInline').hidden) return;
    const textarea = $('#dbwSql');
    activeQuery().sql = $('#dbwSql').value;
    state.aiSqlTargetQueryId = state.activeId;
    state.aiSqlIndexReady = false;
    const lineStart = textarea.value.lastIndexOf('\n', offset - 1) + 1;
    const nextLine = textarea.value.indexOf('\n', offset);
    const lineEnd = nextLine < 0 ? textarea.value.length : nextLine;
    state.aiSqlRange = {start: lineStart, end: lineEnd, source: textarea.value};
    const lineIndex = textarea.value.slice(0, lineStart).split('\n').length - 1;
    const style = getComputedStyle(textarea);
    const lineHeight = parseFloat(style.lineHeight) || 20;
    const paddingTop = parseFloat(style.paddingTop) || 11;
    const panel = $('#dbwAiSqlInline');
    const preferredTop = Math.max(0, paddingTop + lineIndex * lineHeight - textarea.scrollTop);
    panel.style.top = `${preferredTop}px`;
    panel.style.left = '62px';
    panel.hidden = false;
    $('#dbwAiSqlRefresh').hidden = true;
    $('#dbwAiSqlQuestion').value = '';
    resizeAiSqlQuestion();
    const editorBody = textarea.closest('.dbw-editor-body');
    const maxTop = Math.max(0, editorBody.clientHeight - panel.offsetHeight - 8);
    if (preferredTop > maxTop) {
      panel.style.top = `${Math.max(0, Math.min(maxTop, preferredTop - panel.offsetHeight - lineHeight))}px`;
    }
    setAiSqlIndexStatus('正在检查元数据索引…');
    const requestId = ++state.aiSqlStatusRequestId;
    loadAiSqlIndexStatus(requestId);
    $('#dbwAiSqlQuestion').focus({preventScroll: true});
  }
  async function generateAiSql() {
    const question = $('#dbwAiSqlQuestion').value.trim();
    if (!question) return;
    if (!state.aiSqlIndexReady) {
      setAiSqlIndexStatus('元数据索引尚未就绪，请稍候再按Enter。', true);
      return;
    }
    $('#dbwAiSqlQuestion').disabled = true;
    const requestId = state.aiSqlStatusRequestId;
    setAiSqlIndexStatus('正在检索表结构并生成SQL…');
    try {
      const result = await postApi('/myai/apijson/manager/r/15', {
        database: state.database, question, query_id: state.aiSqlTargetQueryId,
        context_table: /^(tables|views):/.test(state.selectedObject || '') ? state.selectedObject.slice(state.selectedObject.indexOf(':') + 1) : null,
      });
      if ($('#dbwAiSqlInline').hidden || requestId !== state.aiSqlStatusRequestId) return;
      if (result.clarification) {
        setAiSqlIndexStatus(result.clarification, true);
        return;
      }
      if (!result.can_insert || !result.sql) {
        setAiSqlIndexStatus('没有生成可填入的SQL，请补充需求后重试。', true);
        return;
      }
      const target = state.queries.find(query => query.id === state.aiSqlTargetQueryId);
      if (!target || target.id !== state.activeId || !state.aiSqlRange) {
        setAiSqlIndexStatus('原查询已变化，请重新发起生成。', true);
        return;
      }
      const sql = String(result.sql);
      const {start} = state.aiSqlRange;
      const nextSql = replaceAiSqlLine(target.sql, state.aiSqlRange, sql);
      if (nextSql === null) {
        setAiSqlIndexStatus('触发位置的SQL已变化，请重新发起生成。', true);
        return;
      }
      target.sql = nextSql;
      $('#dbwSql').value = nextSql;
      paintEditor();
      closeAiSqlInline();
      $('#dbwSql').focus();
      $('#dbwSql').setSelectionRange(start, start);
      const commentLine = nextSql.slice(0, start).split('\n').length - 1;
      const lineHeight = parseFloat(getComputedStyle($('#dbwSql')).lineHeight) || 20;
      $('#dbwSql').scrollTop = Math.max(0, commentLine * lineHeight - $('#dbwSql').clientHeight / 3);
      paintEditor();
      setStatus('AI SQL已插入当前查询草稿；确认后再运行');
    } catch (error) {
      setAiSqlIndexStatus(error.message, true);
    } finally {
      $('#dbwAiSqlQuestion').disabled = false;
    }
  }
  async function refreshAiSqlIndex() {
    const requestId = state.aiSqlStatusRequestId;
    $('#dbwAiSqlRefresh').disabled = true;
    state.aiSqlIndexReady = false;
    setAiSqlIndexStatus('正在重新构建元数据索引…');
    try {
      await postApi('/myai/apijson/manager/r/16/refresh', {database: state.database});
      if ($('#dbwAiSqlInline').hidden || requestId !== state.aiSqlStatusRequestId) return;
      setAiSqlIndexStatus('刷新请求已提交，索引就绪后即可生成。');
      await loadAiSqlIndexStatus(requestId);
    } catch (error) {
      if (requestId === state.aiSqlStatusRequestId) setAiSqlIndexStatus(error.message, true);
    } finally {
      $('#dbwAiSqlRefresh').disabled = false;
    }
  }
  async function loadDatabaseWorkbench() {
    closeButtonReady = false;
    syncDatabaseWorkbenchCloseButton();
    try {
      const selector = $('#dbwDatabase');
      const sources = await postApi('/myai/apijson/manager/r/sources', {});
      selector.replaceChildren(new Option('请选择业务数据源', ''),
        ...sources.items.map(item => new Option(item.name, item.id)));
      await workspace.init(managerCurrentUser.username);
      selector.value = state.dataSource;
      if (!selector.value) state.dataSource = '';
      if (!state.dataSource && sources.items.length) await workspace.switchDatabase(sources.items[0].id);
    } catch (error) {
      closeButtonReady = true;
      syncDatabaseWorkbenchCloseButton();
      throw error;
    }
    if (!state.dataSource) {
      $('#dbwConnectionLabel').textContent = '没有可用的业务数据源';
      setConnectionState('未连接', '');
      closeButtonReady = true;
      syncDatabaseWorkbenchCloseButton();
    } else if (!state.objectsLoaded) loadObjects();
    else {
      closeButtonReady = true;
      syncDatabaseWorkbenchCloseButton();
    }
  }

  $('#dbwDatabase').addEventListener('change', async event => {
    if (!event.target.value || !await workspace.switchDatabase(event.target.value)) {
      event.target.value = state.dataSource;
      return;
    }
    state.selectedObject = '';
    state.objects = {tables: [], views: [], routines: []};
    state.objectFilterQuery = null;
    state.objectRenderCounts = {tables: 100, views: 100, routines: 100};
    hideCompletions();
    state.objectsLoaded = false;
    $('#dbwMetadataUpdated').textContent = '';
    state.object = null;
    state.queries.forEach(query => { query.result = null; });
    $('#dbwObjectEditor').hidden = true;
    $('#dbwQueryWorkspace').hidden = false;
    renderResult();
    loadObjects();
  });
  $('#dbwRefreshObjects').addEventListener('click', refreshObjects);
  $('#dbwRefreshObject').addEventListener('click', refreshObject);
  $('#dbwObjectFilter').addEventListener('input', renderObjects);
  const resultContent = $('#dbwResultContent');
  let resultFrame = 0;
  function scheduleResultRows() {
    if (resultFrame || !resultGrid) return;
    resultFrame = requestAnimationFrame(() => {
      resultFrame = 0;
      renderResultRows();
    });
  }
  resultContent.addEventListener('scroll', scheduleResultRows, {passive: true});
  new ResizeObserver(scheduleResultRows).observe(resultContent);
  $('#dbwLoadMoreRows').addEventListener('click', () => {
    const result = activeQuery().result;
    if (result?.hasMore && !result.loadingAll) runQuery(false, result.page + 1);
  });
  $('#dbwLoadAllRows').addEventListener('click', () => {
    const result = activeQuery().result;
    if (!result?.hasMore) return;
    if (result.loadingAll) {
      result.loadingAll = false;
      updateResultPagination(result);
    } else loadAllRows(result);
  });
  $('#dbwRunSql').addEventListener('click', () => {
    if (state.running) {
      if (state.activeQueryCanStop) stopRunningQuery();
      return;
    }
    runQuery();
  });
  $('#dbwRunSql').addEventListener('mousedown', event => event.preventDefault());
  $('#dbwFormatSql').addEventListener('click', formatSql);
  $('#dbwFormatSql').addEventListener('mousedown', event => event.preventDefault());
  $('#dbwNewQuery').addEventListener('click', newQuery);
  $('#dbwOpenAiSql').addEventListener('mousedown', () => {
    state.aiSqlButtonOffset = $('#dbwSql').selectionStart;
  });
  $('#dbwOpenAiSql').addEventListener('click', () => {
    const offset = state.aiSqlButtonOffset ?? $('#dbwSql').selectionStart;
    state.aiSqlButtonOffset = null;
    openAiSqlInline(offset);
  });
  $('#dbwAiSqlQuestion').addEventListener('input', resizeAiSqlQuestion);
  $('#dbwAiSqlQuestion').addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeAiSqlInline();
      $('#dbwSql').focus();
      return;
    }
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      generateAiSql();
    }
  });
  $('#dbwAiSqlRefresh').addEventListener('click', refreshAiSqlIndex);
  $('#dbwObjectBack').addEventListener('click', () => {
    $('#dbwObjectEditor').hidden = true;
    $('#dbwQueryWorkspace').hidden = false;
    $('#dbwSql').focus();
  });
  $('#dbwObjectTabs').addEventListener('click', event => {
    const tab = event.target.closest('[data-object-tab]');
    if (tab && !tab.hidden) {
      setObjectTab(tab.dataset.objectTab);
    }
  });
  $('#dbwObjectSections').addEventListener('click', event => {
    const button = event.target.closest('[data-object-section]');
    if (button) {
      selectObjectSection(button.dataset.objectSection);
      if (button.dataset.objectSection === 'data') loadTableData();
    }
  });
  $('#dbwRefreshTableData').addEventListener('click', () => loadTableData(true));
  $('#dbwTableName').addEventListener('input', () => {
    if (state.object) { state.object.proposed.name = $('#dbwTableName').value; invalidateSchemaPreview(); }
  });
  $('#dbwTableComment').addEventListener('input', () => {
    if (state.object) { state.object.proposed.comment = $('#dbwTableComment').value; invalidateSchemaPreview(); }
  });
  $('#dbwStructureKind').addEventListener('change', updateStructureForm);
  $('#dbwStructureColumnsToggle').addEventListener('click', () => {
    const menu = $('#dbwStructureColumnsMenu');
    const open = menu.hidden;
    menu.hidden = !open;
    $('#dbwStructureColumnsToggle').setAttribute('aria-expanded', String(open));
    if (open) menu.querySelector('.dbw-structure-multi-search')?.focus();
  });
  $('#dbwStructureColumnsMenu').addEventListener('change', event => {
    const checkbox = event.target.closest('input[type="checkbox"]');
    if (!checkbox) return;
    const option = Array.from($('#dbwStructureColumns').options).find(item => item.value === checkbox.value);
    if (option) option.selected = checkbox.checked;
    updateStructureColumnsSummary();
  });
  $('#dbwStructureColumnsMenu').addEventListener('input', event => {
    const search = event.target.closest('.dbw-structure-multi-search');
    if (!search) return;
    const query = search.value.trim().toLocaleLowerCase();
    const options = Array.from($('#dbwStructureColumnsMenu').querySelectorAll('.dbw-structure-multi-option'));
    options.forEach(option => { option.hidden = !option.textContent.toLocaleLowerCase().includes(query); });
    let empty = $('#dbwStructureColumnsMenu').querySelector('.dbw-structure-multi-no-matches');
    if (query && !options.some(option => !option.hidden)) {
      if (!empty) {
        empty = document.createElement('p');
        empty.className = 'dbw-structure-multi-empty dbw-structure-multi-no-matches';
        empty.textContent = '没有匹配字段';
        $('#dbwStructureColumnsMenu').append(empty);
      }
      empty.hidden = false;
    } else if (empty) empty.hidden = true;
  });
  document.addEventListener('click', event => {
    handleAiSqlOutsideClick(event);
    if (!$('#dbwStructureColumnsPicker').contains(event.target)) closeStructureColumnsMenu();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || $('#dbwStructureColumnsMenu').hidden) return;
    closeStructureColumnsMenu();
    $('#dbwStructureColumnsToggle').focus();
  });
  $('#dbwAddStructure').addEventListener('click', addStructureDraft);
  updateStructureForm();
  $('#dbwAddColumn').addEventListener('click', () => {
    if (!state.object || state.object.detail.object_type !== 'TABLE') return;
    state.object.proposed.columns.push({
      original_name: null, name: '', type: 'VARCHAR(255)',
      nullable: true, default: '', comment: '', auto_increment: false, generated: false, on_update: '', invisible: false,
    });
    renderColumns();
    invalidateSchemaPreview();
  });
  $('#dbwApplySchema').addEventListener('click', () => applySchema());
  $('#dbwSaveDdl').addEventListener('click', () => saveObjectDdl());
  $('#dbwEditDdl').addEventListener('click', () => {
    if (!state.object || state.objectBusy || state.running) return;
    const detail = state.object.detail;
    newQuery(false);
    $('#dbwObjectEditor').hidden = true;
    $('#dbwQueryWorkspace').hidden = false;
    setEditor(detail.ddl || '');
    setStatus('修改后可执行视图脚本，每次执行一条 SQL。');
  });
  $('#dbwCopyDdl').addEventListener('click', async () => {
    try {
      const editor = $('#dbwDdlEditor');
      await copyManagerText($('#dbwDdlEditorWrap').hidden ? $('#dbwDdlCode').textContent : editor.value);
      window.ManagerActionFeedback?.success($('#dbwCopyDdl'), '复制成功');
      setObjectStatus('创建脚本已复制');
    } catch (error) {
      setObjectStatus(error.message, true);
    }
  });
  $('#dbwRevertRows').addEventListener('click', () => {
    const result = activeQuery().result;
    if (!result) return;
    result.pendingChanges = Object.create(null);
    result.pendingInserts = [];
    result.pendingDeletes = [];
    renderResult();
    setStatus('已撤销未保存的数据修改');
  });
  $('#dbwAddResultRow').addEventListener('click', () => {
    const result = activeQuery().result;
    if (state.running) {
      workbenchDialog('查询或保存正在进行，请稍后再试。', {title: '暂不能新增'});
      return;
    }
    if (!result?.editability?.can_insert) {
      workbenchDialog('当前查询结果没有可填写的字段，无法新增行。请查询包含可填写字段的数据表后重试。', {title: '无法新增'});
      return;
    }
    if (activeCellEditorCommit) activeCellEditorCommit();
    result.pendingInserts ||= [];
    result.pendingInserts.push(Object.assign({__dbwNew: true}, ...result.columns.map(column => ({[column]: null}))));
    renderResult();
    const firstEditable = result.columns.find(column => columnEditInfo(result.editability, column)?.insertable);
    if (firstEditable) {
      resultContent.scrollTop = resultContent.scrollHeight;
      renderResultRows();
      const row = $('#dbwResultContent').querySelector(`tr[data-dbw-new-index="${result.pendingInserts.length - 1}"]`);
      const cell = row?.cells[result.columns.indexOf(firstEditable) + 1];
      if (cell) stageCellEdit(cell, result, -1, result.pendingInserts.at(-1), firstEditable, columnEditInfo(result.editability, firstEditable).source_name, null);
    }
  });
  $('#dbwDeleteResultRow').addEventListener('click', () => {
    const result = activeQuery().result;
    const indexes = result?.selectedRowIndexes || (Number.isInteger(result?.selectedRowIndex) ? [result.selectedRowIndex] : []);
    if (state.running) {
      workbenchDialog('查询或保存正在进行，请稍后再试。', {title: '暂不能删除'});
      return;
    }
    if (!result?.editability?.can_delete) {
      workbenchDialog('当前查询结果未包含主键或唯一键，无法安全删除。', {title: '无法删除'});
      return;
    }
    const validIndexes = indexes.filter(index => Number.isInteger(index) && result.rows[index]);
    if (!validIndexes.length) {
      workbenchDialog('请先单击选择要删除的行。', {title: '请选择数据行'});
      return;
    }
    if (!validIndexes.some(index => rowHasEditKey(result.rows[index], result.editability))) {
      workbenchDialog('所选行缺少有效的主键或唯一键，无法安全删除。', {title: '无法删除'});
      return;
    }
    if (activeCellEditorCommit) activeCellEditorCommit();
    result.pendingDeletes ||= [];
    const deletableIndexes = validIndexes.filter(index => rowHasEditKey(result.rows[index], result.editability));
    const restore = deletableIndexes.every(index => result.pendingDeletes.includes(index));
    result.pendingDeletes = restore
      ? result.pendingDeletes.filter(item => !deletableIndexes.includes(item))
      : [...new Set([...result.pendingDeletes, ...deletableIndexes])];
    renderResult();
  });
  $('#dbwDeleteResultRow').addEventListener('mousedown', event => event.preventDefault());
  $('#dbwSaveRows').addEventListener('click', () => saveRows());
  $('#dbwResultFontSizeDown').addEventListener('click', () => setResultFontSize(state.resultFontSize - 1));
  $('#dbwResultFontSizeUp').addEventListener('click', () => setResultFontSize(state.resultFontSize + 1));
  $('#dbwFontSizeDown').addEventListener('click', () => setEditorFontSize(state.editorFontSize - 1));
  $('#dbwFontSizeUp').addEventListener('click', () => setEditorFontSize(state.editorFontSize + 1));
  const querySplitter = $('#dbwQuerySplitter');
  let splitterStartY = 0;
  let splitterStartHeight = 0;
  querySplitter.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    splitterStartY = event.clientY;
    splitterStartHeight = $('.dbw-editor-panel').getBoundingClientRect().height;
    querySplitter.classList.add('is-dragging');
    querySplitter.setPointerCapture(event.pointerId);
  });
  querySplitter.addEventListener('pointermove', event => {
    if (!querySplitter.hasPointerCapture(event.pointerId)) return;
    setEditorPaneHeight(splitterStartHeight + event.clientY - splitterStartY);
  });
  const stopSplitterDrag = event => {
    if (querySplitter.hasPointerCapture(event.pointerId)) querySplitter.releasePointerCapture(event.pointerId);
    querySplitter.classList.remove('is-dragging');
  };
  querySplitter.addEventListener('pointerup', stopSplitterDrag);
  querySplitter.addEventListener('pointercancel', stopSplitterDrag);
  querySplitter.addEventListener('lostpointercapture', stopSplitterDrag);
  querySplitter.addEventListener('keydown', event => {
    if (!['ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const currentHeight = $('.dbw-editor-panel').getBoundingClientRect().height;
    setEditorPaneHeight(currentHeight + (event.key === 'ArrowDown' ? 20 : -20));
  });
  const navigatorSplitter = $('#dbwNavigatorSplitter');
  let navigatorStartX = 0;
  let navigatorStartWidth = 0;
  const setNavigatorWidth = width => {
    const bounded = Math.max(200, Math.min(520, Math.round(width)));
    $('.dbw-layout').style.setProperty('--dbw-nav-width', `${bounded}px`);
    navigatorSplitter.setAttribute('aria-valuenow', String(bounded));
  };
  navigatorSplitter.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    navigatorStartX = event.clientX;
    navigatorStartWidth = $('.dbw-navigator').getBoundingClientRect().width;
    navigatorSplitter.setPointerCapture(event.pointerId);
  });
  navigatorSplitter.addEventListener('pointermove', event => {
    if (navigatorSplitter.hasPointerCapture(event.pointerId)) setNavigatorWidth(navigatorStartWidth + event.clientX - navigatorStartX);
  });
  const stopNavigatorDrag = event => {
    if (navigatorSplitter.hasPointerCapture(event.pointerId)) navigatorSplitter.releasePointerCapture(event.pointerId);
  };
  navigatorSplitter.addEventListener('pointerup', stopNavigatorDrag);
  navigatorSplitter.addEventListener('pointercancel', stopNavigatorDrag);
  navigatorSplitter.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    setNavigatorWidth($('.dbw-navigator').getBoundingClientRect().width + (event.key === 'ArrowRight' ? 20 : -20));
  });
  $('#dbwSql').addEventListener('dblclick', () => trimSqlWordSelection($('#dbwSql')));
  $('#dbwSql').addEventListener('input', paintEditor);
  $('#dbwDdlEditor').addEventListener('input', paintDdlEditor);
  $('#dbwDdlEditor').addEventListener('scroll', syncDdlEditorScroll);
  $('#dbwDdlContent').addEventListener('scroll', () => { $('#dbwDdlGutter').scrollTop = $('#dbwDdlContent').scrollTop; });
  $('#dbwDdlEditor').addEventListener('keydown', event => {
    handleEditorKeydown(event, $('#dbwDdlEditor'), paintDdlEditor);
  });
  $('#dbwSql').addEventListener('click', event => {
    if (handleSqlEditorClick(event)) return;
    paintEditor();
  });
  $('#dbwSql').addEventListener('keyup', event => { if (!['ArrowDown', 'ArrowUp'].includes(event.key)) paintEditor(); });
  new ResizeObserver(() => syncEditorGutter($('#dbwSql'))).observe($('#dbwSql'));
  $('#dbwSql').addEventListener('scroll', () => {
    syncEditorGutter($('#dbwSql'));
    if ($('.dbw-editor-body').classList.contains('dbw-editor-live-text')) return;
    const highlight = $('.dbw-editor-highlight');
    highlight.scrollTop = $('#dbwSql').scrollTop;
    highlight.scrollLeft = $('#dbwSql').scrollLeft;
  }, {passive: true});
  $('#dbwSql').addEventListener('keydown', event => {
    if (event.key === 'Enter' && (event.isComposing || event.keyCode === 229)) return;
    const textarea = $('#dbwSql');
    if (isAiSqlSlashTrigger(event, textarea)) {
      event.preventDefault();
      hideCompletions();
      openAiSqlInline(textarea.selectionStart);
    } else if (event.key === '/' && (event.metaKey || event.altKey)) {
      handleEditorKeydown(event, textarea, () => { hideCompletions(); paintEditor(); });
    } else if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      runQuery();
    } else if (event.key === 'Tab') {
      if (!event.shiftKey && !$('#dbwSqlCompletions').hidden && acceptCompletion()) { event.preventDefault(); return; }
      handleEditorKeydown(event, textarea, () => { hideCompletions(); paintEditor(); });
    } else if (['ArrowDown', 'ArrowUp'].includes(event.key) && !$('#dbwSqlCompletions').hidden) {
      event.preventDefault();
      state.completionIndex = (state.completionIndex + (event.key === 'ArrowDown' ? 1 : -1) + state.completionItems.length) % state.completionItems.length;
      $('#dbwSqlCompletions').querySelectorAll('button').forEach((button, index) => button.classList.toggle('is-active', index === state.completionIndex));
    } else if (event.key === 'Enter' && !$('#dbwSqlCompletions').hidden) {
      event.preventDefault();
      acceptCompletion();
    } else if (event.key === 'Escape') {
      hideCompletions();
    } else if (handleEditorKeydown(event, textarea, () => { hideCompletions(); paintEditor(); })) {
      return;
    }
  });

  const closeButton = root.querySelector('[data-close-workbench]');
  function syncDatabaseWorkbenchCloseButton() {
    if (!closeButton || !root.classList.contains('active') || !closeButtonReady) {
      try { closeButton?.hidePopover(); } catch (_) {}
      return;
    }
    const runningAnimations = (root.getAnimations?.() || []).filter(animation => animation.playState === 'running' || animation.playState === 'pending');
    if (runningAnimations.length) {
      try { closeButton?.hidePopover(); } catch (_) {}
      return;
    }
    const frame = root.querySelector('.database-workbench');
    const rect = frame?.getBoundingClientRect();
    if (!rect?.width || !rect.height) {
      try { closeButton?.hidePopover(); } catch (_) {}
      return;
    }
    closeButton.style.left = `${rect.right - 14}px`;
    closeButton.style.top = `${rect.top - 6}px`;
    if (!closeButton.matches(':popover-open')) {
      try { closeButton.showPopover(); } catch (_) {}
    }
  }
  function syncDatabaseWorkbenchView() {
    syncDatabaseWorkbenchCloseButton();
    if (!root.classList.contains('active')) return;
    window.setTimeout(syncDatabaseWorkbenchCloseButton, 800);
    root.getAnimations?.().forEach(animation => {
      if (animation.playState === 'running' || animation.playState === 'pending') animation.addEventListener('finish', syncDatabaseWorkbenchCloseButton, {once: true});
    });
  }
  if (closeButton) {
    new MutationObserver(syncDatabaseWorkbenchView).observe(root, {attributes: true, attributeFilter: ['class']});
    window.addEventListener('resize', syncDatabaseWorkbenchCloseButton);
    window.addEventListener('scroll', syncDatabaseWorkbenchCloseButton, {passive: true});
    root.addEventListener('scroll', syncDatabaseWorkbenchCloseButton, {passive: true});
    const frame = root.querySelector('.database-workbench');
    if (frame && typeof ResizeObserver === 'function') new ResizeObserver(syncDatabaseWorkbenchCloseButton).observe(frame);
    syncDatabaseWorkbenchView();
  }

  renderQueryTabs();
  setEditorFontSize(state.editorFontSize);
  setResultFontSize(state.resultFontSize);
  paintEditor();
  window.loadDatabaseWorkbench = loadDatabaseWorkbench;
  if (typeof managerCurrentUser !== 'undefined' && managerCurrentUser) workspace.init(managerCurrentUser.username);
})();
