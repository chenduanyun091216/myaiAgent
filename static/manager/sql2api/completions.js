/* Reuse the database workbench's bounded metadata completion API and interaction. */
(() => {
  const root = document.getElementById('data-sql2api-panel');
  const editor = document.getElementById('s2a-sql');
  const database = document.getElementById('s2a-data_source_id');
  const menu = document.getElementById('s2a-completions');
  if (!root || !editor || !menu || !database) return;
  let timer, updateTimer, revision = 0, items = [], selected = 0;
  const isImeEnter = event => event.key === 'Enter' && (event.isComposing || event.keyCode === 229);
  function hide() {
    clearTimeout(timer); clearTimeout(updateTimer); updateTimer = null; revision++; items = []; menu.hidden = true; menu.replaceChildren();
  }
  function accept(index = selected) {
    const item = items[index];
    if (!item) return;
    const cursor = editor.selectionStart;
    const word = /[\w$#]+$/.exec(editor.value.slice(0, cursor))?.[0] || '';
    editor.setRangeText(item.name, cursor - word.length, cursor, 'end');
    editor.dispatchEvent(new Event('input'));
    hide(); editor.focus();
  }
  function update() {
    hide();
    if (editor.disabled || root.classList.contains('hidden') || editor.selectionStart !== editor.selectionEnd) return;
    const cursor = editor.selectionStart, before = editor.value.slice(0, cursor);
    const word = /[\w$#]+$/.exec(before)?.[0] || '';
    if ((!word && !/[\w$#]+\s*\.\s*$/.test(before)) || /\$\{[^}]*$/.test(before)) return;
    const qualifier = /([\w$#]+)\s*\.\s*[\w$#]*$/.exec(before)?.[1] || '';
    const aliasPattern = /\b(?:FROM|JOIN)\s+([\w$#.`"]+)(?:\s+(?:AS\s+)?([\w$#]+))?/gi;
    let table = qualifier;
    let alias;
    while (qualifier && (alias = aliasPattern.exec(before))) {
      if ((alias[2] || alias[1].split(".").pop()).replace(/^[`"]|[`"]$/g, "").toLowerCase() === qualifier.toLowerCase()) {
        table = alias[1].replace(/^[`"]|[`"]$/g, "").split(".").pop();
      }
    }
    const tablesOnly = /\b(?:FROM|JOIN|UPDATE|INTO)\s+[\w$#]*$/i.test(before);
    const requestId = revision, requestDatabase = database.value;
    if (!requestDatabase) return;
    timer = setTimeout(async () => {
      try {
        const data = await api('/myai/apijson/manager/sql2api/completion', {method: 'POST', body: JSON.stringify({data_source_id: requestDatabase, prefix: word, table, tables_only: tablesOnly})});
        if (revision !== requestId || requestDatabase !== database.value || document.activeElement !== editor || editor.selectionStart !== cursor || editor.selectionEnd !== cursor || editor.value.slice(0, cursor) !== before) return;
        items = [...(data.tables || []), ...(data.columns || [])]
          .filter(item => item.name && item.name.toLowerCase().startsWith(word.toLowerCase()))
          .filter((item, index, list) => list.findIndex(other => other.name.toLowerCase() === item.name.toLowerCase()) === index)
          .sort((a, b) => a.name.localeCompare(b.name)).slice(0, 12);
        selected = 0;
        const style = getComputedStyle(editor), canvas = document.createElement('canvas'), context = canvas.getContext('2d');
        context.font = style.font;
        const lineText = before.slice(before.lastIndexOf('\n') + 1);
        menu.style.left = Math.max(0, Math.min(12 + context.measureText(lineText).width - editor.scrollLeft, editor.clientWidth - 330)) + 'px';
        const lineBottom = 12 + before.split('\n').length * 24 - editor.scrollTop;
        menu.style.top = Math.max(0, Math.min(lineBottom, editor.clientHeight - Math.min(items.length * 30 + 10, 220))) + 'px';
        items.forEach((item, index) => {
          const option = document.createElement('button'); option.type = 'button'; option.role = 'option';
          option.classList.toggle('is-active', index === 0);
          const name = document.createElement('span'), type = document.createElement('small');
          name.textContent = item.name; type.textContent = item.description || item.type;
          if (item.description) option.title = `${item.name} · ${item.description}`;
          option.append(name, type);
          option.addEventListener('mousedown', event => { event.preventDefault(); accept(index); });
          menu.append(option);
        });
        menu.hidden = !items.length;
      } catch (_) { if (revision === requestId) hide(); }
    }, 150);
  }
  function scheduleUpdate() {
    clearTimeout(updateTimer);
    updateTimer = setTimeout(() => { updateTimer = null; update(); }, 250);
  }
  editor.addEventListener('input', scheduleUpdate);
  editor.addEventListener('click', update);
  editor.addEventListener('blur', hide);
  editor.addEventListener('scroll', hide);
  database.addEventListener('input', hide);
  root.addEventListener('s2a-interface-change', hide);
  new MutationObserver(hide).observe(root, {attributes: true, attributeFilter: ['class']});
  editor.addEventListener('keydown', event => {
    if (isImeEnter(event)) return;
    if (menu.hidden) return;
    if (['ArrowUp', 'ArrowDown', 'Enter', 'Tab', 'Escape'].includes(event.key)) {
      event.preventDefault(); event.stopImmediatePropagation();
      if (event.key === 'Escape') hide();
      else if (event.key === 'Enter' || event.key === 'Tab') accept();
      else {
        selected = (selected + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
        [...menu.children].forEach((option, index) => option.classList.toggle('is-active', index === selected));
        menu.children[selected]?.scrollIntoView({block: 'nearest'});
      }
    }
  }, true);
})();
