function managerRagPreviewMarkup(reference){if(typeof managerChat!=='undefined'&&managerChat.embedded)return '';const url=reference?.preview_url||'';if(!/^\/myai\/(?:manager\/files\/[0-9a-f]{32}\/preview|apijson\/manager\/knowledge\/[0-9a-f]{32}\/file\?file_id=[0-9a-f]{32}&inline=true)$/.test(url))return '';return `<a class="rag-document-preview" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">预览原文 ↗</a>`;}
const managerRagReferenceActionStyle=document.createElement('style');managerRagReferenceActionStyle.textContent='.rag-reference-modal .modal-actions{display:none}.rag-document-preview{display:inline-block;margin-top:4px;color:var(--brand);font-size:12px;text-decoration:underline}.rag-diagnostic-message{white-space:pre-line}.rag-vector-text{white-space:pre-wrap;overflow-wrap:anywhere}.rag-vector-text mark{color:inherit;background:color-mix(in srgb,var(--brand,var(--manager-dropdown-accent,#0b7273)) 24%,transparent);font-weight:600}body:has(#shell[data-theme="midnight"]) .rag-vector-text mark{background:color-mix(in srgb,var(--brand,var(--manager-dropdown-accent,#6fd6c7)) 30%,transparent)}.rag-vector-caption{margin:0 0 8px}';document.head.appendChild(managerRagReferenceActionStyle);
function showManagerRagDiagnostics(stats, referenceCount) {
  const rows = [
    ['词法候选', stats.bm25_candidates, '条'],
    ['向量候选', stats.vector_candidates, '条（含跨查询重复）'],
    ['融合召回', stats.recall_hits, '条'],
    ['重排保留', stats.rerank_output, '条'],
    ['补全父块', stats.parent_expansions, '条'],
    ['送入资料整理', stats.composition_candidates, '条'],
    ['正文受长度限制', stats.composition_clipped, '条'],
    ['最终引用', referenceCount, '条'],
    ['词法检索耗时', stats.bm25_ms, '毫秒'],
    ['向量检索耗时', stats.vector_ms, '毫秒'],
    ['重排耗时', stats.rerank_ms, '毫秒'],
    ['检索阶段耗时', stats.total_ms, '毫秒'],
    ['资料整理耗时', stats.composition_ms, '毫秒'],
  ].filter(([, value]) => Number.isFinite(value))
    .map(([label, value, unit]) => `${label}　${value}${unit}`);
  if (stats.scope_status === 'timeout') rows.push('知识库检索超时');
  else if (stats.status === 'failed') rows.push('知识库检索失败');
  else if (stats.status === 'partial') rows.push('部分检索通道降级');
  if (stats.vector_prefilter) rows.push('已在向量库应用业务筛选');
  const reasons = {missing_status: '缺少状态证据', missing_anchor: '缺少精确匹配',
    no_accepted_candidate: '缺少可用候选'};
  if (reasons[stats.supplement_reason]) rows.push(`补查　${reasons[stats.supplement_reason]}`);
  if (stats.composition_status === 'insufficient') rows.push('资料不足以确认所问事实');
  if (stats.composition_status === 'failed') rows.push('资料整理失败');
  rows.push(`追踪号　${stats.trace_id}`);
  const body = $('modalMessage');
  body.classList.add('rag-diagnostic-message');
  modal('检索诊断', rows.join('\n')).finally(() => body.classList.remove('rag-diagnostic-message'));
}

function renderManagerRagReferences(targetMessage) {
  const messages = managerChatCurrent()?.messages || [];
  document.querySelectorAll('#managerChatMessages .chat-message').forEach((node, index) => {
    const message = messages[index];
    if (!message || (targetMessage && message !== targetMessage) || message.role === 'user' || message.thinking) return;
    const metrics = node.querySelector('.chat-message-metrics');
    if (!metrics) return;
    const references = Array.isArray(message.rag_references)
      ? message.rag_references.filter(reference => reference?.document)
      : [];
    if (references.length && !metrics.querySelector('[data-rag-references-toggle]')) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'chat-rag-reference-toggle';
      button.dataset.ragReferencesToggle = '';
      button.textContent = `命中文档${references.length}`;
      button.ragReferences = references;
      metrics.appendChild(button);
    }
    const stats = message.rag_stats;
    if (/^[0-9a-f]{32}$/.test(stats?.trace_id || '') && !metrics.querySelector('[data-rag-diagnostics-toggle]')) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'chat-rag-reference-toggle';
      button.dataset.ragDiagnosticsToggle = '';
      button.textContent = '检索诊断';
      button.addEventListener('click', () => showManagerRagDiagnostics(stats, references.length));
      metrics.appendChild(button);
    }
  });
}
function managerRagHighlightedDocument(document, excerpt) {
  const selected = excerpt.trim();
  const quotes = selected && document.includes(selected) ? [selected]
    : [...new Set(excerpt.split(/\n\s*\n/).map(part => part.trim()).filter(Boolean))];
  const ranges = [];
  const unmatched = [];
  for (const quote of quotes) {
    const start = document.indexOf(quote);
    if (start === -1) unmatched.push(quote);
    else ranges.push([start, start + quote.length]);
  }
  ranges.sort(([start], [next]) => start - next);
  const merged = [];
  for (const [start, end] of ranges) {
    const last = merged.at(-1);
    if (last && start < last[1]) last[1] = Math.max(last[1], end);
    else merged.push([start, end]);
  }
  let html = '';
  let offset = 0;
  for (const [start, end] of merged) {
    html += escapeHtml(document.slice(offset, start)) + `<mark>${escapeHtml(document.slice(start, end))}</mark>`;
    offset = end;
  }
  return {html: html + escapeHtml(document.slice(offset)), highlighted: merged.length > 0, unmatched};
}

