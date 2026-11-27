const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/chat/message-actions.js', 'utf8');
const rendererSource = fs.readFileSync('static/manager/chat/renderer.js', 'utf8');
const referencesSource = fs.readFileSync('static/manager/chat/references.js', 'utf8');
const scriptsTemplate = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const indexHtml = fs.readFileSync('templates/manager/index.html', 'utf8');
const markupSource = source.match(/function managerChatMessageActions\(message,index\)\{[^\n]+\}/)?.[0];
const handlerSource = source.match(/\$\('managerChatMessages'\)\.onclick=async event=>\{([\s\S]*?)const copyButton=/)?.[1];
assert.ok(markupSource, 'message action markup helper should exist');
assert.ok(handlerSource, 'message action handler should exist');

const metricsSource = rendererSource.match(/function managerChatMetricMarkup\(message\)\{[^\n]+\}/)?.[0];
assert.ok(metricsSource, 'chat metrics helper should exist');
const managerChatMetricMarkup = vm.runInNewContext(`(${metricsSource})`, {
  escapeHtml: value => String(value),
  formatTokenTotal: value => String(value ?? 0),
});
const metrics = managerChatMetricMarkup({
  mode: 'search',
  rag_stats: { vector_queries: 1, recall_hits: 20 },
  sql_stats: { tool_calls: 0 },
  rag_references: [{}, {}],
});
assert.ok(metrics.indexOf('SQL查询0次') < metrics.indexOf('向量查询1次'), 'SQL metric appears before vector metric without inserted spaces');
assert.ok(metrics.includes('引用2条'), 'citation count stays compact in the metrics row');
assert.match(referencesSource, /button\.className\s*=\s*'chat-rag-reference-toggle'[\s\S]*?button\.textContent\s*=\s*`命中文档\$\{references\.length\}`[\s\S]*?metrics\.appendChild\(button\)/, 'matched documents append as plain text after the citation count');
assert.match(enterpriseCss, /\.rag-reference-modal \.modal-message[^\n]*font-size:12px/, 'document drawer uses compact body typography');
assert.match(enterpriseCss, /\.rag-document \{[^\n]*border-radius:13px/, 'retrieved documents use compact colored cards');
assert.match(enterpriseCss, /\.modal-card\.rag-reference-modal \{[^\n]*border-radius:0/, 'the document drawer has square corners');
assert.match(enterpriseCss, /\.rag-reference-heading \{ display:flex;[^\n]*gap:8px/, 'the drawer title and result count share a compact row');
assert.match(enterpriseCss, /\.rag-reference-close \{[^\n]*width:24px; height:24px;[^\n]*border-radius:7px;[^\n]*font-size:12px/, 'the drawer close glyph and its border shrink together');
assert.match(enterpriseCss, /#shell \.chat-rag-reference-toggle \{[^\n]*border:\s*0; border-radius:\s*0;[^\n]*background:\s*transparent/, 'matched documents are a plain-text action instead of a bubble');
assert.match(enterpriseCss, /#shell \.chat-message-metrics \{[^\n]*align-items:\s*center/, 'matched-document text is vertically centered with the metric pills');
assert.match(enterpriseCss, /#shell \.chat-rag-reference-toggle \{[^\n]*height:\s*21px; min-height:\s*21px;[^\n]*text-decoration-line:\s*underline/, 'matched documents share the pill height and look clickable with a persistent underline');
assert.match(indexHtml, /manager-enterprise\.css\?v=[\w-]+/, 'the refreshed drawer stylesheet uses a new cache key');
assert.ok(scriptsTemplate.indexOf('chat/message-actions.js') < scriptsTemplate.indexOf('chat/renderer.js'), 'message action rendering loads before the chat renderer');
assert.ok(scriptsTemplate.indexOf('chat/renderer.js') < scriptsTemplate.indexOf('manager-core.js'), 'chat renderers load before the controller that calls them');
assert.ok(scriptsTemplate.indexOf('manager-core.js') < scriptsTemplate.indexOf('chat/references.js'), 'RAG interactions extend the initialized chat controller');

const managerChatMessageActions = vm.runInNewContext(`(${markupSource})`);
assert.equal(managerChatMessageActions({ role: 'assistant' }, 0), '');
const markup = managerChatMessageActions({ role: 'user' }, 3);
assert.match(markup, /data-chat-message-action="edit" data-message-index="3"/);
assert.match(markup, /data-chat-message-action="copy" data-message-index="3"/);

async function verifyEditCopiesHistoryIntoComposer() {
  const events = [];
  const input = {
    value: '',
    dispatchEvent: event => events.push(event.type),
    focus: () => events.push('focus'),
    setSelectionRange: (start, end) => events.push(`selection:${start}:${end}`),
  };
  const message = { role: 'user', content: 'please change this' };
  const button = { dataset: { chatMessageAction: 'edit', messageIndex: '0' } };
  const context = {
    managerChatCurrent: () => ({ messages: [message] }),
    $: id => id === 'managerChatInput' ? input : null,
    Event: class { constructor(type) { this.type = type; } },
  };
  const handler = vm.runInNewContext(`(async event=>{${handlerSource}const copyButton=null;})`, context);
  await handler({ target: { closest: selector => selector === '[data-chat-message-action]' ? button : null } });
  assert.equal(input.value, message.content);
  assert.deepEqual(events, ['input', 'focus', `selection:${message.content.length}:${message.content.length}`]);
}

async function verifyCopyCopiesOriginalInput() {
  const copied = [];
  const labels = [];
  const button = {
    dataset: { chatMessageAction: 'copy', messageIndex: '0' },
    setAttribute: (_name, value) => labels.push(value),
    title: '',
  };
  const context = {
    managerChatCurrent: () => ({ messages: [{ role: 'user', content: 'copy exactly' }] }),
    $: () => null,
    copyManagerText: async value => copied.push(value),
    window: {ManagerActionFeedback:{success(control,label){assert.equal(control,button);labels.push(label);}}},
  };
  const handler = vm.runInNewContext(`(async event=>{${handlerSource}const copyButton=null;})`, context);
  await handler({ target: { closest: selector => selector === '[data-chat-message-action]' ? button : null } });
  assert.deepEqual(copied, ['copy exactly']);
  assert.deepEqual(labels, ['已复制']);

}

Promise.all([verifyEditCopiesHistoryIntoComposer(), verifyCopyCopiesOriginalInput()]).then(() => {
  console.log('PASS manager chat history message actions');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
