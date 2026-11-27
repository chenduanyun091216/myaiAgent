/* ===== 快捷入口 ===== */
(() => {
  const LEGACY_STORAGE_PREFIX = 'jxai.manager.quick-access.';
  const ACTIVITY_TAB = '__activity__';
  const MAX_ITEMS = 6;
  const CATEGORIES = [
    { name: 'AI工作区', items: [
      { view: 'chat', label: '智能对话', short: '聊', color: '#3b78c6' },
      { view: 'workflow', label: '工作流', short: '流', color: '#8e44ad' },
      { view: 'agent-studio', label: '智能体工坊', short: '体', color: '#e67e22' },
      { view: 'template', label: '模板管理', short: '模', color: '#c38d57' }
    ] },
    { name: '知识资产', items: [
      { view: 'knowledge-base', label: '知识库', short: '库', color: '#4d96ff' },
      { view: 'vector', label: '向量数据库', short: '库', color: '#4d96ff' },
      { view: 'files', label: '文件管理', short: '件', color: '#6bcb77' }
    ] },
    { name: '数据管理', items: [
      { view: 'data-distribution', tab: 'query', label: '数据查询', short: '查', color: '#17a2b8' },
      { view: 'data-distribution', tab: 'integration', label: '数据集成', short: '集', color: '#b84f60' },
      { view: 'data-distribution', tab: 'import', label: '数据导入', short: '入', color: '#b84f60' },
      { view: 'data-distribution', tab: 'scheduler', label: '定时调度', short: '调', color: '#b84f60' },
      { view: 'data-distribution', tab: 'sql2api', label: 'sql2api', short: 'API', color: '#b84f60' }
    ] },
    { name: '常用工具', items: [
      { view: 'common-tools', tab: 'aes', label: 'AES', short: 'AES', color: '#17a2b8' },
      { view: 'common-tools', tab: 'json', label: 'JSON', short: '{}', color: '#17a2b8' },
      { view: 'common-tools', tab: 'compare', label: '文本比对', short: '比', color: '#17a2b8' },
      { view: 'common-tools', tab: 'python', label: 'Python', short: 'Py', color: '#17a2b8' }
    ] },
    { name: '文档手册', items: [
      { view: 'tools', tab: 'help', label: '帮助手册', short: '助', color: '#e91e63' },
      { view: 'tools', tab: 'docs', label: '接口文档', short: '接', color: '#9aa0a6' },
      { view: 'tools', tab: 'custom', label: '我的接口', short: '自', color: '#9aa0a6' }
    ] },
    { name: '运维与管理', items: [
      { view: 'app-config', label: '应用配置', short: '配', color: '#9c27b0', adminOnly: true },
      { view: 'runtime-logs', label: '运行日志', short: '志', color: '#ff5722', adminOnly: true },
      { view: 'users', label: '用户管理', short: '户', color: '#795548', adminOnly: true },
      { view: 'users', tab: ACTIVITY_TAB, label: '使用记录', short: '录', color: '#795548', adminOnly: true }
    ] }
  ];

  const state = { items: [], return: null, revision: 0, loadToken: 0, saveQueue: Promise.resolve() };
  let activeTrigger = null;
  let panelPlacement = 'anchor';

  const triggerEl = () => $('quickAccessTrigger');
  const panelEl = () => $('quickAccessPanel');

  function legacyStorageKey(username) {
    return LEGACY_STORAGE_PREFIX + username;
  }
  function readLegacyItems(username) {
    try {
      const raw = localStorage.getItem(legacyStorageKey(username));
      const list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list.filter(item => item?.view !== 'database-workbench') : [];
    } catch (error) {
      return [];
    }
  }
  function apiItems(items) {
    return items.map(item => ({ view: item.view, tab: item.tab || null }));
  }
  async function persistItems(snapshot, revision) {
    const name = managerCurrentUser && managerCurrentUser.username ? managerCurrentUser.username : 'guest';
    try {
      const request = state.saveQueue.catch(() => {}).then(() => api('/myai/apijson/manager/quick-access', {
        method: 'POST', body: JSON.stringify({ items: apiItems(snapshot) }),
      }));
      state.saveQueue = request.catch(() => {});
      const result = await request;
      if (revision === state.revision && managerCurrentUser?.username === name) {
        state.items = result.items || snapshot;
        renderList();
        renderPool();
        renderStrip();
        attachOverflowTooltips();
      }
    } catch (error) {
      if (revision === state.revision) {
        state.items = snapshot.previous;
        renderList();
        renderPool();
        renderStrip();
      }
      uiAlert('收藏保存失败：' + (error && error.message ? error.message : '服务暂时不可用'));
    }
  }
  function saveItems(previous) {
    const snapshot = state.items.map(({ view, tab, title, id }) => ({ view, tab, title, id }));
    snapshot.previous = previous;
    return persistItems(snapshot, ++state.revision);
  }

  function findMeta(view, tab) {
    for (const category of CATEGORIES) {
      const meta = category.items.find(item => item.view === view && (item.tab || null) === (tab || null));
      if (meta) return { meta, category: category.name };
    }
    return null;
  }
  function isCollected(view, tab) {
    return state.items.some(item => item.view === view && (item.tab || null) === (tab || null));
  }
  function itemById(id) { return state.items.find(item => item.id === id) || null; }

  function currentView() {
    const activeId = document.querySelector('.view.active') && document.querySelector('.view.active').id;
    if (activeId === 'view-dashboard-v2') return 'dashboard';
    if (activeId === 'view-app-config') {
      const appTab = document.querySelector('#appConfigTab');
      return appTab && appTab.getAttribute('aria-selected') === 'true' ? 'app-config' : 'runtime-logs';
    }
    return (activeId || '').replace(/^view-/, '') || 'dashboard';
  }
  function currentTab(view) {
    if (view === 'tools') return document.querySelector('[data-api-tab].is-active')?.dataset.apiTab || null;
    if (view === 'data-distribution') {
      const active = document.querySelector('[data-data-management-tab].is-active');
      return active ? active.dataset.dataManagementTab : null;
    }
    if (view === 'common-tools') {
      const active = document.querySelector('[data-common-tool-tab].is-active');
      return active ? active.dataset.commonToolTab : null;
    }
    if (view === 'users') {
      const activityContent = $('userActivityContent');
      return activityContent && !activityContent.hidden ? ACTIVITY_TAB : null;
    }
    return null;
  }
  function locateTab(item) {
    if (item.view === 'data-distribution' && item.tab) {
      if (typeof switchDataManagementTab === 'function') switchDataManagementTab(item.tab);
    } else if (item.view === 'common-tools' && item.tab) {
      if (typeof window.switchCommonTool === 'function') window.switchCommonTool(item.tab);
    } else if (item.view === 'users' && item.tab === ACTIVITY_TAB) {
      if (typeof window.openUserActivity === 'function') window.openUserActivity('');
    }
  }

  function closePanel() {
    const panel = panelEl();
    if (!panel || panel.hidden) return;
    panel.hidden = true;
    const backdrop = $('quickAccessBackdrop');
    if (backdrop) backdrop.hidden = true;
    if (activeTrigger) activeTrigger.setAttribute('aria-expanded', 'false');
    activeTrigger = null;
  }

  function positionPanel(anchor = triggerEl()) {
    const panel = panelEl();
    if (!anchor || !panel || panel.hidden) return;
    const rect = anchor.getBoundingClientRect();
    const width = panel.offsetWidth || 400;
    const gap = 8;
    const height = Math.min(720, Math.max(120, panel.scrollHeight || 300));
    let left, top;
    if (panelPlacement === 'left-of-favorites') {
      const drawer = document.querySelector('.favorites-drawer');
      const drawerRect = drawer ? drawer.getBoundingClientRect() : null;
      left = drawerRect ? drawerRect.left - width : rect.left - width;
      left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
      top = 0;
    } else if (panelPlacement === 'right-of-workbench') {
      top = 0;
    } else {
      left = Math.min(Math.max(8, rect.left), window.innerWidth - width - 8);
      top = rect.bottom + gap;
      if (top + height > window.innerHeight - 8 && rect.top - gap - height > 8) {
        top = rect.top - gap - height;
      }
    }
    if (panelPlacement === 'right-of-workbench') {
      panel.style.right = '0px';
      panel.style.left = 'auto';
    } else {
      panel.style.right = 'auto';
      panel.style.left = Math.round(left) + 'px';
    }
    panel.style.top = Math.round(top) + 'px';
  }

  function openPanel(anchor = triggerEl(), placement = 'anchor') {
    const panel = panelEl();
    if (!panel || !anchor) return;
    renderList();
    renderPool();
    panel.hidden = false;
    panel.dataset.placement = placement;
    const backdrop = $('quickAccessBackdrop');
    if (backdrop) backdrop.hidden = placement !== 'right-of-workbench';
    if (activeTrigger) activeTrigger.setAttribute('aria-expanded', 'false');
    activeTrigger = anchor;
    panelPlacement = placement;
    activeTrigger.setAttribute('aria-expanded', 'true');
    positionPanel(anchor);
    // 工作模式工作台位于 top layer；配置面板需随后入层，否则会被收藏箱抽屉遮住。
    if (typeof window.raiseAgentStudioWorkbenchQuickAccess === 'function') window.raiseAgentStudioWorkbenchQuickAccess();
    else if (typeof window.raiseAgentStudioWorkbenchOverlayControls === 'function') window.raiseAgentStudioWorkbenchOverlayControls();
    attachOverflowTooltips();
  }

  // 标题被截断（…）时挂上应用通用悬浮提示（manager-select-tooltip 机制）
  function attachOverflowTooltips() {
    const panel = panelEl();
    if (!panel || panel.hidden) return;
    panel.querySelectorAll('.quick-access-item-title, .quick-access-pool-label').forEach(el => {
      const full = (el.textContent || '').trim();
      if (full && el.scrollWidth > el.clientWidth) {
        el.setAttribute('data-manager-tooltip-text', full);
        el.setAttribute('aria-description', full);
      } else {
        el.removeAttribute('data-manager-tooltip-text');
        el.removeAttribute('aria-description');
      }
    });
  }

  function renderList() {
    const panel = panelEl();
    if (!panel) return;
    const list = $('quickAccessList');
    const empty = $('quickAccessEmpty');
    const back = $('quickAccessBack');
    list.innerHTML = '';
    back.hidden = !state.return;
    if (!state.items.length) {
      empty.hidden = false;
      list.hidden = true;
      return;
    }
    empty.hidden = true;
    list.hidden = false;
    state.items.forEach(item => {
      const found = findMeta(item.view, item.tab);
      const label = found ? found.meta.label : (item.title || item.view);
      const short = found ? found.meta.short : (label.slice(0, 1) || '页');
      const color = found ? found.meta.color : '#087b72';

      const row = document.createElement('div');
      row.className = 'quick-access-item';
      row.dataset.id = item.id;
      row.setAttribute('role', 'button');
      row.tabIndex = 0;
      row.draggable = true;

      const icon = document.createElement('span');
      icon.className = 'quick-access-item-icon';
      icon.style.setProperty('--item-color', color);
      icon.textContent = short;

      const title = document.createElement('span');
      title.className = 'quick-access-item-title';
      title.textContent = label;

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'quick-access-item-delete';
      del.dataset.action = 'delete';
      del.title = '移除收藏，回到待选池';
      del.setAttribute('aria-label', '移除收藏' + label);
      del.textContent = '×';

      row.append(icon, title, del);
      list.append(row);
    });
  }

  function buildPoolItem(meta) {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'quick-access-pool-item';
    row.dataset.view = meta.view;
    row.dataset.tab = meta.tab || '';
    const collected = isCollected(meta.view, meta.tab || null);
    if (collected) row.classList.add('is-collected');

    const icon = document.createElement('span');
    icon.className = 'quick-access-pool-icon';
    icon.style.setProperty('--item-color', meta.color);
    icon.textContent = meta.short;

    const label = document.createElement('span');
    label.className = 'quick-access-pool-label';
    label.textContent = meta.label;

    const poolFull = !collected && state.items.length >= MAX_ITEMS;
    row.disabled = collected || poolFull;
    row.setAttribute('aria-label', (collected ? '已收藏' : '收藏') + meta.label);
    row.title = collected ? '已在收藏中' : poolFull ? '最多收藏' + MAX_ITEMS + '个' : '收藏：' + meta.label;
    row.addEventListener('click', event => {
      event.stopPropagation();
      if (!row.disabled) addOption(meta, row);
    });

    row.append(icon, label);
    return row;
  }

  function renderPool() {
    const pool = $('quickAccessPool');
    if (!pool) return;
    pool.innerHTML = '';
    const isAdmin = !!(managerCurrentUser && managerCurrentUser.is_admin);
    CATEGORIES.forEach(category => {
      const visible = category.items.filter(meta => !(meta.adminOnly && !isAdmin));
      if (!visible.length) return;
      const group = document.createElement('div');
      group.className = 'quick-access-pool-group';
      const head = document.createElement('div');
      head.className = 'quick-access-pool-group-title';
      head.textContent = category.name;
      group.append(head);
      visible.forEach(meta => group.append(buildPoolItem(meta)));
      pool.append(group);
    });
  }

  function prepareCardFlight(source) {
    if (!source?.getBoundingClientRect || typeof source.cloneNode !== 'function' || typeof document.body?.append !== 'function') return null;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return null;
    const rect = source.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const clone = source.cloneNode(true);
    clone.classList.add('quick-access-flight-clone');
    clone.setAttribute('aria-hidden', 'true');
    clone.removeAttribute('id');
    clone.tabIndex = -1;
    clone.querySelector?.('.quick-access-item-delete')?.remove();
    Object.assign(clone.style, {
      left: rect.left + 'px',
      top: rect.top + 'px',
      width: rect.width + 'px',
      height: rect.height + 'px'
    });
    const computed = window.getComputedStyle?.(source);
    if (computed) {
      clone.style.background = computed.background;
      clone.style.border = computed.border;
      clone.style.borderRadius = computed.borderRadius;
      clone.style.color = computed.color;
      clone.style.font = computed.font;
      clone.style.padding = computed.padding;
    }
    document.body.append(clone);
    return target => {
      if (!target?.getBoundingClientRect) { clone.remove(); return; }
      const destination = target.getBoundingClientRect();
      if (!destination.width || !destination.height) { clone.remove(); return; }
      target.classList.add('quick-access-flight-target');
      const cleanup = () => {
        clone.remove();
        target.classList.remove('quick-access-flight-target');
      };
      try {
        const animation = clone.animate([
          { transform: 'translate(0, 0) scale(1, 1)', opacity: 1 },
          {
            transform: 'translate(' + (destination.left - rect.left) + 'px, ' + (destination.top - rect.top) + 'px) scale(' + (destination.width / rect.width) + ', ' + (destination.height / rect.height) + ')',
            opacity: .92
          }
        ], { duration: 460, easing: 'cubic-bezier(.22, 1, .36, 1)', fill: 'forwards' });
        animation.onfinish = cleanup;
        animation.oncancel = cleanup;
      } catch (_) { cleanup(); }
    };
  }

  function addOption(meta, source) {
    if (state.items.length >= MAX_ITEMS) {
      uiAlert('最多收藏' + MAX_ITEMS + '个快捷方式（2行）');
      return;
    }
    const flight = source ? prepareCardFlight(source) : null;
    const previous = state.items;
    const added = {
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      title: meta.label,
      view: meta.view,
      tab: meta.tab || null
    };
    state.items = state.items.slice();
    state.items.push(added);
    renderList();
    renderPool();
    renderStrip();
    attachOverflowTooltips();
    if (flight) flight($('quickAccessList').querySelector('[data-id="' + added.id + '"]'));
    saveItems(previous);
  }
  function removeItem(id, source) {
    const removed = itemById(id);
    const flight = source ? prepareCardFlight(source) : null;
    const previous = state.items;
    state.items = state.items.filter(item => item.id !== id);
    renderList();
    renderPool();
    renderStrip();
    attachOverflowTooltips();
    if (flight && removed) {
      const target = Array.from($('quickAccessPool').querySelectorAll('.quick-access-pool-item')).find(row =>
        row.dataset.view === removed.view && row.dataset.tab === (removed.tab || '')
      );
      flight(target);
    }
    saveItems(previous);
  }

  // 个人收藏箱顶部的快捷入口卡片（复用卡片样式，无删除按钮，点击直达）
  function renderStrip() {
    const strip = $('quickFavoritesStrip');
    if (!strip) return;
    const panel = panelEl();
    const configureActive = activeTrigger && activeTrigger.classList.contains('quick-favorites-configure') && panel && !panel.hidden;
    strip.innerHTML = '';
    strip.hidden = false;
    const configure = document.createElement('button');
    configure.type = 'button';
    configure.className = 'quick-favorites-configure';
    configure.setAttribute('aria-label', '配置快捷入口');
    configure.setAttribute('aria-haspopup', 'dialog');
    configure.setAttribute('aria-expanded', 'false');
    configure.title = '配置快捷入口';
    configure.textContent = '配置';
    if (configureActive) {
      activeTrigger = configure;
      configure.setAttribute('aria-expanded', 'true');
    }
    configure.addEventListener('click', event => {
      event.stopPropagation();
      const panel = panelEl();
      if (panel && !panel.hidden) closePanel();
      else openPanel(configure, 'left-of-favorites');
    });
    strip.append(configure);
    if (!state.items.length) {
      const empty = document.createElement('p');
      empty.className = 'quick-favorites-empty';
      empty.textContent = '尚未添加快捷页面';
      strip.append(empty);
      return;
    }
    state.items.forEach(item => {
      const found = findMeta(item.view, item.tab);
      const label = found ? found.meta.label : (item.title || item.view);
      const short = found ? found.meta.short : (label.slice(0, 1) || '页');
      const color = found ? found.meta.color : '#087b72';

      const card = document.createElement('div');
      card.className = 'quick-access-item';
      card.dataset.id = item.id;
      card.setAttribute('role', 'button');
      card.tabIndex = 0;
      card.draggable = true;
      card.setAttribute('aria-label', '快捷进入' + label);

      const icon = document.createElement('span');
      icon.className = 'quick-access-item-icon';
      icon.style.setProperty('--item-color', color);
      icon.textContent = short;

      const title = document.createElement('span');
      title.className = 'quick-access-item-title';
      title.textContent = label;

      card.append(icon, title);
      strip.append(card);
    });
    attachStripOverflowTooltips();
  }
  // strip 卡片标题截断检测（复用应用通用悬浮提示）
  function attachStripOverflowTooltips() {
    const strip = $('quickFavoritesStrip');
    if (!strip || strip.hidden) return;
    strip.querySelectorAll('.quick-access-item-title').forEach(el => {
      const full = (el.textContent || '').trim();
      if (full && el.scrollWidth > el.clientWidth) {
        el.setAttribute('data-manager-tooltip-text', full);
        el.setAttribute('aria-description', full);
      } else {
        el.removeAttribute('data-manager-tooltip-text');
        el.removeAttribute('aria-description');
      }
    });
  }
  // ===== 拖动排序（快捷入口配置面板与个人收藏箱顶部卡片共用） =====
  const DRAG_CARD_SELECTOR = '.quick-access-item';

  function dragCards(container) {
    return Array.from(container.querySelectorAll(DRAG_CARD_SELECTOR)).filter(card => card.dataset && card.dataset.id);
  }
  // 3 列网格按阅读顺序定位：指针位于某卡片上半区或同行左半区之前 → 插到该卡片前
  function dragDropTarget(container, dragged, x, y) {
    for (const card of dragCards(container)) {
      if (card === dragged) continue;
      const rect = card.getBoundingClientRect();
      if (y < rect.top) return card;
      if (y <= rect.bottom && x < rect.left + rect.width / 2) return card;
    }
    return null;
  }
  function commitDragOrder(container) {
    const byId = new Map(state.items.map(item => [item.id, item]));
    const ordered = [];
    for (const card of dragCards(container)) {
      const item = byId.get(card.dataset.id);
      if (!item) return false;
      ordered.push(item);
      byId.delete(card.dataset.id);
    }
    if (ordered.length !== state.items.length || byId.size) return false;
    if (ordered.every((item, index) => item === state.items[index])) return true;
    const previous = state.items;
    state.items = ordered;
    renderList();
    renderStrip();
    attachOverflowTooltips();
    saveItems(previous);
    return true;
  }
  function enableDragSort(container) {
    if (!container || container.dataset.dragSortBound === 'true') return;
    container.dataset.dragSortBound = 'true';
    let dragged = null;
    let dropped = false;
    let blocked = false;
    // 移除按钮是卡片内的独立操作，从它按下时不能触发整卡拖动
    container.addEventListener('pointerdown', event => {
      blocked = Boolean(event.target.closest && event.target.closest('.quick-access-item-delete'));
    });
    container.addEventListener('dragstart', event => {
      const card = event.target && event.target.closest ? event.target.closest(DRAG_CARD_SELECTOR) : null;
      if (!card || blocked) {
        blocked = false;
        if (event.preventDefault) event.preventDefault();
        return;
      }
      dragged = card;
      dropped = false;
      card.classList.add('is-dragging');
      container.classList.add('is-drag-sorting');
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = 'move';
        try { event.dataTransfer.setData('application/x-jxai-quick-access', card.dataset.id); } catch (_) { /* drag data is best effort */ }
      }
    });
    container.addEventListener('dragover', event => {
      if (!dragged) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
      const target = dragDropTarget(container, dragged, event.clientX, event.clientY);
      if (target === dragged) return;
      if (target) {
        if (dragged.nextElementSibling !== target) container.insertBefore(dragged, target);
      } else if (dragged !== container.lastElementChild) {
        container.appendChild(dragged);
      }
    });
    container.addEventListener('drop', event => {
      if (!dragged) return;
      event.preventDefault();
      dropped = true;
    });
    container.addEventListener('dragend', () => {
      if (!dragged) return;
      const card = dragged;
      dragged = null;
      blocked = false;
      card.classList.remove('is-dragging');
      container.classList.remove('is-drag-sorting');
      // 拖到卡片区域外松手视为取消，恢复服务端已保存的顺序
      if (!dropped || !commitDragOrder(container)) {
        renderList();
        renderStrip();
        attachOverflowTooltips();
      }
    });
  }

  function stripNavigate(id, event) {
    const item = itemById(id);
    if (!item) return;
    go(item, event);
    // 跳转后关闭个人收藏箱抽屉，避免遮挡目标页面
    const favPanel = $('personalFavoritesPanel');
    if (favPanel && !favPanel.hidden) {
      favPanel.hidden = true;
      document.body.classList.remove('personal-favorites-open');
      const openBtn = $('openPersonalFavorites');
      if (openBtn) openBtn.setAttribute('aria-expanded', 'false');
    }
  }

  function go(item, event) {
    state.return = { view: currentView(), tab: currentTab(currentView()) };
    closePanel();
    if (item.view === 'common-tools' && item.tab === 'database') item = { view: 'data-distribution', tab: 'query' };
    const tab = item.view === 'tools' ? item.tab : null;
    if (switchView(item.view, true, event, tab) !== false) locateTab(item);
  }
  function back(event) {
    const record = state.return;
    if (!record) return;
    state.return = null;
    closePanel();
    if (switchView(record.view, true, event, record.view === 'tools' ? record.tab : null) !== false) locateTab(record);
  }

  function bind() {
    const trigger = triggerEl();
    if (!trigger) return;
    // managerCurrentUser 由 checkLogin() → showShell(user) 异步赋值，DOMContentLoaded
    // 时通常尚未就绪。此处若立即 loadItems() 会退回 guest key，与登录后保存时的
    // 真实用户名 key 不一致，造成刷新后“收藏丢失”。因此仅当身份已就绪时加载，
    // 权威加载由 showShell 调用的 initQuickAccess(user) 完成。
    renderStrip();
    enableDragSort($('quickAccessList'));
    enableDragSort($('quickFavoritesStrip'));

    trigger.addEventListener('click', () => {
      const panel = panelEl();
      if (panel && !panel.hidden) closePanel();
      else openPanel(trigger, 'right-of-workbench');
    });

    $('quickAccessBack').addEventListener('click', back);
    $('quickAccessClose').addEventListener('click', closePanel);

    document.addEventListener('click', event => {
      const panel = panelEl();
      if (!panel || panel.hidden) return;
      if (event.target.closest('#quickAccessPanel') || event.target.closest('#quickAccessTrigger')) return;
      closePanel();
    });
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      const panel = panelEl();
      if (panel && !panel.hidden) closePanel();
    });
    window.addEventListener('resize', () => {
      const panel = panelEl();
      if (panel && !panel.hidden) positionPanel(activeTrigger || triggerEl());
    }, { passive: true });

    $('quickAccessList').addEventListener('click', event => {
      const del = event.target.closest('[data-action="delete"]');
      if (del) {
        event.stopPropagation();
        const row = del.closest('.quick-access-item');
        const item = row ? itemById(row.dataset.id) : null;
        if (item) removeItem(item.id, row);
        return;
      }
      const row = event.target.closest('.quick-access-item');
      if (!row) return;
      const item = itemById(row.dataset.id);
      if (item) go(item, event);
    });
    $('quickAccessList').addEventListener('keydown', event => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      const row = event.target.closest('.quick-access-item');
      if (!row) return;
      event.preventDefault();
      const item = itemById(row.dataset.id);
      if (item) go(item, event);
    });

    const strip = $('quickFavoritesStrip');
    if (strip) {
      strip.addEventListener('click', event => {
        const card = event.target.closest('.quick-access-item');
        if (!card) return;
        stripNavigate(card.dataset.id, event);
      });
      strip.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        const card = event.target.closest('.quick-access-item');
        if (!card) return;
        event.preventDefault();
        stripNavigate(card.dataset.id, event);
      });
    }
  }

  // 用户身份就绪后（登录 / 会话恢复完成）加载本地收藏并渲染收藏条。
  // 由 showShell(user) 调用，保证读取 key 与保存 key 均为真实用户名；
  // 换账号登录时也会重新按新账号读取，避免串号。
  window.initQuickAccess = async user => {
    if (!user || !user.username) return;
    const token = ++state.loadToken;
    state.items = [];
    renderStrip();
    try {
      const result = await api('/myai/apijson/manager/quick-access/query', {
        method: 'POST', body: JSON.stringify({}),
      });
      if (token !== state.loadToken || managerCurrentUser?.username !== user.username) return;
      state.items = Array.isArray(result.items) ? result.items : [];
      const legacy = readLegacyItems(user.username);
      if (!state.items.length && legacy.length) {
        const normalized = legacy.slice(0, MAX_ITEMS).map(item => ({ view: item.view, tab: item.tab || null }));
        const migrated = await api('/myai/apijson/manager/quick-access', {
          method: 'POST', body: JSON.stringify({ items: normalized }),
        });
        if (token !== state.loadToken || managerCurrentUser?.username !== user.username) return;
        state.items = migrated.items || [];
        localStorage.removeItem(legacyStorageKey(user.username));
      }
      renderStrip();
    } catch (error) {
      if (token === state.loadToken && managerCurrentUser?.username === user.username) {
        state.items = [];
        renderStrip();
        uiAlert('快捷入口暂时无法加载：' + (error && error.message ? error.message : '请稍后重试'));
      }
    }
  };
  window.renderQuickFavoritesStrip = renderStrip;

  document.addEventListener('DOMContentLoaded', bind);
  if (document.readyState !== 'loading') bind();
})();