async function loadManagerRagDocument(container, reference, signal) {
  const embedded = typeof managerChat !== 'undefined' && managerChat.embedded;
  const fallback = embedded ? '本轮引用摘录。' : '暂无法读取向量分块，以下为本轮引用摘录。';
  if (!embedded && reference.id && reference.collection) {
    try {
      const response = await api('/myai/apijson/chromadb/get', {
        method: 'POST', signal,
        body: JSON.stringify({doc_id: reference.id, collection_name: reference.collection,
          reference_view: true, reference_revision: reference.revision}),
      });
      if (signal.aborted) return;
      const document = response.data?.document;
      if (response.reference_view === true && typeof document === 'string' && document.trim()) {
        const {html, highlighted, unmatched} = managerRagHighlightedDocument(document, reference.document);
        container.innerHTML = (highlighted ? '<p class="rag-vector-caption">高亮为本轮引用摘录</p>' : '')
          + `<div class="rag-vector-text">${html}</div>`
          + (unmatched.length ? '<p>以下摘录未在此分块中找到。</p>'
            + `<div class="rag-vector-text">${escapeHtml(unmatched.join('\n\n'))}</div>` : '');
        return;
      }
    } catch (error) {
      if (signal.aborted) return;
    }
  }
  container.innerHTML = `<p class="rag-vector-caption">${fallback}</p>${renderManagerMarkdown(reference.document)}`;
}

function showManagerRagReferences(references) {
  const message = $('modalMessage'), backdrop = $('modal'), card = backdrop.querySelector('.modal-card');
  if (message.tagName === 'P') {
    const body = document.createElement('div');
    body.id = 'modalMessage';
    body.className = 'modal-message';
    message.replaceWith(body);
  }
  const score = reference => {
    const value = reference.rerank_score ?? reference.score;
    return value == null ? '—' : Number(value).toFixed(4);
  };
  const controller = new AbortController();
  backdrop.classList.add('rag-reference-backdrop');
  const closed = modal('命中文档', `${references.length}条相关内容`);
  const body = $('modalMessage');
  card.classList.add('rag-reference-modal');
  const title = $('modalTitle'), heading = document.createElement('div'), count = document.createElement('span');
  heading.className = 'rag-reference-heading';
  count.className = 'rag-reference-count';
  count.textContent = `${references.length}条`;
  title.parentNode.insertBefore(heading, title);
  heading.append(title, count);
  const closeButton = document.createElement('button');
  closeButton.type = 'button';
  closeButton.className = 'rag-reference-close';
  closeButton.setAttribute('aria-label', '关闭命中文档');
  closeButton.textContent = '×';
  card.appendChild(closeButton);
  closeButton.focus();
  body.innerHTML = references.map((reference, index) => `<section class="rag-document">
    <header class="rag-document-head">
      <span class="rag-document-index">${String(index + 1).padStart(2, '0')}</span>
      <div class="rag-document-label"><h4 class="rag-document-title">参考文档${index + 1}</h4>${managerRagPreviewMarkup(reference)}</div>
      <span class="rag-reference-score">得分${score(reference)}</span>
    </header>
    <div class="rag-document-body" aria-live="polite">正在读取向量分块…</div>
  </section>`).join('');
  body.querySelectorAll('.rag-document-body').forEach((container, index) => {
    void loadManagerRagDocument(container, references[index], controller.signal);
  });
  const close = $('modalOk').onclick;
  let closing = false;
  const finish = () => {
    if (closing) return;
    closing = true;
    controller.abort();
    card.classList.add('rag-reference-closing');
    setTimeout(close, (parseFloat(getComputedStyle(card).animationDuration) || 0) * 1000 + 20);
  };
  closeButton.onclick = finish;
  $('modalOk').onclick = finish;
  closed.then(() => {
    controller.abort();
    closeButton.remove();
    heading.before(title);
    heading.remove();
    card.classList.remove('rag-reference-modal', 'rag-reference-closing');
    backdrop.classList.remove('rag-reference-backdrop');
  });
}
const renderManagerChatWithRagReferences=renderManagerChat;renderManagerChat=function(){renderManagerChatWithRagReferences();renderManagerRagReferences();};$('managerChatMessages').addEventListener('click',event=>{const toggle=event.target.closest('[data-rag-references-toggle]'),references=toggle?.ragReferences;if(!references)return;event.preventDefault();event.stopPropagation();showManagerRagReferences(references);});
$('modal').addEventListener('click',event=>{if(event.target!==$('modal')||!$('modal').classList.contains('rag-reference-backdrop'))return;event.preventDefault();event.stopImmediatePropagation();$('modal').querySelector('.rag-reference-close')?.click();},true);
