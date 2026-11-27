const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const marked = require('../../static/manager/vendor/marked-12.0.2.min.js');

const source = fs.readFileSync('static/manager/chat/markdown.js', 'utf8')
  + '\n' + fs.readFileSync('static/manager/chat/generation.js', 'utf8')
  + '\nglobalThis.sendNonStream=sendManagerChat;globalThis.sendStream=sendManagerChatStream;';
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.ok(scripts.indexOf('chat/generation.js') < scripts.indexOf('manager-core.js'), 'generation functions load before chat event binding');

function setup({api, databaseSearch = false, model, streamChunks = [], frameMs = 1000, onFrame,
  typingSpeed = 100000, onStreamRender} = {}) {
  const calls = [], renders = [], scheduled = [], progressEvents = [], progressClears = [], reveals = [], markdownRenders = [];
  let now = 0;
  const session = {session_id: 'session-1', session_name: '新对话', isDraft: true, messages: []};
  const managerChat = {
    userCode: 'alice', sessions: [session], currentId: session.session_id, mode: 'search', sqlMode: 'toolkit',
    activeRuns: new Map(),
  };
  const input = {value: '  hello world  '};
  const context = {
    window: {marked},
    managerChat,
    managerChatTokensPerSecond: typingSpeed,
    setTimeout(callback, delay) { return queueMicrotask(() => { now += delay; callback(); }); },
    AbortController,
    DOMException,
    TextDecoder,
    TextEncoder,
    performance: {now: () => now},
    requestAnimationFrame: callback => {now += frameMs; onFrame?.(managerChat, now); callback(now); return now;},
    $: id => id === 'managerChatInput' ? input : id === 'managerChatDatabaseSearch' ? {checked: databaseSearch} : id === 'managerChatModel' && model ? {value: model} : null,
    managerChatCurrent: () => managerChat.sessions.find(item => item.session_id === managerChat.currentId),
    renderManagerChat() { renders.push('render'); },
    renderManagerChatWithoutAutoFollow() { renders.push('render-final'); },
    renderManagerChatStreamAnswer(run) { renders.push(`result:${run.message.result_tables?.[0].rows.length ?? 0}`);  markdownRenders.push(run.message.content); },
    scrollManagerChatToMessage() { renders.push('scroll'); },
    syncManagerChatMetrics(message) { renders.push(`metrics:${message.token_usage?.total_tokens ?? ''}`); },
    scheduleManagerChatStreamRender(run) {
      scheduled.push(run.message.content);
      onStreamRender?.(run, context);
    },
    appendManagerChatProgress(run, event) { progressEvents.push({session_id: run.session.session_id, ...event}); },
    clearManagerChatProgress(run) { progressClears.push(run.session.session_id); run.answerStarted = true; },
    updateManagerChatRevealDom(run, chunk) { reveals.push(chunk); },
    finishManagerChatReveal(run) { reveals.push(run.message.content); },
    updateManagerChatSendButton() {},
    renderManagerChatSessions() {},
    renderManagerRagReferences() {},
    api: async (url, options) => {
      const call = {url, options, body: options?.body ? JSON.parse(options.body) : null};
      calls.push(call);
      if (api) return api(call);
      return {content: 'answer', rag_references: [{name: 'source'}], message_count: 2};
    },
    fetch: async (url, options) => {
      const call = {url, options, body: options?.body ? JSON.parse(options.body) : null};
      calls.push(call);
      let index = 0;
      return {
        ok: true,
        status: 200,
        body: {getReader: () => ({read: async () => index < streamChunks.length
          ? {done: false, value: streamChunks[index++]}
          : {done: true}})},
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  return {context, calls, renders, scheduled, progressEvents, progressClears, reveals, markdownRenders, input, session};
}

function event(type, payload) {
  return new TextEncoder().encode(`event: ${type}\ndata: ${JSON.stringify(payload)}\n\n`);
}

(async () => {
  const direct = setup();
  await direct.context.sendNonStream();
  assert.equal(direct.calls[0].url, '/jxai/apijson/sessions/chat');
  assert.deepEqual(direct.calls[0].body, {
    name_code: 'alice', session_id: 'session-1', session_name: 'hello world', mode: 'search',
    sql_mode: 'toolkit', database_search: false, content: 'hello world',
  });
  assert.deepEqual(Array.from(direct.session.messages, item => item.content), ['hello world', 'answer']);
  assert.deepEqual(Array.from(direct.session.messages[1].rag_references, item => item.name), ['source']);
  assert.equal(direct.session.isDraft, false);
  assert.equal(direct.context.managerChat.activeRuns.size, 0);

  for (const method of ['sendNonStream', 'sendStream']) {
    const draft = setup({databaseSearch: true, streamChunks: [event('done', {message_count: 2})],
      api: async () => {
        draft.session.mode = 'llm';
        draft.session.database_search = false;
        return {content: 'answer', message_count: 2};
      }});
    const saved = [];
    draft.session.mode = 'search';
    draft.session.database_search = true;
    draft.context.saveManagerChatMode = (session, user) => saved.push([session.mode, session.database_search, user]);
    await draft.context[method]();
    assert.deepEqual(saved, [method === 'sendStream' ? ['search', true, 'alice'] : ['llm', false, 'alice']]);
  }

  const selected = setup({model: 'SGGM-NLP-14B'});
  const selectedStream = setup({model: 'SGGM-NLP-80B'});
  await selected.context.sendNonStream();
  await selectedStream.context.sendStream();
  assert.equal(selected.calls[0].body.model, 'SGGM-NLP-14B');
  assert.equal(selectedStream.calls[0].body.model, 'SGGM-NLP-80B');

  const longAnswer = '| A |\n|---|\n| 中文😀 |\n\n```sql\nSELECT 1;\n```\n'.repeat(400);
  const long = setup({api: async () => ({content: longAnswer}), frameMs: 16});
  long.context.managerChat.mode = 'llm';
  long.session.messages = Array.from({length: 500}, () => ({role: 'assistant', content: 'old answer'}));
  await long.context.sendNonStream();
  assert.deepEqual(long.renders, ['render', 'scroll', 'metrics:'], 'completion updates metrics without rebuilding history');
  assert.equal(long.reveals.slice(0, -1).join(''), longAnswer);
  assert.equal(long.reveals.at(-1), longAnswer);

  const background = setup({api: async () => ({content: longAnswer}), frameMs: 16, onFrame(chat) { chat.currentId = 'other'; }});
  background.context.managerChat.mode = 'llm';
  await background.context.sendNonStream();
  assert.deepEqual(background.renders, ['render', 'scroll']);
  assert.deepEqual(background.reveals, [], 'background completion must not repaint the active conversation');
  assert.equal(background.session.messages.at(-1).content, longAnswer);

  const failed = setup({api: async () => { throw new Error('upstream failed'); }});
  await failed.context.sendNonStream();
  assert.match(failed.session.messages[1].content, /^请求失败：upstream failed$/);
  assert.equal(failed.session.messages[1].thinking, false);
  assert.equal(failed.context.managerChat.activeRuns.size, 0);

  let finishRequest;
  const cancelled = setup({api: () => new Promise(resolve => { finishRequest = resolve; })});
  const pending = cancelled.context.sendNonStream();
  await Promise.resolve();
  assert.equal(cancelled.context.managerChat.activeRuns.size, 1);
  await cancelled.context.sendNonStream();
  assert.equal(cancelled.context.managerChat.activeRuns.get('session-1').controller.signal.aborted, true);
  finishRequest({content: 'late result', message_count: 2});
  await pending;
  assert.equal(cancelled.session.messages.length, 2, 'cancelling an active conversation must not submit a second user message');
  assert.equal(cancelled.session.messages[1].content, '已停止生成');
  assert.equal(cancelled.context.managerChat.activeRuns.size, 0);

  const firstDelta = event('delta', {content: '结果'});
  const batchedAnswer = '一😀二三四五六七八九十';
  const batched = setup({typingSpeed: 40, streamChunks: [
    Buffer.concat([event('delta', {content: batchedAnswer}), event('done', {message_count: 2})]),
  ]});
  await batched.context.sendStream();
  assert.equal(batched.scheduled[0], '一😀', 'batched SSE output displays the first characters together without splitting emoji');
  assert.ok(batched.scheduled.length > 2, 'a single network packet still produces several visible updates');
  assert.equal(batched.session.messages.at(-1).content, batchedAnswer);

  const replaced = setup({typingSpeed: 40, streamChunks: [
    event('delta', {content: batchedAnswer}),
    Buffer.concat([event('replace', {content: '已更正'}), event('done', {})]),
  ]});
  await replaced.context.sendStream();
  assert.deepEqual(replaced.scheduled, ['一😀', '已更正'], 'a corrected answer discards queued text from the old answer');

  const stoppedPlayback = setup({typingSpeed: 40, streamChunks: [
    Buffer.concat([event('delta', {content: batchedAnswer}), event('done', {})]),
  ], onStreamRender(run, context) { context.stopManagerChat(); }});
  await stoppedPlayback.context.sendStream();
  assert.deepEqual(stoppedPlayback.scheduled, ['一😀'], 'stopping playback does not reveal queued text');
  assert.equal(stoppedPlayback.session.messages.at(-1).content, '一😀（已停止生成）');
  assert.equal(stoppedPlayback.context.managerChat.activeRuns.size, 0);

  const progress = event('progress', {text: '数据库查询完成', status: 'completed'});
  const utf8Start = firstDelta.findIndex(byte => byte >= 0xe0);
  assert.ok(utf8Start > 0, 'delta sample should include a multi-byte UTF-8 character');
  const streamed = setup({databaseSearch: true, streamChunks: [
    progress,
    firstDelta.slice(0, utf8Start + 1),
    firstDelta.slice(utf8Start + 1),
    event('usage', {total_tokens: 3}),
    event('delta', {content: ' answer'}),
    event('done', {message_count: 2, token_usage: {total_tokens: 4}, rag_references: [{name: 'evidence'}]}),
  ]});
  await streamed.context.sendStream();
  assert.equal(streamed.calls[0].url, '/jxai/apijson/sessions/chat/stream');
  assert.equal(streamed.calls[0].options.credentials, 'same-origin');
  assert.equal(streamed.calls[0].options.headers['Content-Type'], 'application/json');
  assert.deepEqual(streamed.calls[0].body, {
    name_code: 'alice', session_id: 'session-1', session_name: 'hello world', mode: 'search',
    sql_mode: 'toolkit', database_search: true, content: 'hello world',
  });
  assert.equal(streamed.session.messages[1].content, '结果 answer');
  assert.equal(streamed.session.messages[1].token_usage.total_tokens, 4);
  assert.equal(streamed.session.messages[1].rag_references[0].name, 'evidence');
  assert.equal(streamed.session.isDraft, false);
  assert.deepEqual(streamed.scheduled, ['结果', '结果 answer']);
  assert.deepEqual(streamed.progressEvents.map(item => item.text), ['数据库查询完成']);
  assert.deepEqual(streamed.progressClears, ['session-1'], 'the process log clears at the first answer delta');
  assert.equal(streamed.context.managerChat.activeRuns.size, 0);

  const table = {title: '明细', columns: ['项目'], rows: [['样例甲'], ['样例乙']]};
  const fullAnswer = '| 项目 |\n| --- |\n| 样例甲 |\n| 样例乙 |\n\n查询完成。';
  const structured = setup({typingSpeed: 40, databaseSearch: true, streamChunks: [
    event('result_tables', {tables: [table], overview: '共两项。'}),
    event('delta', {content: '查询'}),
    event('delta', {content: '完成。'}),
    event('done', {content: fullAnswer}),
  ]});
  structured.context.managerChat.sqlMode = 'agent_nl2sql';
  await structured.context.sendStream();
  const reply = structured.session.messages[1];
  assert.equal(structured.calls[0].body.structured_results, true);
  assert.deepEqual(structured.scheduled, ['查询', '查询完成。']);
  assert.equal(reply.result_overview, '共两项。');
  assert.deepEqual(Array.from(reply.result_tables[0].rows, row => row[0]), ['样例甲', '样例乙']);
  assert.equal(reply.content, fullAnswer);
  assert.equal(reply.display_content, '查询完成。');
  assert.equal(reply.elapsedSeconds, (structured.context.performance.now() / 1000).toFixed(2));
  assert.ok(structured.renders.includes('result:2'));
  assert.ok(!structured.renders.includes('render-final'), 'an existing result table stays mounted');

  const introduction = '这是随输出逐步显示的说明。\n\n';
  const markdownTable = '| 项目 | 数量 |\n| --- | --- |\n| 样例甲 | 1 |\n| 样例乙 | 2 |';
  const ending = '\n\n正文继续显示直到完成。';
  const markdownAnswer = introduction + markdownTable + ending;
  for (const sqlMode of ['toolkit', 'agent']) {
    const chunks = [introduction, markdownTable.slice(0, 13), markdownTable.slice(13, -8),
      markdownTable.slice(-8), ending.slice(0, 2), ending.slice(2)];
    const streaming = setup({typingSpeed: 40, streamChunks: [
      ...chunks.map(content => event('delta', {content})), event('done', {content: markdownAnswer}),
    ]});
    const nonStreaming = setup({
      typingSpeed: 40, frameMs: 200, api: async () => ({content: markdownAnswer}),
    });
    streaming.context.managerChat.sqlMode = nonStreaming.context.managerChat.sqlMode = sqlMode;
    await streaming.context.sendStream();
    await nonStreaming.context.sendNonStream();
    for (const [run, updates] of [[streaming, streaming.scheduled], [nonStreaming, nonStreaming.markdownRenders]]) {
      assert.equal(run.session.messages.at(-1).content, markdownAnswer);
      assert.ok(updates.some(text => text && introduction.startsWith(text)), 'prose appears before the table');
      assert.ok(updates.some(text => text.includes(markdownTable) && text !== markdownAnswer), 'the table appears before the answer is complete');
      assert.ok(updates.every(text => !text.includes('| 项') || text.includes(markdownTable)), 'partial tables must never appear');
    }
  }

  const withTotals = introduction + markdownTable + '\n\n| 合计 | 3 |';
  const windowsAnswer = withTotals.replaceAll('\n', '\r\n');
  const totals = setup({typingSpeed: 40, streamChunks: [
    event('delta', {content: windowsAnswer.slice(0, -4)}),
    event('delta', {content: windowsAnswer.slice(-4)}),
    event('done', {content: windowsAnswer}),
  ]});
  await totals.context.sendStream();
  assert.equal(totals.session.messages.at(-1).content, windowsAnswer);
  assert.ok(totals.scheduled.every(text => !text.includes('| 项') || text === windowsAnswer),
    'a separated total row is displayed with the table, including at end of stream');

  const fenced = setup({typingSpeed: 40, streamChunks: [
    event('delta', {content: '\u0060\u0060\u0060md\n' + markdownTable + '\n\u0060\u0060\u0060'}),
  ]});
  await fenced.context.sendStream();
  assert.ok(fenced.scheduled.some(text => text.includes('| 项') && !text.includes(markdownTable)),
    'table examples in fenced code still reveal as text');

  const interrupted = setup({typingSpeed: 40, streamChunks: [
    event('delta', {content: introduction + markdownTable.slice(0, -8)}),
    event('error', {message: '连接中断'}),
  ]});
  await interrupted.context.sendStream();
  assert.ok(interrupted.scheduled.every(text => !text.includes('| 项')));
  assert.equal(interrupted.session.messages.at(-1).content, '请求失败：连接中断');

  const streamFailed = setup({streamChunks: [event('error', {message: '大模型服务繁忙（HTTP 503），已重试，请稍后重试'})]});
  await streamFailed.context.sendStream();
  assert.equal(streamFailed.session.messages[1].content, '请求失败：大模型服务繁忙（HTTP 503），已重试，请稍后重试');
  assert.equal(streamFailed.session.messages[1].thinking, false);
  assert.equal(streamFailed.context.managerChat.activeRuns.size, 0);
  console.log('PASS manager chat direct/stream requests, SSE events, cancellation, errors and cleanup');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
