(function () {
  'use strict';
  const host = document.getElementById('swagger-ui');
  const status = document.getElementById('swagger-status');
  const category = document.getElementById('swagger-category');
  const count = document.getElementById('swagger-category-count');
  const params = new URLSearchParams(location.search);
  let initialTag = params.get('tag');
  if (!initialTag && (location.hash || '').startsWith('#/')) {
    try { initialTag = decodeURIComponent(location.hash.slice(2).split('/')[0]); } catch (_) {}
  }
  const theme = params.get('theme');
  document.documentElement.dataset.theme = theme || 'enterprise';
  const cache = new Map();
  let selection = 0;
  let selectedTag = '';

  // 管理台“应用接口”页已在页面外展示标题和说明，Swagger 顶部左侧留白补一行使用提示。
  const USAGE_HINT = 'Try it out以明文编辑和展示；适用的JSON请求在发送时自动加密。';

  function mountUsageHint() {
    const schemes = host.querySelector('.scheme-container .schemes');
    if (!schemes || schemes.querySelector('.swagger-usage-hint')) return;
    const hint = document.createElement('p');
    hint.className = 'swagger-usage-hint';
    hint.textContent = USAGE_HINT;
    schemes.prepend(hint);
  }
  new MutationObserver(mountUsageHint).observe(host, {childList: true, subtree: true});

  function fetchDocument(query) {
    const url = host.dataset.sectionsUrl + '?' + new URLSearchParams(query);
    if (!cache.has(url)) {
      const pending = fetch(url, {credentials: 'same-origin', cache: 'no-store'}).then(async response => {
        if (!response.ok) throw new Error(response.status === 401 ? '登录已失效，请返回管理台重新登录。' : `接口文档加载失败（HTTP ${response.status}）。`);
        const document = await response.json();
        if (query.index) {
          if (!Array.isArray(document.categories) || !document.categories.length) throw new Error('暂无可用的接口分类。');
        } else if (!document.openapi || !document.paths) {
          throw new Error('服务返回的OpenAPI文档格式无效。');
        }
        return document;
      });
      cache.set(url, pending);
      pending.catch(() => { if (cache.get(url) === pending) cache.delete(url); });
    }
    return cache.get(url);
  }

  function showError(error, retryAction) {
    status.hidden = false;
    status.replaceChildren(document.createTextNode(error.message + ' '));
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.textContent = '重新加载';
    retry.onclick = retryAction;
    status.appendChild(retry);
    status.setAttribute('role', 'alert');
  }

  function renderCategoryTabs(categories, selected) {
    category.replaceChildren(...categories.map((item, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'swagger-category-tab';
      button.id = 'swagger-category-' + index;
      button.dataset.tag = item.name;
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', 'swagger-ui');
      button.setAttribute('aria-selected', String(item.name === selected));
      button.tabIndex = item.name === selected ? 0 : -1;
      button.textContent = `${item.name}（${item.count}）`;
      button.onclick = () => loadCategory(item.name);
      return button;
    }));
    category.setAttribute('aria-busy', 'false');
  }

  async function loadCategory(tag = selectedTag) {
    const current = ++selection;
    selectedTag = tag;
    category.querySelectorAll('[role="tab"]').forEach(button => {
      const active = button.dataset.tag === tag;
      button.setAttribute('aria-selected', String(active));
      button.tabIndex = active ? 0 : -1;
      if (active) host.setAttribute('aria-labelledby', button.id);
    });
    status.hidden = false;
    status.setAttribute('role', 'status');
    status.textContent = '正在加载' + tag + '接口…';
    host.hidden = true;
    try {
      const spec = await fetchDocument({tag});
      if (current !== selection) return;
      if (typeof SwaggerUIBundle !== 'function') throw new Error('Swagger资源加载失败，请检查本地静态资源。');
      count.textContent = Object.values(spec.paths).reduce((total, item) => total + Object.keys(item).filter(method => /^(get|post|put|patch|delete|head|options|trace)$/.test(method)).length, 0) + '个接口';
      const url = new URL(location.href);
      if (url.searchParams.get('tag') !== tag && url.hash.slice(2).split('/')[0] !== encodeURIComponent(tag)) url.hash = '';
      url.searchParams.set('tag', tag);
      history.replaceState(null, '', url);
      if (window.ui) {
        window.ui.specActions.updateSpec(JSON.stringify(spec));
      } else {
        window.ui = SwaggerUIBundle({
          spec, dom_id: '#swagger-ui', layout: 'BaseLayout',
          deepLinking: true, filter: true, docExpansion: 'list',
          displayRequestDuration: true, defaultModelsExpandDepth: -1,
          showCommonExtensions: true, withCredentials: true,
          requestInterceptor: request => window.JxaiResponseCrypto.prepareSwaggerRequest(request),
          responseInterceptor: response => window.JxaiResponseCrypto.decryptSwaggerResponse(response),
          persistAuthorization: false, validatorUrl: null,
          presets: [SwaggerUIBundle.presets.apis],
          onComplete: mountUsageHint,
        });
      }
      host.hidden = false;
      status.hidden = true;
    } catch (error) {
      if (current === selection) showError(error, () => loadCategory(tag));
    }
  }

  async function loadDocs() {
    const current = ++selection;
    const previous = selectedTag || initialTag;
    category.setAttribute('aria-busy', 'true');
    host.hidden = true;
    status.hidden = false;
    status.setAttribute('role', 'status');
    status.textContent = '正在加载接口分类…';
    try {
      const index = await fetchDocument({index: 'true'});
      if (current !== selection) return;
      selectedTag = index.categories.some(item => item.name === previous) ? previous : index.categories[0].name;
      renderCategoryTabs(index.categories, selectedTag);
      await loadCategory();
    } catch (error) {
      if (current === selection) {
        category.setAttribute('aria-busy', 'false');
        showError(error, loadDocs);
      }
    }
  }
  category.addEventListener('keydown', event => {
    const tabs = [...category.querySelectorAll('[role="tab"]')];
    const index = tabs.indexOf(document.activeElement);
    if (index < 0 || !tabs.length) return;
    const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length
      : event.key === 'ArrowLeft' ? (index - 1 + tabs.length) % tabs.length
        : event.key === 'Home' ? 0
          : event.key === 'End' ? tabs.length - 1 : -1;
    if (next < 0) return;
    event.preventDefault();
    tabs[next].focus();
    tabs[next].click();
  });
  window.refreshSwaggerDocs = () => { cache.clear(); return loadDocs(); };
  loadDocs();
}());
