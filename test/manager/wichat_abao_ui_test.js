const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const memory = fs.readFileSync('static/manager/wichat/abao-memory.js', 'utf8');
const memoryCss = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');
const themedSelect = fs.readFileSync('static/manager/shared/themed-select.js', 'utf8');
const editor = fs.readFileSync('static/manager/users/actions.js', 'utf8');
const template = fs.readFileSync('templates/manager/wichat.html', 'utf8');

const heading = {'wichat-conversation-title': {}, 'wichat-conversation-abao': {}, 'wichat-group-manage': {}};
const headerSource = source.slice(source.indexOf('  function syncConversationHeader()'), source.indexOf('  function syncActiveConversationItem()'));
const headerState = {current: 'abao', conversations: [{id: 'abao', title: 'A宝', is_abao: true}, {id: 'peer', title: 'A宝'}]};
const headerContext = vm.createContext({$: id => heading[id], state: headerState, transfers: undefined, syncConversationWritable() {}});
vm.runInContext(headerSource, headerContext);
for (const [id, hidden] of [['abao', false], ['peer', true], ['', true]]) {
  headerState.current = id;
  headerContext.syncConversationHeader();
  assert.equal(heading['wichat-conversation-abao'].hidden, hidden, 'only the real A宝 conversation displays the header badge');
}
assert.match(template, /id="wichat-conversation-abao" class="wichat-item-badge" hidden>AI个人助手<\/span>/);

