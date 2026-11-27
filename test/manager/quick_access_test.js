const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/quick-access/quick-access.js', 'utf8');
const styles = fs.readFileSync('static/manager/quick-access/quick-access.css', 'utf8');
const workbenchSource = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
assert.match(source, /positionPanel\(anchor\);[\s\S]*?raiseAgentStudioWorkbenchQuickAccess/, 'favorites settings panel enters the top layer after positioning');
assert.match(styles, /#quickAccessBackdrop\[popover\][^{]*\{[^}]*inset:\s*0;[^}]*margin:\s*0/s, 'promoted quick access backdrop still fills the viewport');
assert.match(styles, /#shell \.quick-access-panel\[popover\][^{]*\{[^}]*margin:\s*0;[^}]*padding:\s*0/s, 'promoted quick access panel keeps its original box geometry');
assert.match(workbenchSource, /function raiseWorkbenchOverlayControls\(\)[\s\S]*?raiseWorkbenchPopover\(quickAccessPanel\)/, 'quick access settings are raised above the workbench');
assert.match(workbenchSource, /function raiseWorkbenchPopover\(element[\s\S]*?\.showPopover\?\.\(\)/, 'raised workbench controls enter the top layer');
assert.match(workbenchSource, /function restoreWorkbenchOverlayControls\(\)[\s\S]*?quickAccessPanel[\s\S]*?removeAttribute\('popover'\)/, 'quick access settings return to the normal layer when work mode closes');
assert.match(source, /function prepareCardFlight\(source\)/, 'card add and remove use a flight transition');
assert.match(source, /addOption\(meta, row\)/, 'pool-card clicks pass the source card into the add transition');
assert.match(source, /removeItem\(item\.id, row\)/, 'delete clicks pass the selected card into the return transition');
assert.match(styles, /\.quick-access-flight-clone\s*\{[^}]*pointer-events:\s*none/, 'flying card clone stays non-interactive');
assert.match(styles, /\.quick-access-flight-target\s*\{\s*visibility:\s*hidden\s*!important;\s*\}/, 'destination card stays hidden during the flight');
assert.match(styles, /height: min\(900px, calc\(100vh - 24px\)\)/, 'quick access panel keeps its anchored popover height');
assert.match(styles, /\.quick-access-panel\[data-placement="left-of-favorites"\][\s\S]*height: 100vh/, 'favorites configuration panel fills the viewport height');
assert.match(styles, /\.quick-access-panel\[data-placement="right-of-workbench"\][\s\S]*right: 0/, 'workbench quick access panel is a right-side drawer');
assert.match(styles, /#shell \.quick-access-panel\s*\{[\s\S]*?animation: quick-access-pop \.6s cubic-bezier\(\.22, 1, \.36, 1\);/, 'anchored quick access panel opens with the favorites drawer timing');
assert.match(styles, /\.quick-access-panel\[data-placement="right-of-workbench"\]\s*\{[\s\S]*?animation: quick-access-drawer-from-right \.6s cubic-bezier\(\.22, 1, \.36, 1\);/, 'workbench quick access drawer opens with the favorites drawer timing');
assert.match(styles, /@supports \(transition-behavior: allow-discrete\)[\s\S]*?#shell \.quick-access-panel\[hidden\][\s\S]*?transform: translateY\(-6px\) scale\(\.98\)[\s\S]*?transition-duration: \.5s;/, 'quick access panel closes with a soft transition');
assert.match(styles, /#shell \.quick-access-panel\[data-placement="right-of-workbench"\]\[hidden\]\s*\{\s*transform: translateX\(100%\);\s*\}/, 'workbench quick access drawer slides out when closed');
assert.match(styles, /\.quick-access-backdrop\[hidden\][\s\S]*?opacity: 0[\s\S]*?transition-duration: \.5s;/, 'workbench backdrop fades out with the panel');
assert.match(styles, /#shell\[data-theme="ocean"\] \.quick-access-panel,[\s\S]*?--brand:#0b7273;/, 'ocean theme uses the favorites green for quick access');
assert.match(styles, /#shell\[data-theme="aurora"\] \.quick-access-panel\s*\{\s*--brand:#3b78c6;/, 'aurora theme keeps its blue for quick access');
assert.match(styles, /\.quick-access-pool-scroll\s*\{[^}]*padding: 2px 25px 12px;/, 'pool cards use the same horizontal inset as selected cards');
assert.match(styles, /\.quick-access-pool-group\s*\{[^}]*gap: 8px;/, 'pool cards use the same gap as selected cards');

function detach(node) {
  if (!node || !node.parent || !Array.isArray(node.parent.children)) return;
  const index = node.parent.children.indexOf(node);
  if (index >= 0) node.parent.children.splice(index, 1);
}

function makeElement(id, tag = 'div') {
  const handlers = {};
  const classes = new Set();
  const el = {
    id,
    tag,
    hidden: false,
    value: '',
    _innerHTML: '',
    textContent: '',
    _className: '',
    style: { setProperty() {} },
    dataset: {},
    attrs: {},
    children: [],
    handlers,
    _scrollWidth: null,
    _clientWidth: null,
    get scrollWidth() { return this._scrollWidth !== null ? this._scrollWidth : Math.max(0, (this.textContent || '').length * 10); },
    set scrollWidth(v) { this._scrollWidth = v; },
    get clientWidth() { return this._clientWidth !== null ? this._clientWidth : 40; },
    set clientWidth(v) { this._clientWidth = v; },
    get innerHTML() { return this._innerHTML; },
    set innerHTML(value) { this._innerHTML = value; this.children = []; },
    get className() { return this._className; },
    set className(value) {
      this._className = value;
      classes.clear();
      String(value || '').split(/\s+/).filter(Boolean).forEach(cls => classes.add(cls));
    },
    classList: {
      add: cls => { classes.add(cls); el._className = Array.from(classes).join(' '); },
      remove: cls => { classes.delete(cls); el._className = Array.from(classes).join(' '); },
      toggle: (cls, force) => { const on = force === undefined ? !classes.has(cls) : !!force; if (on) classes.add(cls); else classes.delete(cls); el._className = Array.from(classes).join(' '); },
      contains: cls => classes.has(cls),
    },
    setAttribute(key, value) { this.attrs[key] = String(value); },
    getAttribute(key) { return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null; },
    removeAttribute(key) { delete this.attrs[key]; },
    querySelectorAll(selector) {
      const parts = String(selector).split(',').map(s => s.trim().replace(/^\./, ''));
      const found = [];
      (function walk(node) {
        node.children.forEach(child => {
          const classes = String(child.className || '').split(/\s+/);
          if (parts.some(p => classes.includes(p))) found.push(child);
          walk(child);
        });
      })(this);
      return found;
    },
    append(...kids) { kids.forEach(kid => { kid.parent = this; this.children.push(kid); }); },
    appendChild(kid) { detach(kid); this.append(kid); return kid; },
    insertBefore(kid, ref) {
      detach(kid);
      const index = ref ? this.children.indexOf(ref) : -1;
      kid.parent = this;
      if (index < 0) this.children.push(kid);
      else this.children.splice(index, 0, kid);
      return kid;
    },
    contains(node) {
      for (let current = node; current; current = current.parent || null) if (current === el) return true;
      return false;
    },
    get lastElementChild() { return this.children[this.children.length - 1] || null; },
    get nextElementSibling() {
      if (!this.parent) return null;
      const siblings = this.parent.children;
      return siblings[siblings.indexOf(this) + 1] || null;
    },
    addEventListener(type, fn) { (handlers[type] = handlers[type] || []).push(fn); },
    fire(type, event = {}) { (handlers[type] || []).forEach(fn => fn({ preventDefault() {}, stopPropagation() {}, target: this, ...event })); },
    getBoundingClientRect() { return { left: 100, top: 120, bottom: 145, right: 260, width: 160, height: 25 }; },
    focus() {},
    closest(selector) {
      let node = this;
      while (node) {
        const classes = String(node.className || '').split(/\s+/);
        if (selector === '.quick-access-item' && classes.includes('quick-access-item')) return node;
        if (selector === '.quick-access-item-delete' && classes.includes('quick-access-item-delete')) return node;
        if (selector === '[data-action="delete"]' && node.dataset && node.dataset.action === 'delete') return node;
        if (selector === '#quickAccessPanel' && node.id === 'quickAccessPanel') return node;
        if (selector === '#quickAccessTrigger' && node.id === 'quickAccessTrigger') return node;
        node = node.parent || null;
      }
      return null;
    },
  };
  return el;
}

function createHarness(seedItems, options = {}) {
  const { readyState = 'complete', user = { username: 'tester', is_admin: true }, seedStorage } = options;
  const nodes = new Map();
  const register = (id, tag) => { const el = makeElement(id, tag); nodes.set(id, el); return el; };
  register('quickAccessTrigger', 'button');
  register('quickAccessPanel', 'div').hidden = true;
  register('quickAccessBackdrop', 'div').hidden = true;
  register('quickAccessBack', 'button').hidden = true;
  register('quickAccessClose', 'button');
  register('quickAccessList', 'div');
  register('quickAccessEmpty', 'p').hidden = true;
  register('quickAccessPool', 'div');
  register('quickFavoritesStrip', 'div').hidden = true;
  register('personalFavoritesPanel', 'div').hidden = true;
  register('openPersonalFavorites', 'button');
  const drawer = register('favoritesDrawer', 'section');
  drawer.getBoundingClientRect = () => ({ left: 840, top: 0, right: 1280, bottom: 800, width: 440, height: 800 });
  // mirror the real DOM: list/empty/pool/back live inside the panel
  nodes.get('quickAccessPanel').append(
    nodes.get('quickAccessList'),
    nodes.get('quickAccessEmpty'),
    nodes.get('quickAccessPool'),
    nodes.get('quickAccessBack')
  );
  const activityContent = register('userActivityContent', 'div');
  activityContent.hidden = true;

  const calls = { switchView: [], documentationTab: [], tabs: [], commonTool: [], userActivity: [], alert: null, api: [] };
  const storage = new Map();
  if (seedStorage) { for (const [key, value] of seedStorage) storage.set(key, value); }
  let serverItems = options.serverItems || seedItems || [];
  const domReady = [];
  const context = {
    console,
    Date,
    Math,
    JSON,
    localStorage: {
      getItem: key => (storage.has(key) ? storage.get(key) : null),
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: key => storage.delete(key),
    },
    api: (url, options = {}) => {
      calls.api.push(url);
      if (url.endsWith('/query')) return Promise.resolve({ items: serverItems });
      serverItems = JSON.parse(options.body).items.map(item => ({ id: `${item.view}:${item.tab || ''}`, title: item.view, ...item }));
      return Promise.resolve({ items: serverItems });
    },
    managerCurrentUser: user,
    $: id => nodes.get(id) || null,
    uiAlert: message => { calls.alert = message; },
    switchView: (name, _updateHistory, _event, tab) => {
      calls.switchView.push(name);
      calls.documentationTab.push(tab);
    },
    switchDataManagementTab: tab => calls.tabs.push(tab),
    window: {
      innerWidth: 1280,
      innerHeight: 800,
      addEventListener() {},
      switchCommonTool: tab => calls.commonTool.push(tab),
      openUserActivity: username => { calls.userActivity.push(username); },
      selectSystemManagementTab() {},
    },
    document: {
      readyState,
      addEventListener(type, fn) { if (type === 'DOMContentLoaded') domReady.push(fn); },
      querySelector: selector => selector === '.favorites-drawer' ? drawer : null,
      querySelectorAll: () => [],
      createElement: tag => makeElement('', tag),
      body: makeElement('body', 'body'),
    },
  };
  vm.runInNewContext(source, context);
  return { nodes, calls, storage, get serverItems() { return serverItems; }, window: context.window, domReady, login: nextUser => { context.managerCurrentUser = nextUser; } };
}

function collectByClass(root, cls) {
  const found = [];
  (function walk(node) {
    if (!node || !node.children) return;
    node.children.forEach(child => {
      const classes = String(child.className || '').split(/\s+/);
      if (classes.includes(cls)) found.push(child);
      walk(child);
    });
  })(root);
  return found;
}

const flush = () => new Promise(resolve => setTimeout(resolve, 0));

function testCardFlight() {
  const appended = [];
  const cloneClasses = new Set();
  const targetClasses = new Set();
  const clone = {
    style: {},
    classList: { add: name => cloneClasses.add(name) },
    setAttribute() {},
    removeAttribute() {},
    querySelector() { return null; },
    remove() { this.removed = true; },
    animate(keyframes, options) { this.keyframes = keyframes; this.options = options; return this.animation = {}; },
  };
  const sourceNode = {
    getBoundingClientRect: () => ({ left: 10, top: 20, width: 100, height: 40 }),
    cloneNode: () => clone,
  };
  const target = {
    classList: {
      add: name => targetClasses.add(name),
      remove: name => targetClasses.delete(name),
    },
    getBoundingClientRect: () => ({ left: 40, top: 80, width: 200, height: 80 }),
  };
  const start = source.indexOf('  function prepareCardFlight(source) {');
  const end = source.indexOf('  function addOption(', start);
  const context = {
    sourceNode,
    window: { matchMedia: () => ({ matches: false }), getComputedStyle: () => ({}) },
    document: { body: { append: item => appended.push(item) } },
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end) + '\nglobalThis.flight = prepareCardFlight(sourceNode);', context);
  assert.equal(appended.length, 1, 'flight creates a visual clone of the source card');
  context.flight(target);
  assert.equal(targetClasses.has('quick-access-flight-target'), true, 'destination stays hidden while the card flies');
  assert.equal(clone.options.duration, 460, 'card transition uses the configured short duration');
  assert.match(clone.keyframes[1].transform, /translate\(30px, 60px\).*scale\(2, 2\)/, 'clone animates from source geometry to destination geometry');
  clone.animation.onfinish();
  assert.equal(clone.removed, true, 'flight clone is removed after animation');
  assert.equal(targetClasses.has('quick-access-flight-target'), false, 'destination is restored after animation');
}

async function main() {
  testCardFlight();
  const seedItems = [
    { id: 'a1', title: '数据导入', view: 'data-distribution', tab: 'import' },
    { id: 'a2', title: '向量数据库', view: 'vector', tab: null },
    { id: 'a3', title: '使用记录', view: 'users', tab: '__activity__' },
    { id: 'a4', title: '模板管理', view: 'template', tab: null },
    { id: 'a5', title: '智能对话', view: 'chat', tab: null },
  ];
  const harness = createHarness(seedItems);
  const { nodes, calls, window: win } = harness;
  await win.initQuickAccess({ username: 'tester', is_admin: true });
  let raisedQuickAccess = 0;
  win.raiseAgentStudioWorkbenchQuickAccess = () => { raisedQuickAccess += 1; };

  const panel = nodes.get('quickAccessPanel');
  const trigger = nodes.get('quickAccessTrigger');
  const list = nodes.get('quickAccessList');
  const back = nodes.get('quickAccessBack');
  const pool = nodes.get('quickAccessPool');

  // ---- open: selected rendered, pool lists ALL options grouped by category ----
  trigger.fire('click');
  assert.equal(panel.hidden, false, 'panel opens on trigger click');
  assert.equal(nodes.get('quickAccessBackdrop').hidden, false, 'workbench backdrop opens with the drawer');
  assert.equal(panel.dataset.placement, 'right-of-workbench', 'workbench trigger opens the right-side drawer');
  assert.equal(panel.style.right, '0px', 'workbench quick access drawer is flush with the right edge');
  assert.equal(panel.style.top, '0px', 'workbench quick access drawer starts at the top edge');
  assert.equal(back.hidden, true, 'back hidden without a navigation record');
  assert.equal(list.children.length, 5, 'five selected rows rendered');
  const poolItems = collectByClass(pool, 'quick-access-pool-item');
  assert.equal(poolItems.length, 24, 'pool lists all 24 options');
  assert.ok(poolItems.every(item => item.tag === 'button' && item.children.length === 2), 'pool cards are buttons without nested add controls');
  const groupTitles = pool.children.map(group => group.children[0].textContent);
  assert.deepEqual(groupTitles, ['AI工作区', '知识资产', '数据管理', '常用工具', '文档手册', '运维与管理'], 'pool grouped by the six categories');
  const collectedMarkers = poolItems.filter(item => item.classList.contains('is-collected'));
  assert.equal(collectedMarkers.length, 5, 'five collected options are marked in pool');

  assert.deepEqual(
    poolItems.filter(item => item.dataset.view === 'tools').map(item => item.dataset.tab),
    ['help', 'docs', 'custom'],
    'document shortcuts point directly to the three tabs'
  );

  const docs = createHarness([
    { id: 'tools:custom', view: 'tools', tab: 'custom' },
    { id: 'tools:help', view: 'tools', tab: 'help' },
  ]);
  await docs.window.initQuickAccess({ username: 'tester', is_admin: true });
  docs.nodes.get('quickAccessTrigger').fire('click');
  const docsList = docs.nodes.get('quickAccessList');
  for (const row of docsList.children) docsList.fire('click', { target: row });
  assert.deepEqual(docs.calls.switchView, ['tools', 'tools']);
  assert.deepEqual(docs.calls.documentationTab, ['custom', 'help']);

  // ---- navigate to activity tab: switches to users view and opens activity ----
  const activityRow = list.children.find(row => row.children[1].textContent === '使用记录');
  list.fire('click', { target: activityRow });
  assert.deepEqual(calls.switchView, ['users'], 'switchView called with users view');
  assert.deepEqual(calls.userActivity, [''], 'use-record option opens user activity block');
  assert.equal(panel.hidden, true, 'panel closes after navigation');
  assert.equal(nodes.get('quickAccessBackdrop').hidden, true, 'backdrop closes after navigation');
  trigger.fire('click');
  assert.equal(back.hidden, false, 'back visible after navigation record exists');

  // ---- back: restores previous view ----
  back.fire('click');
  assert.deepEqual(calls.switchView, ['users', 'dashboard'], 'back switches to recorded source view');
  assert.equal(panel.hidden, true, 'panel closed after back');
  trigger.fire('click');
  assert.equal(back.hidden, true, 'back hidden again after record consumed');

  // ---- add to the 6-item cap: stays open, marks collected, then disables remaining adds ----
  const distributionItem = collectByClass(pool, 'quick-access-pool-item').find(item =>
    item.children[1].textContent === '数据分发'
  );
  assert.equal(distributionItem.disabled, false, 'uncollected option add button enabled');
  let addClickStopped = false;
  distributionItem.fire('click', { stopPropagation() { addClickStopped = true; } });
  assert.equal(addClickStopped, true, 'adding stops the outside-click handler after card re-render');
  await flush();
  assert.equal(panel.hidden, false, 'panel stays open after adding an option');
  let stored = harness.serverItems;
  assert.equal(stored.length, 6, 'sixth option added, reaching the cap');
  assert.equal(stored[5].view, 'data-distribution');
  assert.equal(stored[5].tab, 'distribution');
  assert.equal(list.children.length, 6, 'selected list shows 6 rows');

  // pool now full: uncollected add buttons disabled
  const integrationItem = collectByClass(pool, 'quick-access-pool-item').find(item =>
    item.children[1].textContent === '数据集成'
  );
  assert.equal(integrationItem.disabled, true, 'add button disabled once cap reached');
  integrationItem.fire('click');
  await flush();
  stored = harness.serverItems;
  assert.equal(stored.length, 6, 'no option added beyond the cap');

  // ---- overflow tooltip: only truncated titles get the shared tooltip attribute ----
  // short title (智能对话 4字): 4*10=40, clientWidth 40 → not truncated → no tooltip
  // long title (向量数据库 5字): 5*10=50 > 40 → truncated → tooltip
  trigger.fire('click'); // close
  trigger.fire('click'); // open
  const shortTitle = list.children.find(row => row.children[1].textContent === '智能对话').children[1];
  assert.equal(shortTitle.getAttribute('data-manager-tooltip-text'), null, 'no tooltip when title fits');
  const longTitleRow = list.children.find(row => row.children[1].textContent === '向量数据库');
  assert.equal(
    longTitleRow.children[1].getAttribute('data-manager-tooltip-text'),
    '向量数据库',
    'truncated selected title gets full-text tooltip'
  );
  assert.ok(!collectByClass(pool, 'quick-access-pool-item').some(item =>
    item.children[1].textContent === '数据工坊'
  ), 'workbench is no longer a quick-access option');
  const shortPoolLabel = collectByClass(pool, 'quick-access-pool-item').find(item =>
    item.children[1].textContent === '智能对话'
  ).children[1]; // 4 字 → fits
  assert.equal(shortPoolLabel.getAttribute('data-manager-tooltip-text'), null, 'no pool tooltip when label fits');
  // remove a selected item → render happens → detection still consistent on fresh nodes
  list.fire('click', { target: list.children[list.children.length - 1].children[2] });
  assert.equal(list.children.length, 5, 'selected list back to 5 rows');
  const freshLongTitle = list.children.find(row => row.children[1].textContent === '向量数据库').children[1];
  assert.equal(
    freshLongTitle.getAttribute('data-manager-tooltip-text'),
    '向量数据库',
    'tooltip re-attached after re-render'
  );
  // re-add 数据分发 to restore the 6-item state for the following sections
  const restoredDistribution = collectByClass(pool, 'quick-access-pool-item').find(item =>
    item.children[1].textContent === '数据分发'
  );
  restoredDistribution.fire('click');
  await flush();
  assert.equal(list.children.length, 6, 'six items restored for later sections');

  // ---- selected delete: frees a slot and re-enables the pool add ----
  const newRow = list.children[5];
  const deleteButton = newRow.children[2];
  assert.ok(deleteButton, 'delete button rendered on selected row');
  assert.equal(deleteButton.dataset.action, 'delete', 'delete button is the remove action');
  list.fire('click', { target: deleteButton });
  await flush();
  stored = harness.serverItems;
  assert.equal(stored.length, 5, 'selected item removed, slot freed');
  assert.equal(list.children.length, 5, 'selected list back to 5 rows');
  const integrationRestored = collectByClass(pool, 'quick-access-pool-item').find(item =>
    item.children[1].textContent === '数据集成'
  );
  assert.equal(integrationRestored.disabled, false, 'add button re-enabled after slot freed');

  // ---- favorites strip: renders selected cards at top of 个人收藏箱 ----
  const strip = nodes.get('quickFavoritesStrip');
  const favoritesPanel = nodes.get('personalFavoritesPanel');
  if (!nodes.get('quickAccessPanel').hidden) trigger.fire('click');
  win.renderQuickFavoritesStrip();
  assert.equal(strip.hidden, false, 'strip visible after render');
  let stripCards = collectByClass(strip, 'quick-access-item');
  const configure = strip.children.find(child => child.className === 'quick-favorites-configure');
  assert.ok(configure, 'favorites strip exposes a configuration button');
  raisedQuickAccess = 0;
  configure.fire('click');
  assert.equal(raisedQuickAccess, 1, 'configuration panel asks the workbench to raise it after positioning');
  assert.equal(nodes.get('quickAccessPanel').hidden, false, 'configuration button opens My Favorites settings');
  assert.equal(configure.getAttribute('aria-expanded'), 'true', 'configuration button exposes expanded state');
  assert.equal(nodes.get('quickAccessPanel').style.left, '440px', 'configuration panel touches the left edge of the favorites drawer');
  assert.equal(nodes.get('quickAccessPanel').dataset.placement, 'left-of-favorites', 'configuration panel uses the favorites side-drawer placement');
  assert.equal(nodes.get('quickAccessPanel').style.top, '0px', 'configuration panel reaches the top edge of the viewport');
  configure.fire('click');
  assert.equal(nodes.get('quickAccessPanel').hidden, true, 'configuration button toggles the panel closed');
  assert.equal(stripCards.length, 5, 'strip shows the five selected cards');
  assert.equal(stripCards[0].children[1].textContent, '数据导入', 'first card title matches first selected item');
  // clicking a strip card navigates and closes the favorites drawer
  favoritesPanel.hidden = false;
  strip.fire('click', { target: stripCards[0] });
  assert.deepEqual(calls.switchView.slice(-1), ['data-distribution'], 'strip card navigates to its view');
  assert.equal(favoritesPanel.hidden, true, 'favorites drawer closes after strip navigation');
  // reopen the quick-access panel: the return origin from strip navigation is available
  trigger.fire('click');
  assert.equal(back.hidden, false, 'strip navigation records a return origin');
  back.fire('click');
  assert.equal(calls.switchView[calls.switchView.length - 1], 'dashboard', 'back restores the source view');
  trigger.fire('click'); // close panel again

  console.log('PASS quick access cap-6: groups/all-options/activity-jump/back/add-cap/delete-frees-slot');
}

async function loginTimingTest() {
  // 复现真实时序：页面加载时 checkLogin() 的 /me 尚未返回，DOMContentLoaded
  // 触发时 managerCurrentUser 仍为 null。此时绝不能读取 localStorage——
  // 否则会退回 guest key，与登录后保存时的真实用户名 key 不一致，刷新即丢失。
  const seedStorage = new Map([
    ['jxai.manager.quick-access.guest', JSON.stringify([{ id: 'g1', title: '误导数据', view: 'chat', tab: null }])],
    ['jxai.manager.quick-access.tester', JSON.stringify([{ id: 'a1', title: '数据导入', view: 'data-distribution', tab: 'import' }])],
  ]);
  const harness = createHarness(null, { readyState: 'loading', user: null, seedStorage, serverItems: [] });
  const { nodes, window: win, domReady, login, calls } = harness;

  assert.equal(domReady.length, 1, 'DOMContentLoaded listener registered while document is loading');
  domReady[0](); // DOMContentLoaded fires with identity not yet ready

  const trigger = nodes.get('quickAccessTrigger');
  const list = nodes.get('quickAccessList');
  trigger.fire('click');
  assert.equal(list.children.length, 0, 'guest fallback data is NOT loaded while identity is unknown');
  trigger.fire('click'); // close

  // 模拟 showShell(user) 的真实顺序：先 managerCurrentUser=user，再 initQuickAccess(user)
  login({ username: 'tester', is_admin: true });
  await win.initQuickAccess({ username: 'tester', is_admin: true });
  trigger.fire('click');
  assert.equal(list.children.length, 1, 'legacy favorite is migrated after the account is known');
  assert.equal(list.children[0].children[1].textContent, '数据导入', 'migrated item belongs to the signed-in account');
  assert.ok(calls.api.includes('/jxai/apijson/manager/quick-access/query'), 'account-scoped server API loads after login');
  assert.equal(harness.storage.has('jxai.manager.quick-access.tester'), false, 'legacy local copy is removed after successful migration');

  const emptyHarness = createHarness([], { user: { username: 'empty-user', is_admin: false } });
  await emptyHarness.window.initQuickAccess({ username: 'empty-user', is_admin: false });
  const emptyStrip = emptyHarness.nodes.get('quickFavoritesStrip');
  assert.equal(emptyStrip.hidden, false, 'empty favorites still expose the configuration area');
  assert.ok(emptyStrip.children.some(child => child.className === 'quick-favorites-configure'), 'empty favorites still expose configuration button');

  console.log('PASS quick access login-timing: no guest-key read; loads after initQuickAccess');
}

async function dragReorderTest() {
  const seedItems = [
    { id: 'g1', title: '智能对话', view: 'chat', tab: null },
    { id: 'g2', title: '向量数据库', view: 'vector', tab: null },
    { id: 'g3', title: '模板管理', view: 'template', tab: null },
  ];
  const harness = createHarness(seedItems);
  const { nodes, window: win } = harness;
  await win.initQuickAccess({ username: 'tester', is_admin: true });
  const list = nodes.get('quickAccessList');
  const strip = nodes.get('quickFavoritesStrip');
  nodes.get('quickAccessTrigger').fire('click');
  assert.equal(list.children[0].draggable, true, 'selected panel cards are draggable');
  const transfer = { setData() {}, effectAllowed: '' };

  // 从移除按钮按下时不能开始整卡拖动
  const deleteButton = list.children[0].children[2];
  list.fire('pointerdown', { target: deleteButton });
  list.fire('dragstart', { target: list.children[0], dataTransfer: transfer });
  assert.equal(list.children[0].classList.contains('is-dragging'), false, 'drag from the remove button does not start reordering');

  // 把第一张卡片拖到全部卡片之后 → 追加并保存
  const first = list.children[0];
  list.fire('dragstart', { target: first, dataTransfer: transfer });
  assert.equal(first.classList.contains('is-dragging'), true, 'dragged card is marked');
  assert.equal(list.classList.contains('is-drag-sorting'), true, 'panel list announces drag sorting');
  list.fire('dragover', { clientX: 0, clientY: 1000, dataTransfer: { dropEffect: '' } });
  assert.equal(list.children[list.children.length - 1], first, 'pointer below every card appends the dragged card');
  list.fire('drop', { dataTransfer: {} });
  list.fire('dragend', {});
  await flush();
  assert.deepEqual(harness.serverItems.map(item => item.view), ['vector', 'template', 'chat'], 'panel drag order is saved');
  assert.deepEqual(list.children.map(card => card.children[1].textContent), ['向量数据库', '模板管理', '智能对话'], 'panel renders the saved order');

  // 个人收藏箱顶部卡片复用同一拖动排序行为
  const stripCards = () => Array.from(strip.children).filter(child => String(child.className).split(/\s+/).includes('quick-access-item'));
  assert.equal(stripCards()[0].draggable, true, 'favorites strip cards are draggable');
  const last = stripCards()[2];
  strip.fire('dragstart', { target: last, dataTransfer: transfer });
  strip.fire('dragover', { clientX: 0, clientY: 0, dataTransfer: { dropEffect: '' } });
  assert.equal(stripCards()[0], last, 'dragging above the first card moves the card to the front');
  strip.fire('drop', { dataTransfer: {} });
  strip.fire('dragend', {});
  await flush();
  assert.deepEqual(harness.serverItems.map(item => item.view), ['chat', 'vector', 'template'], 'strip drag order is saved');

  // 拖到卡片区域外松手视为取消，恢复已保存顺序
  const stripFirst = stripCards()[0];
  strip.fire('dragstart', { target: stripFirst, dataTransfer: transfer });
  strip.fire('dragover', { clientX: 0, clientY: 1000, dataTransfer: { dropEffect: '' } });
  strip.fire('dragend', {});
  await flush();
  assert.deepEqual(stripCards().map(card => card.children[1].textContent), ['智能对话', '向量数据库', '模板管理'], 'cancelled drag restores the previous order');

  console.log('PASS quick access drag-sort: panel and favorites strip reorder; remove button and outside drop guarded');
}

main().then(loginTimingTest).then(dragReorderTest).catch(error => { console.error(error); process.exitCode = 1; });
