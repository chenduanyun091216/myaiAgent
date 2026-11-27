const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const start = script.indexOf('  async function deleteAgent(agent) {');
const end = script.indexOf('\n  function resetEditor()', start);
assert.ok(start >= 0 && end > start, 'deleteAgent source is discoverable');

function setup() {
  const events = [];
  const state = { renderCount: 0, alert: '', status: '' };
  let confirmResolve, motionResolve, requestResolve;
  const confirmPromise = new Promise(resolve => { confirmResolve = resolve; });
  const motionPromise = new Promise(resolve => { motionResolve = resolve; });
  const requestPromise = new Promise((resolve, reject) => { requestResolve = { resolve, reject }; });
  const card = {style: {}, querySelector: () => ({dataset: {agentSelect: 'a1'}}), getBoundingClientRect: () => ({top: 0})};
  const entry = { dataset: { agentSelect: 'a1' }, closest: () => card };
  const context = {
    agents: [{ id: 'a1', name: '智能体A' }],
    activeAgentId: '',
    base: '/jxai/apijson/agent-studio',
    workAgent: null,
    uiConfirm: () => confirmPromise,
    closeWorkAgent: async () => { events.push('close'); },
    el: id => id === 'agentStudioList' ? { querySelectorAll: selector => selector === '[data-agent-select]' ? [entry] : [card] } : { close() {}, dataset: {} },
    animateManagerCardDelete: () => { events.push('animate'); return motionPromise; },
    api: () => { events.push('api'); return requestPromise; },
    removeProjectHandle: async () => { events.push('cleanup'); },
    resetEditor: () => { events.push('reset'); },
    renderAgents: () => { state.renderCount++; events.push('render'); },
    setText: (_id, text) => { state.status = text; },
    uiAlert: async text => { state.alert = text; },
  };
  vm.runInNewContext(`${script.slice(start, end)}\n;globalThis.__deleteAgent=deleteAgent;`, context);
  return {
    context, events, state, card,
    run: agent => context.__deleteAgent(agent),
    confirm: value => confirmResolve(value),
    finishMotion: () => motionResolve(),
    finishRequest: () => requestResolve.resolve(),
    failRequest: error => requestResolve.reject(error),
  };
}

async function flush() {
  for (let index = 0; index < 8; index++) await Promise.resolve();
}

(async () => {
  const success = setup();
  const successRun = success.run({ id: 'a1', name: '智能体A' });
  success.confirm(true);
  await flush();
  assert.deepEqual(success.events.slice(0, 2), ['animate', 'api'], '粒子动画在确认关闭后、删除请求完成前立即开始');
  assert.equal(success.events.includes('cleanup'), false, '动画不等待删除接口返回');
  success.finishMotion();
  await flush();
  assert.equal(success.card.style.visibility, 'hidden', '请求未完成时卡片保持布局但不可见，避免提前移除导致其他卡片跳动');
  success.finishRequest();
  await successRun;
  assert.equal(success.context.agents.length, 0, '成功后从列表移除智能体');
  assert.equal(success.card.style.visibility, '', '最终状态清理卡片可见性');
  assert.ok(success.events.includes('render'));

  const failure = setup();
  const failureRun = failure.run({ id: 'a1', name: '智能体A' });
  failure.confirm(true);
  await flush();
  failure.finishMotion();
  await flush();
  assert.equal(failure.card.style.visibility, 'hidden', '请求未完成时卡片保持布局但不可见');
  failure.failRequest(new Error('删除失败'));
  await failureRun;
  assert.equal(failure.context.agents.length, 1, '删除失败时保留智能体');
  assert.equal(failure.card.style.visibility, '', '删除失败时恢复卡片');
  assert.ok(failure.events.includes('render'));
  assert.equal(failure.state.alert, '删除失败');

  const cancelled = setup();
  const cancelledRun = cancelled.run({ id: 'a1', name: '智能体A' });
  cancelled.confirm(false);
  await cancelledRun;
  assert.deepEqual(cancelled.events, [], '取消确认时不播放动画也不请求删除');

  console.log('PASS agent studio delete motion starts immediately and restores on failure');
})().catch(error => { console.error(error); process.exitCode = 1; });