assert.match(source, /function isAbaoConversation\(id=state\.current\)/);
assert.match(source, /if\(abao&&pending\)return notify\('A宝目前暂不支持附件提问'\)/);
assert.match(source, /\/jxai\/apijson\/manager\/wichat\/\$\{encodeURIComponent\(conversationId\)\}\/abao/);
assert.match(source, /abao\?abaoAnswerPayload\(conversationId,userSaved\.message_id\)/);
assert.match(source, /answerMessageId=data\.answer_message_id/);
assert.match(source, /input\.placeholder=abao\?'向A宝提问，或说“帮我记住……”保存记忆':composeHint/);
assert.match(template, /class="wichat-compose-badges">[\s\S]*?id="wichat-model-chip"[\s\S]*?id="abao-memory-open"[\s\S]*?hidden>A宝记忆<\/button>/);
assert.doesNotMatch(template, /<button id="abao-memory-open"[^>]*>A宝记忆<\/button>\s*<section id="abao-memory-panel"/);
assert.match(source, /if\(memoryOpen\)memoryOpen\.hidden=!abao/);
assert.match(memoryCss, /\.abao-memory-open\[hidden\]\s*\{\s*display:\s*none;\s*\}/);
assert.match(template, /id="abao-memory-panel"[^>]*popover="manual"/);
assert.match(template, /id="abao-memory-panel"[^>]*data-manager-select-root/);
assert.match(template, /class="abao-memory-tabs"[\s\S]*data-memory-tab="followups"[\s\S]*data-memory-tab="notifications"[\s\S]*data-memory-tab="settings"/);
assert.match(memory, /panel\.showPopover\(\)/);
assert.match(memory, /panel\.hidePopover\(\)/);
assert.match(memory, /function setTab\(name\)/);
assert.doesNotMatch(memory, /<h3>主动跟进|<h3>失败通知/);
assert.doesNotMatch(template, /来源与提醒设置/);
assert.match(themedSelect, /#abao-memory-panel select/);
assert.match(memory, /if\(memoryTab\)\{setTab\(memoryTab\.dataset\.memoryTab\);return;\}/);
assert.match(memory, /<span>\$\{esc\(label\)\}<\/span>/);
assert.match(memoryCss, /\.abao-memory-switches label,\s*\.abao-memory-reminders\s*\{[^}]*grid-template-columns:\s*32px minmax\(0, 1fr\)/);
assert.equal((template.match(/id="abao-memory-search"/g) || []).length, 1);
assert.match(template, /data-memory-pane="memory"[^>]*>[\s\S]*?class="abao-memory-toolbar"/);
assert.doesNotMatch(template, /abao-memory-candidates|abao-memory-backfill-preview|data-backfill-preview/);
assert.match(template, /手动添加记忆[\s\S]*?保存记忆/);
assert.match(memoryCss, /justify-content:\s*flex-end/);
assert.match(memoryCss, /width:\s*min\(465px, 96vw\)/);
assert.match(memoryCss, /\.abao-memory-panel:not\(\[hidden\]\) \.abao-memory-card \{ animation: abao-memory-drawer-in 600ms cubic-bezier\(\.16, 1, \.3, 1\) both; \}/, 'A宝 memory opens with a slower, softer drawer slide');
assert.match(memoryCss, /\.abao-memory-panel\.is-closing \.abao-memory-card \{ animation: abao-memory-drawer-out 520ms cubic-bezier\(\.4, 0, \.2, 1\) both; pointer-events: none; \}/, 'A宝 memory closes with a slower drawer slide');
assert.match(memoryCss, /\.abao-memory-panel:not\(\[hidden\]\) \{ animation: abao-memory-shade-in 520ms ease both; \}/, 'the shade follows the slower drawer');
assert.match(memoryCss, /\.abao-memory-panel\.is-closing \{ animation: abao-memory-shade-out 440ms ease both; \}/, 'the shade fades out with the drawer');
assert.match(memory, /setTimeout\(finishClose, 620\)/, 'the close fallback waits past the longer drawer animation');
assert.match(memoryCss, /grid-template-rows:\s*auto auto minmax\(0, 1fr\)/);
assert.match(memoryCss, /\.abao-memory-tabs\s*\{[^}]*grid-template-columns:\s*repeat\(5,\s*minmax\(0, 1fr\)\)/);
assert.match(template, /data-memory-tab="knowledge"/);
assert.match(memory, /data-follow-time[\s\S]*type="datetime-local"/);
assert.match(source, /data\.knowledge_lookup_failed\)aiMsg\.kind='abao_rag_err'/);
assert.doesNotMatch(template + memory, /data-tab-count/);
assert.match(memoryCss, /\.abao-memory-tabs\s*\{[^}]*width:\s*fit-content[^}]*padding:\s*4px/);
for (const tab of ['memory', 'followups', 'notifications', 'settings']) {
  assert.match(template, new RegExp(`data-memory-tab="${tab}"[^>]*>\\s*<svg[^>]*aria-hidden="true"[^>]*><use href="#abao-icon-${tab}"`));
}
assert.match(memory, /timePicker\('abaoQuietStart'/);
assert.match(memory, /class="data-time-option/);
assert.match(source, /#abao-memory-panel,#modal/);
assert.match(memory, /post\('add'/);
assert.doesNotMatch(memory, /待确认内容|candidate\/accept|data-backfill-import/);
assert.match(memory, /aria-selected/);
assert.match(editor, /data-field="abao_profile" maxlength="1000"/);
assert.match(editor, /data-field="abao_style" maxlength="1000"/);
assert.match(editor, /abao_profile:form\.querySelector\('\[data-field="abao_profile"\]'\)\.value/);

console.log('PASS A宝 private chat request, server-saved reply, attachment boundary and administrator profile controls');

{
  const vm = require('node:vm');
  const start = source.indexOf('  function abaoContextKey(');
  const end = source.indexOf('  async function sendMessage(', start);
  const storage = new Map();
  const state = {user: {username: 'alice'}, current: 'abao-chat', messages: [{id: 9, body: '旧聊天'}]};
  const {clearAbaoContext, abaoAnswerPayload, abaoContextDividerIndex} = vm.runInNewContext(
    source.slice(start, end) + '\n({clearAbaoContext, abaoAnswerPayload, abaoContextDividerIndex})',
    {state, isAbaoConversation: () => true, notify() {}, renderMessages() {},
      localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)}},
  );
  clearAbaoContext();
  assert.deepEqual(state.messages, [{id: 9, body: '旧聊天'}]);
  assert.equal(abaoContextDividerIndex(state.messages), 1);
  assert.equal(abaoContextDividerIndex([{id: 9}, {id: 'local-u-1'}]), 1);
  assert.equal(abaoAnswerPayload('abao-chat', 10).context_start_message_id, 10);
  assert.equal(abaoAnswerPayload('abao-chat', 15).context_start_message_id, 10);
  assert.equal(abaoContextDividerIndex([{id: 9}, {id: 10}, {id: 15}]), 1);
  assert.equal(abaoContextDividerIndex([{id: 11}, {id: 15}]), 0);
  state.user.username = 'bob';
  assert.equal(abaoAnswerPayload('abao-chat', 20).context_start_message_id, undefined);
}

async function testKnowledgeUploadReportsServerCollection() {
  const vm = require('node:vm');
  const start = source.indexOf('  async function uploadAbaoKnowledge(');
  const end = source.indexOf('  function onComposeInput(', start);
  const messages = [];
  const button = {disabled: false};
  const upload = vm.runInNewContext(source.slice(start, end) + '\nuploadAbaoKnowledge', {
    $: () => button,
    isAbaoConversation: () => true,
    FormData,
    Event,
    document: {dispatchEvent() {}},
    notify: message => messages.push(message),
    setTimeout: callback => callback(),
    body: value => ({method: 'POST', body: JSON.stringify(value)}),
    api: async (path, options) => {
      if (path.endsWith('/upload')) {
        assert.equal(options.body.has('collection_name'), false);
        return {task_id: 'task-1', file: {collection_name: 'abao_bdaadm'}};
      }
      assert.equal(JSON.parse(options.body).task_id, 'task-1');
      return {status: 'completed', collection_name: 'abao_bdaadm'};
    },
  });
  await upload({currentTarget: {files: ['test document']}});
  assert.deepEqual(messages, ['知识消化中 · abao_bdaadm', '知识消化完成，已存入 abao_bdaadm']);
  assert.equal(button.disabled, false);
  assert.equal(button.textContent, '投喂知识');
}

testKnowledgeUploadReportsServerCollection().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
