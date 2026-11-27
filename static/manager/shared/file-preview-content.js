(() => {
  const MAX_CHARS = 200000, MAX_LINES = 2000, MAX_RICH_CHARS = 32768;
  function boundedText(value) {
    const source = String(value ?? '');
    const lines = source.slice(0, MAX_CHARS).split(/\r\n|[\n\r\u0085\u2028\u2029]/);
    return {text: lines.slice(0, MAX_LINES).join('\n'), truncated: source.length > MAX_CHARS || lines.length > MAX_LINES};
  }
  function render(container, value, language, truncated = false) {
    const bounded = boundedText(value), text = bounded.text;
    truncated = truncated || bounded.truncated;
    if (truncated || text.length > MAX_RICH_CHARS) language = 'plaintext';
    container.replaceChildren();
    if (language === 'markdown' && window.marked && window.DOMPurify) {
      const article = document.createElement('article');
      article.className = 'markdown-preview chat-markdown';
      article.innerHTML = window.DOMPurify.sanitize(window.marked.parse(text, {gfm: true, breaks: true}));
      article.querySelectorAll('pre code').forEach(code => {
        if (window.managerSyntaxHighlight) code.innerHTML = window.managerSyntaxHighlight(code.textContent, code.className.replace('language-', ''));
      });
      article.querySelectorAll('a[href]').forEach(link => { link.target = '_blank'; link.rel = 'noopener noreferrer'; });
      container.append(article);
    } else {
      const pre = document.createElement('pre'), code = document.createElement('code');
      pre.className = 'file-code-preview';
      code.className = `language-${window.managerNormalizeLanguage?.(language) || 'plaintext'}`;
      if (language !== 'plaintext' && window.managerSyntaxHighlight) code.innerHTML = window.managerSyntaxHighlight(text, language);
      else code.textContent = text;
      pre.append(code); container.append(pre);
    }
    if (truncated) {
      const notice = document.createElement('p'); notice.className = 'office-preview-notice';
      notice.textContent = '内容较多，预览已截取；请下载查看完整内容。';
      container.prepend(notice);
    }
  }
  function renderPreview(container, payload) {
    let text = payload.text || '文件没有可预览的文字内容';
    let truncated = Boolean(payload.truncated);
    // Previously cached WiChat Office previews retain their structured payload.
    if (payload.kind === 'office') {
      const parts = [];
      let remaining = MAX_CHARS, cells = 10000;
      function append(value) {
        const source = String(value ?? '');
        parts.push(source.slice(0, remaining));
        if (source.length > remaining) truncated = true;
        remaining = Math.max(0, remaining - source.length);
        if (remaining > 0) { parts.push('\n'); remaining--; }
      }
      legacy: for (const section of (payload.sections || []).slice(0, 50)) {
        append(section.title);
        for (const block of (section.blocks || []).slice(0, 1000)) {
          if (block.type === 'table') {
            for (const row of (block.rows || []).slice(0, 500)) {
              if (remaining <= 0 || cells <= 0) { truncated = true; break legacy; }
              const count = Math.min(row.length, 100, cells);
              append(row.slice(0, count).map(cell => String(cell ?? '').slice(0, 4000)).join(' | '));
              cells -= count;
              if (count < row.length) truncated = true;
            }
            if ((block.rows || []).length > 500) truncated = true;
          } else append(block.text);
          if (remaining <= 0) { truncated = true; break legacy; }
        }
        if ((section.blocks || []).length > 1000) truncated = true;
      }
      if ((payload.sections || []).length > 50) truncated = true;
      text = parts.join('');
    }
    render(container, text, payload.language || 'plaintext', truncated);
  }
  window.ManagerFileContent = {render, renderPreview};
  const source = document.getElementById('fileMarkdownPreview') || document.getElementById('fileCodePreview');
  if (source) {
    const container = document.createElement('main');
    render(container, source.textContent, source.dataset.language);
    source.replaceWith(container);
  }
})();
