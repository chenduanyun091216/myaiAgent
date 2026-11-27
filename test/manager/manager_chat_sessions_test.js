const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/chat/sessions.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const navigation = fs.readFileSync('static/manager/navigation-controller.js', 'utf8');
const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
assert.match(enterpriseCss, /#shell \.chat-session-pin \{[^}]*position: absolute;[^}]*top: 3px;[^}]*left: 6px;[^}]*font-size: 12px;[^}]*transform: rotate\(-32deg\);/ , 'pinned conversations overlay the WiChat pushpin marker without shifting text');
assert.doesNotMatch(enterpriseCss, /\/\* P2-4:[\s\S]*?transition-duration:\s*var\(--motion-base\)/,
  'the global P2-4 rule does not add transitions to chat rows and form controls');
assert.match(enterpriseCss, /body:has\(#shell:is\(\[data-theme="ocean"\],\[data-theme="white"\],\[data-theme="aurora"\]\)\)\s+#shell \.chat-workspace \.chat-sidebar \.chat-session\.batch\s*\{[^}]*padding-left:\s*36px/s,
  'Smart Chat batch rows keep their text clear of the checkbox under theme styling');
assert.match(enterpriseCss, /body:has\(#shell:is\(\[data-theme="ocean"\],\[data-theme="white"\],\[data-theme="aurora"\]\)\)\s+#shell \.agent-studio-workbench-conversations \.chat-session\.batch\s*\{[^}]*padding-left:\s*36px/s,
  'Agent Studio batch rows keep their text clear of the checkbox under theme styling');
assert.match(enterpriseCss, /#shell:not\(\[data-layout="topbar"\]\) \.sidebar-actions\s*\{[^}]*grid-auto-rows:\s*30px;[^}]*align-content:\s*end/s,
  'desktop sidebar action rows stay compact when the rail expands');
const renderer = fs.readFileSync('static/manager/chat/renderer.js', 'utf8');
assert.match(renderer, /function renderManagerChatSessions\(\)[\s\S]*?row\.outerHTML!==markup[\s\S]*?list\.insertBefore\(row,cursor\|\|selectAll\)/, 'chat session rendering reconciles cards in place instead of replacing the list');
assert.doesNotMatch(renderer, /\$\('managerChatSessions'\)\.innerHTML=/, 'rendering a chat message does not rebuild every history card');
assert.match(scripts, /chat\/renderer\.js\?v=[^"\s]*20261104-session-dom-reconcile-01/, 'the reconciled chat renderer uses a fresh cache key');
assert.match(scripts, /chat\/sessions\.js\?v=[^"\s]*20261104-grid-gap-settle-01/, 'chat session deletion uses the refreshed grid-gap behavior');
const collapseGap = setup();
let deleteMotionOptions;
const deleteMotionRow = {dataset: {session: 'remove'}, nextElementSibling: {matches: selector => selector === '[data-session]'}};
collapseGap.context.$ = id => id === 'managerChatSessions' ? {querySelectorAll: () => [deleteMotionRow]} : null;
collapseGap.context.getComputedStyle = () => ({rowGap: '5px'});
collapseGap.context.animateManagerCardDelete = (_row, options) => { deleteMotionOptions = options; };
class ChatRow {
  constructor(markup) {
    this.outerHTML = markup;
    this.dataset = {session: markup.match(/data-session="([^"]*)"/)?.[1]};
    this.className = markup.match(/class="([^"]*)"/)?.[1] || '';
    this.classList = {contains: name => this.className.split(/\s+/).includes(name)};
    this.parentNode = null;
  }
  matches(selector) { return selector === '[data-session]' ? Boolean(this.dataset.session) : false; }
  get nextElementSibling() { const siblings = this.parentNode?.children || []; return siblings[siblings.indexOf(this) + 1] || null; }
  replaceWith(row) { this.parentNode.insertBefore(row, this); this.remove(); }
  remove() { if (this.parentNode) { this.parentNode.children = this.parentNode.children.filter(child => child !== this); this.parentNode = null; } }
}
const chatRows = ['a', 'b', 'c'].map(id => new ChatRow(`<button data-session="${id}"></button>`));
const selectAll = new ChatRow('');
selectAll.className = 'chat-select-all';
selectAll.classList = {contains: name => name === 'chat-select-all'};
const sessionList = {children: [...chatRows, selectAll], insertBefore(row, reference) {
  row.remove();
  const index = reference ? this.children.indexOf(reference) : this.children.length;
  this.children.splice(index < 0 ? this.children.length : index, 0, row);
  row.parentNode = this;
}};
sessionList.children.forEach(row => { row.parentNode = sessionList; });
const reconcileContext = {
  managerChat: {sessions: ['a', 'b', 'c'].map(session_id => ({session_id})), currentId: 'b', selectedIds: [], batchMode: false},
  $: id => id === 'managerChatSessions' ? sessionList : null,
  escapeHtml: value => String(value),
  document: {createElement: () => ({content: {}, set innerHTML(markup) { this.content.firstElementChild = new ChatRow(markup); }})},
};
vm.runInNewContext(renderer.slice(renderer.indexOf('function managerChatSessionMarkup('),
  renderer.indexOf('function managerChatMetricMarkup(')), reconcileContext);
reconcileContext.renderManagerChatSessions();
const retainedRows = sessionList.children.slice(1, 3);
reconcileContext.managerChat.sessions = reconcileContext.managerChat.sessions.filter(item => item.session_id !== 'a');
reconcileContext.renderManagerChatSessions();
assert.equal(sessionList.children[0], retainedRows[0], 'deleting one history card keeps the next card DOM node in place');
assert.equal(sessionList.children[1], retainedRows[1], 'deleting one history card keeps following card DOM nodes in place');
assert.equal(sessionList.children[2], selectAll, 'the batch select control remains in place');
assert.ok(renderer.indexOf('class="chat-session-pin"') < renderer.indexOf('class="chat-session-name"') && !renderer.includes('<span class="chat-session-name">${item.is_pinned'), 'the pin is a sibling of the name instead of inline content');
assert.ok(renderer.includes("${item.is_pinned?' is-pinned':''}"), 'pinned session rows expose a state class');
assert.match(enterpriseCss, /#shell \.chat-session:not\(\.batch\) \{ padding-left: 14px; \}/, 'session card text keeps a small gap from the left border');
assert.ok(navigation.includes("if(name==='chat'&&typeof initManagerChat==='function'&&managerCurrentUser)Promise.resolve(initManagerChat(managerCurrentUser.username))"), 'chat entry guards the user before initializing');
assert.ok(navigation.indexOf('initManagerChat(managerCurrentUser.username)') < navigation.indexOf('if(!firstVisit)return;'), 'chat re-entry retries an unsuccessful initial load');
assert.match(source, /managerChatReadWithRetry\('\/jxai\/apijson\/sessions\/user\/list'/, 'the session list retries transient read failures automatically');
assert.ok(scripts.indexOf('chat/sessions.js') < scripts.indexOf('manager-core.js'), 'chat session functions load before their initialization call');

function setup({prompt = 'renamed', confirm = true, respond} = {}) {
  const calls = [], alerts = [], renders = [];
  const input = {value: '', focusCount: 0, focus() { this.focusCount++; }};
  const databaseSearch = {checked: false};
  const managerChat = {
    userCode: '', sessions: [], currentId: '', mode: 'search', sqlMode: 'toolkit',
    activeRuns: new Map(), selectedIds: [], batchMode: false,
  };
  const context = {
    managerChat,
    managerChatSqlMode: 'toolkit',
    managerChatModeStorage: 'chat-mode',
    AbortController, setTimeout, clearTimeout,
    localStorage: {values: new Map(), setItem(key, value) { this.values.set(key, value); }},
    $: id => id === 'managerChatInput' ? input : id === 'managerChatDatabaseSearch' ? databaseSearch : null,
    renderManagerChat() { renders.push({currentId: managerChat.currentId, sessions: managerChat.sessions.length}); },
    api: async (url, options) => {
      const call = {url, options, body: options?.body ? JSON.parse(options.body) : null};
      calls.push(call);
      if (respond) return respond(call);
      if (url.endsWith('/sessions/user/list')) return {sessions: [{session_id: 'saved-1', session_name: 'old name', mode: 'search', message_count: 1}]};
      if (url.endsWith('/sessions/get')) return {success: true, messages: [{role: 'user', content: 'hello'}], message_count: 1};
      return {success: true};
    },
    uiPrompt: async () => prompt,
    uiConfirm: async () => confirm,
    uiAlert: async message => { alerts.push(message); },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('static/manager/shared/card-delete-motion.js', 'utf8'), context);
  vm.runInContext(source, context);
  return {context, calls, alerts, renders, input, databaseSearch};
}

(async () => {
  await collapseGap.context.animateManagerChatDelete('remove');
  assert.equal(deleteMotionOptions.collapseGap, 5, 'single chat deletion collapses the session list row gap with the card');
  const loaded = setup();
  await loaded.context.initManagerChat('alice');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(loaded.calls[0].url, '/jxai/apijson/sessions/user/list');
  assert.deepEqual(loaded.calls[0].body, {name_code: 'alice'});
  assert.equal(loaded.calls[1].url, '/jxai/apijson/sessions/get');
  assert.deepEqual(loaded.calls[1].body, {session_id: 'saved-1'});
  assert.equal(loaded.context.managerChat.currentId, 'saved-1');
  assert.deepEqual(Array.from(loaded.context.managerChat.sessions[0].messages, item => item.content), ['hello']);
  assert.equal(loaded.context.managerChat.sessions[0].messagesLoaded, true);
  assert.equal(loaded.context.managerChat.mode, 'search');

  const savedMode = setup({respond: async call => {
    if (call.url.endsWith('/user/list')) return {sessions: [
      {session_id: 'a', mode: 'llm', database_search: false},
      {session_id: 'b', mode: 'search', database_search: true},
      {session_id: 'legacy', mode: 'search'},
    ]};
    if (call.url.endsWith('/sessions/get')) return {messages: []};
    return {success: true};
  }});
  await savedMode.context.initManagerChat('alice');
  assert.equal(savedMode.context.managerChat.mode, 'llm');
  assert.equal(savedMode.databaseSearch.checked, false);
  const select = id => {
    savedMode.context.managerChat.currentId = id;
    savedMode.context.applyManagerChatMode(savedMode.context.managerChatCurrent());
  };
  select('b');
  assert.equal(savedMode.context.managerChat.mode, 'search');
  assert.equal(savedMode.databaseSearch.checked, true);
  select('legacy');
  assert.equal(savedMode.databaseSearch.checked, false, 'old sessions use the default instead of inheriting the last session');
  select('b');
  savedMode.databaseSearch.checked = false;
  const disabled = savedMode.context.persistManagerChatMode();
  savedMode.databaseSearch.checked = true;
  const enabled = savedMode.context.persistManagerChatMode();
  select('a');
  await Promise.all([disabled, enabled]);
  assert.deepEqual(savedMode.calls.filter(call => call.url.endsWith('/user/mode')).map(call => call.body), [
    {name_code: 'alice', session_id: 'b', mode: 'search', sql_mode: 'toolkit', database_search: false},
    {name_code: 'alice', session_id: 'b', mode: 'search', sql_mode: 'toolkit', database_search: true},
  ]);
  assert.equal(savedMode.context.managerChat.mode, 'llm');
  assert.equal(savedMode.databaseSearch.checked, false);
  select('b');
  assert.equal(savedMode.databaseSearch.checked, true);

  let emptyHistory = true;
  const retryHistory = setup({respond: async call => {
    if (call.url.endsWith('/sessions/user/list')) return {sessions: [{session_id: 'saved-1', message_count: 1}]};
    if (call.url.endsWith('/sessions/get')) {
      if (emptyHistory) { emptyHistory = false; return {success: true, messages: [], message_count: 1}; }
      return {success: true, messages: [{role: 'user', content: 'recovered'}], message_count: 1};
    }
    return {success: true};
  }});
  await retryHistory.context.initManagerChat('alice');
  assert.equal(retryHistory.context.managerChat.sessions[0].messagesLoadError, true, 'an empty history response cannot be accepted when the session has messages');
  await retryHistory.context.initManagerChat('alice');
  assert.equal(retryHistory.calls.filter(call => call.url.endsWith('/sessions/get')).length, 2, 're-entering the chat retries an unsuccessful history load');
  assert.equal(retryHistory.context.managerChat.sessions[0].messagesLoaded, true);
  assert.equal(retryHistory.context.managerChat.sessions[0].messages[0].content, 'recovered');

  const noSessions = setup({respond: async call => call.url.endsWith('/sessions/user/list') ? {sessions: []} : {success: true}});
  await noSessions.context.initManagerChat('alice');
  assert.equal(noSessions.calls.filter(call => call.url.endsWith('/sessions/user/list')).length, 2, 'an empty initial list is confirmed with one retry');
  assert.equal(noSessions.context.managerChat.sessionsLoaded, true, 'a successful empty list completes session loading');
  assert.equal(noSessions.context.managerChat.sessionsLoadError, false);
  assert.equal(noSessions.context.managerChat.sessions[0].isDraft, true, 'an empty list starts a usable draft instead of staying in loading state');

  let emptySessionRead = true;
  const recoveredList = setup({respond: async call => {
    if (call.url.endsWith('/sessions/user/list')) {
      if (emptySessionRead) { emptySessionRead = false; return {sessions: []}; }
      return {sessions: [{session_id: 'saved-1', message_count: 1}]};
    }
    if (call.url.endsWith('/sessions/get')) return {success: true, messages: [{role: 'user', content: 'recovered'}], message_count: 1};
    return {success: true};
  }});
  await recoveredList.context.initManagerChat('alice');
  assert.equal(recoveredList.calls.filter(call => call.url.endsWith('/sessions/user/list')).length, 2, 'a first empty response triggers exactly one confirming request');
  assert.equal(recoveredList.context.managerChat.currentId, 'saved-1', 'the confirming response selects the existing conversation');
  assert.equal(recoveredList.context.managerChat.sessions[0].messages[0].content, 'recovered');

  const failedHistory = setup({respond: async call => {
    if (call.url.endsWith('/sessions/user/list')) return {sessions: [{session_id: 'saved-1', message_count: 1}]};
    if (call.url.endsWith('/sessions/get')) throw new Error('history unavailable');
    return {success: true};
  }});
  let finishHistoryAlert;
  let historyAlertShown = false;
  failedHistory.context.uiAlert = () => {
    historyAlertShown = true;
    return new Promise(resolve => { finishHistoryAlert = resolve; });
  };
  failedHistory.context.managerChat.userCode = 'alice';
  failedHistory.context.managerChat.sessions = [{session_id: 'saved-1', message_count: 1, messages: [], messagesLoaded: false}];
  failedHistory.context.managerChat.currentId = 'saved-1';
  const failedHistoryLoad = failedHistory.context.loadManagerChatMessages();
  await new Promise(resolve => setImmediate(resolve));
  const loadingWhileAlertOpen = failedHistory.context.managerChat.sessions[0].messagesLoading;
  assert.equal(historyAlertShown, true, 'a history failure displays its alert');
  finishHistoryAlert();
  await failedHistoryLoad;
  assert.equal(loadingWhileAlertOpen, false, 'a failed history request exits loading before waiting for the alert');
  assert.equal(failedHistory.context.managerChat.sessions[0].messagesLoadError, true);

  let listFailures = 2;
  const retryList = setup({respond: async call => {
    if (call.url.endsWith('/sessions/user/list')) {
      if (listFailures > 0) { listFailures--; throw new Error('temporary list failure'); }
      return {sessions: [{session_id: 'saved-1', message_count: 1}]};
    }
    if (call.url.endsWith('/sessions/get')) return {success: true, messages: [{role: 'user', content: 'loaded'}], message_count: 1};
    return {success: true};
  }});
  await retryList.context.initManagerChat('alice');
  assert.equal(retryList.calls.filter(call => call.url.endsWith('/sessions/user/list')).length, 2, 'an initial session-list failure retries once automatically');
  assert.equal(retryList.context.managerChat.sessionsLoadError, true, 'the retried list failure surfaces an explicit error state');
  await retryList.context.initManagerChat('alice');
  assert.equal(retryList.calls.filter(call => call.url.endsWith('/sessions/user/list')).length, 3, 're-entering the chat retries an unsuccessful session-list load');
  assert.equal(retryList.context.managerChat.sessionsLoadError, false);
  assert.ok(retryList.context.managerChat.sessions.some(item => item.session_id === 'saved-1'));
  assert.equal(retryList.context.managerChat.currentId, 'saved-1', 'a successful list retry selects the recovered saved session');
  assert.equal(retryList.context.managerChat.sessions.find(item => item.session_id === 'saved-1').messagesLoaded, true);

  const draft = setup();
  draft.context.managerChat.mode = 'llm';
  draft.context.managerChat.sqlMode = 'sql';
  draft.context.newManagerChat();
  assert.equal(draft.context.managerChat.sessions[0].isDraft, true);
  assert.equal(draft.context.managerChat.sessions[0].mode, 'llm');
  assert.equal(draft.context.managerChat.sessions[0].sql_mode, 'sql');
  assert.equal(draft.input.focusCount, 1);

  const pin = setup({respond: async call => ({success: true, is_pinned: call.body.is_pinned})});
  pin.context.managerChat.userCode = 'alice';
  pin.context.managerChat.sessions = [{session_id: 'saved', is_pinned: false}];
  await pin.context.setManagerChatPinned('saved', true);
  assert.equal(pin.calls[0].url, '/jxai/apijson/sessions/user/pin');
  assert.deepEqual(pin.calls[0].body, {session_id: 'saved', is_pinned: true});
  assert.equal(pin.context.managerChat.sessions[0].is_pinned, true);
  await pin.context.setManagerChatPinned('saved', false);
  assert.equal(pin.context.managerChat.sessions[0].is_pinned, false);
  pin.context.managerChat.sessions[0].isDraft = true;
  await pin.context.setManagerChatPinned('saved', true);
  assert.equal(pin.calls.length, 2, 'unsent drafts cannot persist pin state');

  const pinFailure = setup({respond: async () => ({success: false, error: '保存失败'})});
  pinFailure.context.managerChat.sessions = [{session_id: 'saved', is_pinned: false}];
  await pinFailure.context.setManagerChatPinned('saved', true);
  assert.equal(pinFailure.context.managerChat.sessions[0].is_pinned, false, 'failed pin requests do not change the displayed state');
  assert.deepEqual(pinFailure.alerts, ['保存失败']);

  const rename = setup({prompt: '   '});
  rename.context.managerChat.userCode = 'alice';
  rename.context.managerChat.sessions = [{session_id: 'saved-1', session_name: 'old name'}];
  await rename.context.renameManagerChat('saved-1');
  assert.equal(rename.context.managerChat.sessions[0].session_name, '未命名对话');
  assert.equal(rename.calls[0].url, '/jxai/apijson/sessions/user/rename');
  assert.deepEqual(rename.calls[0].body, {name_code: 'alice', session_id: 'saved-1', session_name: '未命名对话'});

  const cancelledRename = setup({prompt: false});
  cancelledRename.context.managerChat.sessions = [{session_id: 'saved-1', session_name: 'old name'}];
  await cancelledRename.context.renameManagerChat('saved-1');
  assert.equal(cancelledRename.calls.length, 0);
  assert.equal(cancelledRename.context.managerChat.sessions[0].session_name, 'old name');

  const remove = setup({respond: async call => call.url.endsWith('/sessions/user/delete')
    ? {success: true, attachment_delete_failures: 2}
    : {messages: [{role: 'user', content: 'next'}], message_count: 1}});
  remove.context.managerChat.userCode = 'alice';
  remove.context.managerChat.sessions = [
    {session_id: 'saved-1', session_name: 'first'},
    {session_id: 'saved-2', session_name: 'second'},
  ];
  remove.context.managerChat.currentId = 'saved-1';
  await remove.context.deleteManagerChat('saved-1');
  assert.equal(remove.calls[0].url, '/jxai/apijson/sessions/user/delete');
  assert.deepEqual(remove.calls[0].body, {name_code: 'alice', session_id: 'saved-1'});
  assert.equal(remove.context.managerChat.currentId, 'saved-2');
  assert.deepEqual(remove.alerts, ['对话已删除，但2个附件未能永久删除，请在文件管理中检查。']);

  const animated = setup();
  animated.context.managerChat.userCode = 'alice';
  animated.context.managerChat.sessions = [{session_id: 'remove'}, {session_id: 'keep'}];
  animated.context.managerChat.currentId = 'keep';
  let finishEffect;
  animated.context.animateManagerChatDelete = id => {
    assert.equal(id, 'remove');
    assert.equal(animated.calls[0].url, '/jxai/apijson/sessions/user/delete', 'particles start after the delete API succeeds');
    return new Promise(resolve => { finishEffect = resolve; });
  };
  const deleting = animated.context.deleteManagerChat('remove');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(animated.context.managerChat.sessions.length, 2, 'the row remains available while particles animate');
  finishEffect();
  await deleting;
  assert.deepEqual(Array.from(animated.context.managerChat.sessions, item => item.session_id), ['keep']);

  const failedDelete = setup({respond: async () => ({success: false, error: '拒绝删除'})});
  failedDelete.context.managerChat.sessions = [{session_id: 'keep'}];
  failedDelete.context.animateManagerChatDelete = () => { throw new Error('failed deletion must not animate'); };
  await failedDelete.context.deleteManagerChat('keep');
  assert.equal(failedDelete.context.managerChat.sessions.length, 1, 'failed deletion preserves the session');
  assert.deepEqual(failedDelete.alerts, ['删除对话失败：拒绝删除']);

  const bulk = setup({respond: async () => ({success: true, attachment_delete_failures: 1})});
  bulk.context.managerChat.userCode = 'alice';
  bulk.context.managerChat.sessions = [
    {session_id: 'draft-1', isDraft: true},
    {session_id: 'saved-1', isDraft: false},
    {session_id: 'saved-2', isDraft: false},
  ];
  bulk.context.managerChat.currentId = 'draft-1';
  bulk.context.managerChat.selectedIds = ['draft-1', 'saved-1', 'saved-2'];
  bulk.context.managerChat.batchMode = true;
  const bulkRows = ['draft-1', 'saved-1', 'saved-2'].map(id => ({dataset: {session: id}, style: {}}));
  const bulkAnimated = [];
  bulk.context.$ = id => id === 'managerChatSessions'
    ? {querySelectorAll: () => bulkRows}
    : (id === 'managerChatInput' ? bulk.input : null);
  bulk.context.animateManagerCardDelete = (row, options) => {
    assert.equal(options.collapse, false, 'bulk deletions leave the remaining cards in place while particles fly');
    bulkAnimated.push(row.dataset.session);
    return Promise.resolve();
  };
  await bulk.context.deleteSelectedManagerChats();
  assert.deepEqual(bulkAnimated, ['draft-1', 'saved-1', 'saved-2'], 'each selected card runs its own particle animation');
  assert.ok(bulkRows.every(row => row.style.display === ''), 'bulk animation cleanup leaves no hidden rows behind');
  assert.deepEqual(bulk.calls.map(call => call.body.session_id), ['saved-1', 'saved-2']);
  assert.equal(bulk.context.managerChat.sessions.length, 1);
  assert.equal(bulk.context.managerChat.sessions[0].isDraft, true);
  assert.deepEqual(Array.from(bulk.context.managerChat.selectedIds), []);
  assert.equal(bulk.context.managerChat.batchMode, false);
  assert.deepEqual(bulk.alerts, ['对话已删除，但2个附件未能永久删除，请在文件管理中检查。']);

  const bulkFailure = setup({respond: async () => { throw new Error('拒绝删除'); }});
  bulkFailure.context.managerChat.sessions = [{session_id: 'saved-1'}, {session_id: 'saved-2'}];
  bulkFailure.context.managerChat.selectedIds = ['saved-1', 'saved-2'];
  bulkFailure.context.managerChat.batchMode = true;
  const failedRows = ['saved-1', 'saved-2'].map(id => ({dataset: {session: id}, style: {}}));
  bulkFailure.context.$ = id => id === 'managerChatSessions' ? {querySelectorAll: () => failedRows} : null;
  bulkFailure.context.animateManagerCardDelete = () => Promise.resolve();
  await bulkFailure.context.deleteSelectedManagerChats();
  assert.equal(bulkFailure.context.managerChat.sessions.length, 2, 'a failed bulk delete keeps every session');
  assert.ok(failedRows.every(row => row.style.display === ''), 'a failed bulk delete restores every card');
  assert.match(bulkFailure.alerts[0], /^批量删除失败：/);
  console.log('PASS manager chat session loading, draft, rename, single delete, bulk delete and attachment cleanup feedback');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
