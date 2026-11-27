const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const sharedSource = fs.readFileSync('static/manager/manager-core-base.js', 'utf8');
const helpSource = fs.readFileSync('static/manager/help/documents.js', 'utf8');
const presentationSource = fs.readFileSync('static/manager/chat/presentation.js', 'utf8');
const generationSource = fs.readFileSync('static/manager/chat/generation.js', 'utf8');
const streamRenderHelper = presentationSource.slice(
  presentationSource.indexOf('function renderManagerChatStreamAnswer('),
  presentationSource.indexOf('function renderManagerChatWithoutAutoFollow('),
);
const streamInteractionHelpers = presentationSource.match(/let managerChatStreamInteractionRun=[\s\S]*?document\.addEventListener\?\.\('pointercancel',[^\n]+/)?.[0];
const helper = sharedSource.match(/function extractManagerCodeText\(codeNode\)\{[^\n]+\}/)?.[0];
const copyHelper = sharedSource.match(/async function copyManagerText\(text\)\{[^\n]+\}/)?.[0];
assert.ok(streamRenderHelper, 'stream render helper should be present');
assert.ok(streamInteractionHelpers, 'stream interaction lock should be present');
assert.ok(helper, 'manager code copy helper should be present');
assert.ok(copyHelper, 'shared clipboard helper should be present');
assert.doesNotMatch(source, /function extractManagerCodeText\(/, 'shared code extraction should live outside the main controller');
assert.doesNotMatch(source, /function copyManagerText\(/, 'shared clipboard handling should live outside the main controller');
assert.match(helpSource, /\$\('readmeDoc'\)\?\.addEventListener\('click',async event=>\{const copyButton=event\.target\.closest\('\.chat-code-copy'\)/, 'help manual code blocks should handle copy clicks');
assert.match(helpSource, /readmeDoc[\s\S]{0,350}copyManagerText\(code\)/, 'help manual code copy should use the shared clipboard helper');
const extractManagerCodeText = vm.runInNewContext(`(${helper})`);

function verifyStreamMarkdownRenderingIsThrottled() {
  const message = { role: 'assistant', content: 'first' };
  const session = { session_id: 'session-a', messages: [{ role: 'user' }, message] };
  const bubble = { innerHTML: '', classList: { add() {} } };
  const node = { classList: { remove() {} }, querySelector: selector => selector === '.chat-bubble' ? bubble : null };
  const messagesBox = {
    scrollHeight: 100,
    scrollTop: 0,
    clientHeight: 100,
    querySelectorAll: selector => selector === '.chat-message' ? [{}, node] : [],
  };
  const timers = [];
  const renders = [];
  const context = {
    managerChat: { currentId: session.session_id },
    $: id => id === 'managerChatMessages' ? messagesBox : null,
    renderManagerChatStreamBubble: (target, content) => { renders.push(content); target.innerHTML = `<p>${content}</p>`; },
    syncManagerChatMetrics() {},
    setTimeout: (callback, delay) => { timers.push({ callback, delay }); return timers.length; },
  };
  vm.runInNewContext(`${streamRenderHelper};globalThis.schedule=scheduleManagerChatStreamRender;`, context);
  const run = { session, message, renderTimer: 0 };
  context.schedule(run);
  message.content += ' second';
  context.schedule(run);
  assert.equal(timers.length, 1, 'multiple deltas should coalesce into one throttled update');
  assert.equal(timers[0].delay, 50, 'streaming markdown should follow the 50ms UI throttle');
  timers.shift().callback();
  assert.deepEqual(renders, ['first second'], 'the renderer should receive the latest accumulated markdown');
  assert.equal(bubble.innerHTML, '<p>first second</p>', 'the live bubble should display rendered markdown');
  message.content = 'x'.repeat(8000);
  context.schedule(run);
  assert.equal(timers[0].delay, 100, 'long answers should reduce full Markdown re-parses to ten per second');
  timers.shift().callback();
  assert.equal(renders.at(-1), message.content, 'the long-answer renderer should still receive the complete latest text');
}

function verifyStreamMarkdownRenderingPausesDuringInteraction(control) {
  const message = { role: 'assistant', content: 'table' };
  const session = { session_id: 'session-b', messages: [message] };
  const bubble = { innerHTML: '', classList: { add() {} } };
  const node = { classList: { remove() {} }, querySelector: selector => selector === '.chat-bubble' ? bubble : null };
  const target = { closest: selector => selector.split(', ').includes(control) ? target : null };
  const messagesBox = {
    scrollHeight: 100, scrollTop: 0, clientHeight: 100,
    contains: value => value === target,
    querySelectorAll: selector => selector === '.chat-message' ? [node] : [],
  };
  const timers = [];
  const renders = [];
  const run = { session, message, renderTimer: 0 };
  const context = {
    managerChat: { currentId: session.session_id, activeRuns: new Map([[session.session_id, run]]) },
    $: id => id === 'managerChatMessages' ? messagesBox : null,
    renderManagerChatStreamBubble: (_target, content) => { renders.push(content); },
    syncManagerChatMetrics() {},
    setTimeout: callback => { timers.push(callback); return timers.length; },
    document: { addEventListener() {} },
  };
  vm.runInNewContext(`${streamInteractionHelpers};${streamRenderHelper};globalThis.begin=beginManagerChatStreamInteraction;globalThis.end=endManagerChatStreamInteraction;globalThis.schedule=scheduleManagerChatStreamRender;`, context);
  context.begin({ target });
  message.content += ' updated';
  context.schedule(run);
  assert.equal(timers.length, 0, 'stream Markdown updates should pause while a table or copy control is being used');
  context.end();
  assert.equal(timers.length, 1, 'the latest Markdown should render after the interaction ends');
  timers.shift()();
  assert.deepEqual(renders, ['table updated']);
}

verifyStreamMarkdownRenderingIsThrottled();
for (const control of ['.chat-table-scroll', '.chat-code-copy', '.chat-table-download']) {
  verifyStreamMarkdownRenderingPausesDuringInteraction(control);
}

const line = text => ({
  querySelector: selector => selector === '.manager-code-text' ? { textContent: text } : null,
});
const numberedCode = {
  textContent: 'def load():return 1',
  querySelectorAll: selector => selector === '.manager-code-line'
    ? [line('def load():'), line('    return 1')]
    : [],
};

assert.equal(numberedCode.textContent, 'def load():return 1');
assert.equal(extractManagerCodeText(numberedCode), 'def load():\n    return 1');
assert.equal(extractManagerCodeText({ textContent: 'const value = 1;' }), 'const value = 1;');

async function verifySharedCodeHelpers() {
  const nativeCalls = [];
  const nativeContext = {
    navigator: {clipboard: {writeText: async value => nativeCalls.push(value)}},
    document: {createElement: () => { throw new Error('native clipboard should not create a textarea'); }},
  };
  vm.runInNewContext(`${copyHelper};globalThis.copy=copyManagerText;`, nativeContext);
  await nativeContext.copy('native copy');
  assert.deepEqual(nativeCalls, ['native copy']);

  const events = [];
  const textarea = {
    value: '', style: {},
    setAttribute: () => events.push('readonly'),
    focus: () => events.push('focus'),
    select: () => events.push('select'),
    setSelectionRange: (start, end) => events.push(['range', start, end]),
    remove: () => events.push('remove'),
  };
  const fallbackContext = {
    navigator: {clipboard: {writeText: async () => { throw new Error('clipboard denied'); }}},
    document: {
      createElement: tag => { assert.equal(tag, 'textarea'); return textarea; },
      body: {appendChild: node => { assert.equal(node, textarea); events.push('append'); }},
      execCommand: command => { assert.equal(command, 'copy'); events.push('exec'); return true; },
    },
  };
  vm.runInNewContext(`${copyHelper};globalThis.copy=copyManagerText;`, fallbackContext);
  await fallbackContext.copy(null);
  assert.equal(textarea.value, '');
  assert.equal(textarea.style.position, 'fixed');
  assert.deepEqual(events, ['readonly', 'append', 'focus', 'select', ['range', 0, 0], 'exec', 'remove']);

  fallbackContext.document.execCommand = () => false;
  await assert.rejects(fallbackContext.copy('fallback failed'), /当前浏览器不支持复制/);
  assert.equal(events.at(-1), 'remove', 'fallback textarea is cleaned after copy failure');
}

async function verifyConversationIsolation() {
  const sendStart = generationSource.indexOf('async function sendManagerChatStream(){');
  const sendHelper = sendStart < 0 ? '' : generationSource.slice(sendStart).trim();
  const stopHelper = generationSource.match(/function stopManagerChat\(\)\{[^\n]+\}/)?.[0];
  assert.ok(sendHelper, 'manager chat stream handler should be present');
  assert.ok(stopHelper, 'manager chat stop handler should be present');

  const sessions = ['session-a', 'session-b'].map(session_id => ({
    session_id, session_name: '新对话', messages: [], isDraft: true,
  }));
  const managerChat = {
    currentId: sessions[0].session_id,
    userCode: 'test-user',
    mode: 'llm',
    sqlMode: 'toolkit',
    sessions,
    activeRuns: new Map(),
  };
  const input = { value: 'query a' };
  const calls = [];
  const context = {
    managerChat,
    managerChatCurrent: () => sessions.find(item => item.session_id === managerChat.currentId),
    $: id => id === 'managerChatInput' ? input : { value: '100' },
    renderManagerChat() {},
    scrollManagerChatToMessage() {},
    isManagerAbortError: error => error?.name === 'AbortError',
    AbortController,
    DOMException,
    TextDecoder,
    performance,
    fetch: async (_url, options) => {
      calls.push(options);
      return { status: 200, ok: true, body: { getReader: () => ({ read: () => new Promise(() => {}) }) } };
    },
  };
  vm.runInNewContext(`${sendHelper};${stopHelper};globalThis.send=sendManagerChatStream;globalThis.stop=stopManagerChat;`, context);

  context.send();
  managerChat.currentId = sessions[1].session_id;
  input.value = 'query b';
  context.send();
  await Promise.resolve();

  assert.equal(calls.length, 2, 'starting a second conversation must not stop the first request');
  assert.equal(managerChat.activeRuns.size, 2);
  managerChat.currentId = sessions[0].session_id;
  context.stop();
  assert.equal(calls[0].signal.aborted, true);
  assert.equal(calls[1].signal.aborted, false, 'stopping one conversation must leave the other request running');
}

verifySharedCodeHelpers().then(verifyConversationIsolation).then(() => {
  console.log('PASS manager code copy and concurrent conversation isolation');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
