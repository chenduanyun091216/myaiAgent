const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const core = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const source = fs.readFileSync('static/manager/chat/presentation.js', 'utf8');
const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');
const chatTemplate = fs.readFileSync('templates/manager/chat.html', 'utf8');
const chatStyles = fs.readFileSync('static/manager/chat/chat-files.css', 'utf8');
const modeHints = chatTemplate.match(/<div class="chat-mode-hint">([\s\S]*?)<\/div>/)?.[1];
assert.ok(modeHints, 'all mode hints share one position in the toolbar');
assert.deepEqual([...modeHints.matchAll(/<span data-hint="([^"]+)">([^<]+)<\/span>/g)].map(match => match.slice(1)), [
  ['direct', '查询检索使用知识库和数据库数据！'],
  ['knowledge', '当前默认检索知识库，可以打开数据库检索从数据库获取数据！'],
  ['database', '查询数据范围在系统配置-表策略中配置！'],
]);
assert.match(chatStyles, /#managerChatMode:has\(#managerChatDatabaseSearchLabel\[hidden\]\) \+ \.chat-mode-hint \[data-hint="direct"\]/);
assert.match(chatStyles, /#managerChatMode:has\(#managerChatDatabaseSearchLabel:not\(\[hidden\]\) #managerChatDatabaseSearch:not\(:checked\)\) \+ \.chat-mode-hint \[data-hint="knowledge"\]/);
assert.match(chatStyles, /#managerChatMode:has\(#managerChatDatabaseSearchLabel:not\(\[hidden\]\) #managerChatDatabaseSearch:checked\) \+ \.chat-mode-hint \[data-hint="database"\]/);
assert.match(chatStyles, /#managerChatDatabaseSearchLabel\[hidden\]\s*\{[^}]*max-width:\s*0;[^}]*padding-inline:\s*0;[^}]*border-inline-width:\s*0;/, 'the hidden database switch collapses without a display:none jump');
assert.match(chatStyles, /#managerChatMode > button\[data-mode\]\s*\{[^}]*display:\s*inline-grid;[^}]*place-items:\s*center;[^}]*padding-block:\s*0 !important;/, 'both mode buttons share centered text and zero vertical padding');
assert.doesNotMatch(chatStyles, /#managerChatMode > button\[data-mode\] > span\s*\{[^}]*\btop:/, 'mode labels stay centered within their buttons');
assert.match(chatStyles, /\.chat-mode-hint > span\s*\{[^}]*align-items:\s*center;[^}]*opacity:\s*0;[^}]*transition:\s*opacity/, 'hint changes crossfade while retaining vertical centering');
assert.match(chatStyles, /#managerChatDatabaseSearchLabel\s*\{[^}]*transition:\s*max-width/, 'database controls expand and collapse continuously');
assert.match(chatStyles, /@media \(prefers-reduced-motion: reduce\)\s*\{[^@]*#managerChatDatabaseSearchLabel[^@]*transition:\s*none;/, 'reduced motion keeps immediate mode switching');

assert.doesNotMatch(core, /function (?:renderManagerChatWithoutAutoFollow|scrollManagerChatToMessage|syncManagerChatMetrics)\(/);
assert.match(enterpriseCss, /--manager-subtle-outline: color-mix\(in srgb, var\(--manager-dropdown-accent, #0b7273\) 6%, transparent\);/);
assert.match(enterpriseCss, /#shell\[data-theme\] #view-chat \.chat-workspace \{\s*border-color: var\(--manager-subtle-outline\) !important;/);
assert.match(enterpriseCss, /#shell\[data-theme\] #view-chat \.chat-sidebar \{\s*border-right-color: var\(--manager-subtle-outline\) !important;/);
assert.match(enterpriseCss, /#shell\[data-theme\] #view-chat :is\(\.chat-main-head, \.chat-composer:not\(:focus-within\)\) \{\s*border-color: var\(--manager-subtle-outline\) !important;/);
assert.match(index, /manager-enterprise\.css\?v=[\w-]*chat-frame-theme-outline-01/);
assert.match(index, /manager-enterprise\.css\?v=[\w-]*midnight-composer-01/);
assert.ok(enterpriseCss.lastIndexOf('#shell[data-theme] #view-chat .chat-workspace') > enterpriseCss.indexOf('#shell[data-theme="white"] .chat-workspace'), 'theme-colored chat borders override the fixed white-theme gray border');
assert.ok(enterpriseCss.lastIndexOf('#shell[data-theme="midnight"] .chat-workspace .chat-composer') > enterpriseCss.lastIndexOf('#shell .chat-workspace .chat-composer'), 'midnight composer overrides the light single-surface composer');
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] #view-chat \.chat-workspace \{\s*background: #172237;/);
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] #view-chat \.chat-messages \{\s*background: transparent;/);
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] \.chat-workspace \.chat-composer \{\s*background: transparent !important;\s*box-shadow: none !important;/);
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] #view-chat \.chat-workspace \.chat-composer:not\(:focus-within\) \{[\s\S]*?border-color: #405579 !important;/);
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] \.chat-workspace \.chat-composer #managerChatInput \{[\s\S]*?color: #e8eef9 !important;/);
assert.match(enterpriseCss, /#shell\[data-theme="midnight"\] \.chat-workspace \.chat-composer \.chat-mode button\.active \{[\s\S]*?background: #263754 !important;/);
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
if (fs.existsSync('static/manager/chat/presentation.js')) {
  assert.ok(scripts.indexOf('manager-core.js') < scripts.indexOf('chat/presentation.js'), 'chat presentation wraps the initialized chat renderer');
  assert.ok(scripts.indexOf('chat/presentation.js') < scripts.indexOf('chat/references.js'), 'RAG references remain the outer render enhancement');
}

async function main() {
  const events = [];
  const message = { thinking: true, content: '', progressStartedAt: 10000 };
  class Element {
    constructor(tagName) { this.tagName = tagName; this.className = ''; this.textContent = ''; this.children = []; this.parentNode = null; this.dataset = {}; }
    appendChild(child) { this.children.push(child); child.parentNode = this; return child; }
    setAttribute(name, value) { this[name] = value; }
    querySelector(selector) {
      const className = selector.slice(1);
      const find = node => {
        for (const child of node.children) {
          if (child.className.split(/\s+/).includes(className)) return child;
          const nested = find(child); if (nested) return nested;
        }
        return null;
      };
      return find(this);
    }
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this); }
    get childElementCount() { return this.children.length; }
  }
  const session = { session_id: 'session-1', messages: [message] };
  const run = { mode: 'search', message, session };
  const managerChat = {
    currentId: 'session-1',
    activeRuns: new Map([['session-1', run]]),
  };
  const bubble = new Element('div');
  bubble.className = 'chat-bubble';
  const content = new Element('div');
  content.className = 'chat-message-content';
  content.appendChild(bubble);
  const node = {
    querySelector: selector => selector === '.chat-bubble' ? bubble
      : selector === '.chat-message-content' ? content
        : content.querySelector(selector),
  };
  const batchButton = { textContent: '批量选择', innerHTML: '' };
  let clock = 10000;
  let interval;
  let cleared = 0;
  const context = {
    managerChat,
    managerChatCurrent: () => session,
    renderManagerChat: () => events.push('renderer'),
    performance: { now: () => clock },
    setInterval: callback => { interval = callback; return 7; },
    clearInterval: id => { assert.equal(id, 7); cleared += 1; },
    document: {
      querySelectorAll: selector => selector === '#managerChatMessages .chat-message' ? [node] : [],
      createElement: tag => new Element(tag),
    },
    $: id => id === 'managerChatBatchToggle' ? batchButton : null,
  };
  vm.runInNewContext(source, context);

  assert.match(batchButton.innerHTML, /chat-batch-icon/);
  context.renderManagerChat();
  assert.equal(events.filter(event => event === 'renderer').length, 1);
  assert.equal(message.liveElapsed, '0.0');
  clock = 12500;
  assert.equal(interval, undefined, 'search progress waits for real events instead of running a timer');
  context.appendManagerChatProgress(run, {text: '正在查询业务数据库', status: 'running'});
  assert.equal(bubble.textContent, '正在查询业务数据库');
  context.appendManagerChatProgress(run, {text: '数据库查询完成', status: 'completed'});
  assert.equal(bubble.textContent, '数据库查询完成', 'new progress replaces the previous text in the same bubble');
  assert.equal(node.querySelector('.chat-progress'), null, 'progress is rendered inside the answer bubble');
  context.renderManagerChat();
  assert.equal(bubble.textContent, '数据库查询完成', 're-rendering preserves the latest real process text');
  context.clearManagerChatProgress(run);
  assert.equal(bubble.textContent, '', 'the process text clears when answer output starts');
  assert.equal(run.answerStarted, true);

  run.mode = 'llm';
  run.answerStarted = false;
  run.progressStarted = false;
  message.thinking = true;
  managerChat.activeRuns.set('session-1', run);
  context.renderManagerChat();
  assert.equal(typeof interval, 'function', 'direct mode keeps its existing time phase');
  managerChat.activeRuns.clear();
  context.renderManagerChat();
  assert.equal(cleared, 1, 'the direct mode timer is released after the active run ends');
  assert.equal(events.filter(event => event === 'renderer').length, 4);
  console.log('PASS chat progress timing, status transitions, batch icon, and timer cleanup');

  const helperSource = source.split('\n').filter(line => line.startsWith('function renderManagerChatWithoutAutoFollow()')
    || line.startsWith('function scrollManagerChatToMessage(')
    || line.startsWith('function syncManagerChatMetrics(')).join('\n');
  const helperCalls = [];
  let scheduledFrame;
  const messageNode = {
    getBoundingClientRect: () => ({top: 140}),
    querySelector: selector => selector === '.chat-message-metrics' ? metrics : {appendChild: value => helperCalls.push(['append', value])},
  };
  const metrics = {remove: () => helperCalls.push(['remove']), outerHTML: ''};
  const messageNodes = [messageNode, messageNode, messageNode];
  const messagesBox = {
    scrollTop: 20,
    getBoundingClientRect: () => ({top: 100}),
    querySelectorAll: selector => selector === '.chat-message' ? messageNodes : [],
  };
  const helperSession = {session_id: 'session-1', messages: [message]};
  const helperContext = {
    managerChat: {currentId: 'session-1', suppressAutoFollowOnce: false},
    managerChatCurrent: () => helperSession,
    managerChatMetricMarkup: value => value.token_usage ? '<div class="chat-message-metrics">4</div>' : '',
    renderManagerChat: () => helperCalls.push(['render', helperContext.managerChat.suppressAutoFollowOnce]),
    requestAnimationFrame: callback => { scheduledFrame = callback; },
    document: {createElement: tag => ({tagName: tag, outerHTML: '', className: ''})},
    $: id => id === 'managerChatMessages' ? messagesBox : null,
  };
  vm.runInNewContext(helperSource, helperContext);
  helperContext.renderManagerChatWithoutAutoFollow();
  assert.deepEqual(helperCalls.shift(), ['render', true]);
  assert.equal(helperContext.managerChat.suppressAutoFollowOnce, false);
  helperContext.scrollManagerChatToMessage(helperSession, 0);
  scheduledFrame();
  assert.equal(messagesBox.scrollTop, 60);
  const metricMessage = {token_usage: {total_tokens: 4}};
  helperSession.messages.push(metricMessage);
  helperContext.syncManagerChatMetrics(metricMessage);
  assert.equal(metrics.outerHTML, '<div class="chat-message-metrics">4</div>');
  const emptyMetricMessage = {};
  helperSession.messages.push(emptyMetricMessage);
  helperContext.syncManagerChatMetrics(emptyMetricMessage);
  assert.deepEqual(helperCalls.at(-1), ['remove']);
  helperContext.managerChat.currentId = 'other-session';
  messagesBox.scrollTop = 60;
  helperContext.scrollManagerChatToMessage(helperSession, 0);
  scheduledFrame();
  assert.equal(messagesBox.scrollTop, 60, 'stale session scroll requests are ignored');
  console.log('PASS chat render suppression, message scroll and metric synchronization');

  // Use fresh nodes for every Markdown parse, as the browser does.
  function element(name, ...children) {
    const value = {nodeType: 1, nodeName: name, childNodes: children, classList: {add() {}}};
    Object.defineProperty(value, 'firstChild', {get: () => children[0]});
    value.cloneNode = () => element(name);
    value.isEqualNode = other => name === other?.nodeName && children.length === other.childNodes.length
      && children.every((child, i) => child.isEqualNode(other.childNodes[i]));
    value.appendChild = child => children.push(child);
    value.replaceChild = (next, current) => { children[children.indexOf(current)] = next; };
    value.removeChild = child => children.splice(children.indexOf(child), 1);
    Object.defineProperty(value, 'lastChild', {get: () => children.at(-1)});
    return value;
  }
  const text = data => ({nodeType: 3, nodeName: '#text', data, appendData(value) { this.data += value; }, isEqualNode(other) {
    return other?.nodeType === 3 && this.data === other.data;
  }});
  const heading = element('H2', text('已生成的标题'));
  const firstItem = element('LI', text('完成项'));
  const tailText = text('正在生成');
  const list = element('UL', firstItem, element('LI', tailText));
  const streamBubble = element('DIV', heading, list);
  const streamMessage = {content: 'continued'};
  const streamSession = {session_id: 'stream', messages: [streamMessage]};
  const streamRun = {session: streamSession, message: streamMessage, freezeScroll: true};
  let queuedRender;
  const streamNode = {isConnected: true, classList: {remove() {}},
    querySelector: selector => selector === '.chat-bubble' ? streamBubble : null};
  const streamBox = {querySelectorAll: () => [streamNode]};
  const streamTemplate = {set innerHTML(content) {
    this.content = content === 'continued'
      ? element('#fragment', element('H2', text('已生成的标题')),
        element('UL', element('LI', text('完成项')), element('LI', text('正在生成更多'))))
      : element('#fragment', element('P', text('替换答复')));
  }};
  Object.defineProperty(streamBubble, 'innerHTML', {set(content) {
    streamTemplate.innerHTML = content;
    this.childNodes.splice(0, this.childNodes.length, ...streamTemplate.content.childNodes);
  }});
  const streamContext = {
    managerChat: {currentId: 'stream'},
    managerChatCurrent: () => streamSession,
    managerChatMetricMarkup: () => '',
    renderManagerChat() {},
    renderManagerMarkdown: content => content,
    document: {createElement: () => streamTemplate},
    $: id => id === 'managerChatMessages' ? streamBox : null,
    setTimeout(callback) { queuedRender = callback; return 1; },
  };
  vm.runInNewContext(source, streamContext);
  streamContext.scheduleManagerChatStreamRender(streamRun);
  queuedRender();
  assert.ok(streamBubble.childNodes[0] === heading, 'streaming keeps the rendered heading node');
  assert.ok(streamBubble.childNodes[1] === list && list.childNodes[0] === firstItem, 'streaming keeps stable list nodes');
  assert.equal(tailText.data, '正在生成更多', 'streaming updates the growing text in place');
  streamMessage.content = 'replacement';
  streamContext.scheduleManagerChatStreamRender(streamRun);
  queuedRender();
  assert.deepEqual(streamBubble.childNodes.map(node => node.nodeName), ['P'], 'a replacement removes obsolete blocks');
  console.log('PASS streaming Markdown preserves displayed nodes and applies answer replacements');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
