(() => {
  const grid = document.querySelector('#view-app-config .app-config-grid');
  const tabs = document.querySelector('#view-app-config .system-management-tabs');
  const runtimeLogsTab = tabs?.querySelector('#runtimeLogsTab');
  if (!grid || !tabs || !runtimeLogsTab || grid.dataset.categoriesApplied === 'true') return;

  const categories = [
    { id: 'conversation', title: '对话与检索', icon: '<path d="M2.5 3.5h11v7h-6l-3.5 2v-2h-1.5z"/><circle cx="5.5" cy="6.5" r=".5"/><circle cx="8" cy="6.5" r=".5"/><circle cx="10.5" cy="6.5" r=".5"/>', cards: ['群聊 A宝设置', '智能对话', '数据库表策略', '向量collection策略', 'RAG重排序'] },
    { id: 'model', title: '模型参数', icon: '<path d="M2 4h4m3 0h5M2 8h2m3 0h7M2 12h6m3 0h3"/><circle cx="7.5" cy="4" r="1.5"/><circle cx="5.5" cy="8" r="1.5"/><circle cx="9.5" cy="12" r="1.5"/>', cards: ['模型配置', '数据源配置', '模型参数'] },
    { id: 'prompts', title: '提示词配置', icon: '<path d="M3 2.5h10v11H3zM5.5 6h5M5.5 8.5h5M5.5 11h3"/>', cards: ['系统提示词', '查询检索提示词', 'SQLAI提示词', 'Chat引擎提示词', 'A宝提示词'] },
    { id: 'documents', title: '文档导入', icon: '<path d="M4 2h5l3 3v9H4zM9 2v3h3M8 11V7m-1.5 1.5L8 7l1.5 1.5"/>', cards: ['文档导入配置'] },
    { id: 'integrations', title: '接口与集成', icon: '<circle cx="3.5" cy="8" r="1.5"/><circle cx="12.5" cy="4" r="1.5"/><circle cx="12.5" cy="12" r="1.5"/><path d="m5 7.4 6-2.8M5 8.6l6 2.8"/>', cards: ['CORS跨域访问', '接口转发'] },
    { id: 'security', title: '安全与隐私', icon: '<path d="M8 2.5 13 4.5v3.7c0 3-2 4.9-5 6.3-3-1.4-5-3.3-5-6.3V4.5z"/><path d="m5.8 8 1.5 1.5 3-3"/>', cards: ['接口安全', '第三方接口安全策略', '隐私保护'] },
  ];
  const cardByTitle = new Map([...grid.querySelectorAll('.app-config-card')].map(card => [
    card.querySelector('h3')?.textContent.trim(), card,
  ]));
  const groupedCards = new Set();
  const content = document.createElement('div');
  content.className = 'app-config-card-grid';

  const appendCategory = (category, cards) => {
    if (!cards.length) return;
    const heading = document.createElement('h3');
    heading.className = 'sr-only';
    heading.dataset.appConfigCategory = 'app-config';
    heading.textContent = category.title;
    cards.forEach(card => { card.dataset.appConfigCategory = 'app-config'; });
    content.append(heading, ...cards);
  };

  categories.forEach(category => {
    const cards = category.cards.map(title => cardByTitle.get(title)).filter(Boolean);
    cards.forEach(card => groupedCards.add(card));
    appendCategory(category, cards);
  });

  const ungroupedCards = [...cardByTitle.values()].filter(card => !groupedCards.has(card));
  appendCategory({ id: 'other', title: '其他配置' }, ungroupedCards);
  grid.replaceChildren(content);
  addManagerConfigRestoreButtons();
  decorateManagerAppConfigIcons();

  const tab = document.createElement('button');
  tab.type = 'button';
  tab.id = 'appConfigTab';
  tab.dataset.managerAppConfigTab = 'true';
  tab.dataset.appConfigCategory = 'app-config';
  tab.setAttribute('role', 'tab');
  tab.setAttribute('aria-controls', 'managerAppConfigPanel');
  tab.setAttribute('aria-selected', 'true');
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('aria-hidden', 'true');
  icon.setAttribute('viewBox', '0 0 16 16');
  icon.setAttribute('fill', 'none');
  icon.setAttribute('stroke', 'currentColor');
  icon.setAttribute('stroke-width', '1.4');
  icon.innerHTML = categories[1].icon;
  const label = document.createElement('span');
  label.textContent = '系统配置';
  tab.append(icon, label);
  tab.onclick = event => switchView('app-config', true, event);
  tabs.insertBefore(tab, runtimeLogsTab);
  grid.dataset.categoriesApplied = 'true';
  window.selectSystemManagementTab('app-config');
})();
