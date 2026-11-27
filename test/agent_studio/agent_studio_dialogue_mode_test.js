const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const start = script.indexOf('  async function sendChatAgentMessage()');
const end = script.indexOf('\n  function selectAgent(id)', start);
assert.ok(start >= 0 && end > start, 'the chat send function can be isolated');
const sendSource = script.slice(start, end);
const closeStart = script.indexOf('  function closeChatAgent()');
const closeEnd = script.indexOf('\n  async function sendChatAgentMessage()', closeStart);
assert.ok(closeStart >= 0 && closeEnd > closeStart, 'the chat close function can be isolated');

function verifyCloseRestoresEditor() {
  const calls = [];
  const view = {dataset: {chatAgent: 'open'}, querySelector() { return null; }};
  const panel = {hidden: false};
  const mode = {hidden: true};
  const context = vm.createContext({
    activeAgentId: '42',
    activeAgentTab: 'mine',
    chatAgentTargetId: '42',
    chatAgentTarget: {id: 42},
    chatAgentPreviousState: {tab: 'mine', tools: ['calculate'], collections: ['handbook']},
    chatAgentLayoutTimer: 0,
    chatAgentOpen() { return view.dataset.chatAgent === 'open'; },
    chatAgentToolCardRects() { return new Map(); },
    animateChatAgentToolCards() {},
    clearTimeout,
    setTimeout,
    el(id) {
      if (id === 'view-agent-studio') return view;
      if (id === 'agentStudioChatAgentPanel') return panel;
      if (id === 'agentStudioChatAgentMode') return mode;
      return {};
    },
    updateAgentToolPanelCopy(value) { calls.push(['copy', value]); },
    renderTools(tools, collections) { calls.push(['tools', tools, collections]); },
    getStudioAgent(id) { return {id}; },
    setAgentEditorAccess(agent) { calls.push(['access', agent.id]); },
    updateAgentTabs() { calls.push(['tabs']); },
    renderAgents() { calls.push(['agents']); },
  });
  vm.runInContext(script.slice(closeStart, closeEnd), context);
  context.closeChatAgent();
  assert.equal(panel.hidden, true);
  assert.equal(mode.hidden, false);
  assert.equal(context.chatAgentTargetId, '');
  assert.equal(context.chatAgentTarget, null);
  assert.equal(context.chatAgentPreviousState, null);
  assert.equal(context.activeAgentTab, 'mine');
  assert.equal(view.dataset.chatAgent, undefined);
  assert.deepEqual(calls, [
    ['copy', 'default'],
    ['tools', ['calculate'], ['handbook']],
    ['access', '42'],
    ['tabs'],
    ['agents'],
  ]);
}

verifyCloseRestoresEditor();

async function sendFor(targetId) {
  const calls = [];
  const rendered = [];
  const messages = [{role: 'user', content: '之前的问题'}, {role: 'assistant', content: '之前的回答'}];
  const input = {value: '继续', focus() {}};
  const status = {classList: {add() {}}};
  const context = vm.createContext({
    base: '/api',
    chatAgentMessages: messages,
    chatAgentMessagesByTarget: new Map(),
    chatAgentPendingFilesByTarget: new Map(),
    chatAgentTargetId: targetId,
    chatAgentTarget: {id: targetId, name: targetId === 'system:chat-agent' ? 'ChatAgent' : '个人助手'},
    chatAgentSending: false,
    chatAgentEngine: 'agent',
    chatAgentTools: ['calculate'],
    tools: [],
    toolNames: {calculate: '安全计算'},
    chatAgentCollections: ['handbook'],
    clearTimeout,
    setTimeout,
    el(id) { return id === 'agentStudioChatAgentInput' ? input : status; },
    setChatAgentBusy() {},
    renderChatAgentMessages() { rendered.push({...messages.at(-1)}); },
    setText() {},
    fetch: async (url, options) => {
      calls.push({url, payload: JSON.parse(options.body)});
      return {ok: true, body: {}};
    },
    readWorkProgress: async (response, onProgress, onAnswer, onTrace) => {
      onTrace?.([{tool:'calculate', status:'running'}]);
      onTrace?.([{tool:'calculate', status:'completed'}]);
      onAnswer?.({type: 'delta', content: '继续'});
      onAnswer?.({type: 'delta', content: '回答'});
      return {answer: '继续回答', runtime_engine: 'agent', duration_ms: 12};
    },
  });
  vm.runInContext(sendSource, context);
  await context.sendChatAgentMessage();
  return {calls, messages, input, context, rendered};
}

(async () => {
  const personal = await sendFor('42');
  assert.equal(personal.calls[0].url, '/api/agents/42/run');
  assert.deepEqual(personal.calls[0].payload, {
    question: '继续',
    history: [{role: 'user', content: '之前的问题'}, {role: 'assistant', content: '之前的回答'}],
    stream: true,
  });
  assert.equal(personal.messages.at(-1).content, '继续回答');
  assert.deepEqual(personal.rendered.slice(0, 4).map(message => message.status), [
    '思考中', '调用工具中 · 安全计算', '正在整理工具结果 · 安全计算', '正在回答',
  ]);
  assert.equal(personal.rendered[3].content, '继续');
  assert.equal(personal.rendered.at(-1).status, undefined);
  assert.equal(personal.calls[0].payload.stream, true, 'dialogue mode requests SSE streaming');
  assert.equal(personal.context.chatAgentMessagesByTarget.get('42'), personal.messages);

  const system = await sendFor('system:chat-agent');
  assert.equal(system.calls[0].url, '/api/chat-agent/run');
  assert.equal(system.calls[0].payload.runtime_engine, 'agent');
  assert.deepEqual(system.calls[0].payload.tools, ['calculate']);
  assert.deepEqual(system.calls[0].payload.collections, ['handbook']);
  console.log('PASS dialogue mode sends target agent history and preserves the system ChatAgent endpoint');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
