const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');
const start = source.indexOf('  function renderMessages(messages');
const end = source.indexOf('  function updateSelectionTools()', start);
assert.ok(start >= 0 && end > start, 'message rendering is isolated');

let scrollMarkup = '';
const messageBox = {
  scrollHeight: 500,
  clientHeight: 200,
  _scrollTop: 0,
  innerHTML: '',
  querySelectorAll: () => [],
  querySelector: () => null,
  get scrollTop() { return this._scrollTop; },
  set scrollTop(value) {
    this._scrollTop = value;
    if (value === this.scrollHeight) scrollMarkup = this.innerHTML;
  },
};
const context = {
  state: {messages: [], contacts: [], sendingMessageId: null, hasOlder: false, loadingOlder: false, selected: new Set(), selectionMode: false},
  WiChatSync: {order: messages => messages},
  $: id => id === 'wichat-messages' ? messageBox : null,
  messageDeleteAnimating: false,
  pendingMessageReflowTops: null,
  isAbaoConversation: () => true,
  releaseInlineAttachmentUrls() {},
  updateSelectionTools() {},
  hydrateWichatLinks() {},
  hydrateMessageAttachments() {},
  attachmentMarkup: () => '',
  avatarMarkup: () => '<span class="wichat-avatar"><img alt="A宝"></span>',
  renderBodyHtml: body => body,
  renderAbaoBodyHtml: body => body,
  renderLlmAnswer: () => '',
  llmMetricsMarkup: () => '',
  managerUserDisplayName: () => 'A宝',
  esc: value => String(value ?? ''),
};
vm.createContext(context);
const divider = source.slice(source.indexOf('  function abaoContextDividerIndex('), source.indexOf('  function abaoAnswerPayload('));
vm.runInContext(`${divider}\n${source.slice(start, end)}\nglobalThis.renderMessages=renderMessages;`, context);

context.renderMessages([{id: 'pending-ai', sender: 'abao', full_name: 'A宝', mode: 'abao', loading: true, mine: false, body: ''}], true);
assert.match(messageBox.innerHTML, /class="wichat-bubble chat-markdown wichat-ai-loading"[^>]*><span class="wichat-ai-loading-label">A宝思考中<\/span><span class="wichat-typing-dots"><\/span>/);
assert.match(scrollMarkup, /A宝思考中/, 'the thinking bubble is present before bottom positioning is measured');
assert.match(indexHtml, /wichat\/wichat\.js\?v=[^"]+/, 'the WiChat renderer uses a versioned asset');
console.log('PASS A宝 thinking bubble is included before send scroll positioning');
