const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const wichat = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const template = fs.readFileSync('templates/manager/wichat.html', 'utf8');
const knowledge = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(template, /id="wichat-publish-selected"[^>]*>发布知识库</, 'multi-select exposes a publish-to-knowledge action');
assert.match(wichat, /\$\('wichat-publish-selected'\)\.onclick=\(\)=>actionMessages\('publish'\)/, 'the publish action is wired to the selection handler');
assert.match(wichat, /kind==="publish"[\s\S]*?publishKnowledgeFromWiChat\(state\.current,ids\)[\s\S]*?state\.selected\.clear\(\);state\.selectionMode=false;renderMessages\(state\.messages\)/, 'publishing uses all selected message ids and exits selection mode');
assert.match(wichat, /publishButton\.disabled=!state\.selected\.size\|\|!own/, 'publish is disabled for empty or non-owned selections');
assert.match(knowledge, /const payload = \{conversation_id:conversationId, message_ids:\[\.\.\.new Set\(ids\)\]\};/, 'the bridge sends all message ids in one batch');

const start = knowledge.indexOf('  window.publishKnowledgeFromWiChat = async');
const end = knowledge.indexOf('\n})();', start);
assert(start >= 0 && end > start, 'publish bridge is discoverable');
let requests = [], confirmed = 0;
const context = vm.createContext({
  request: async (path, payload) => { requests.push({path, payload}); return {success: true, items: [{id: 'a'}, {id: 'b'}]}; },
  uiConfirm: async () => { confirmed++; return true; },
  duplicateWarningMessage: duplicates => `重复：${duplicates.content?.join(',') || ''}`,
  window: {},
});
vm.runInContext(`${knowledge.slice(start, end)}\nglobalThis.publishBridge=window.publishKnowledgeFromWiChat;`, context);
(async () => {
  const result = await context.publishBridge('room', [7, 8, 8]);
  assert.deepEqual(JSON.parse(JSON.stringify(requests[0].payload)), {conversation_id: 'room', message_ids: [7, 8]});
  assert.equal(result.items.length, 2);
  assert.equal(confirmed, 0);

  requests = [];
  const duplicateContext = vm.createContext({
    request: async (path, payload) => {
      requests.push(payload);
      if (!payload.allow_duplicates) return {duplicate_warning: true, duplicates: {content: ['已有经验']}};
      return {success: true, items: [{id: 'a'}]};
    },
    uiConfirm: async () => { confirmed++; return true; },
    duplicateWarningMessage: duplicates => `重复：${duplicates.content?.join(',') || ''}`,
    window: {},
  });
  vm.runInContext(`${knowledge.slice(start, end)}\nglobalThis.publishBridge=window.publishKnowledgeFromWiChat;`, duplicateContext);
  await duplicateContext.publishBridge('room', [7]);
  assert.equal(confirmed, 1);
  assert.equal(requests[1].allow_duplicates, true);

  assert.match(index, /wichat\/wichat\.js\?v=[^"]*publish-multi-01/, 'the WiChat publish script cache key is fresh');
assert.match(index, /knowledge-base\/knowledge-base\.js\?v=[^"]*wichat-publish-batch-01/, 'the knowledge publish bridge cache key is fresh');
  console.log('PASS multi-select WiChat publish sends one batch and creates all selected records');
})().catch(error => { console.error(error); process.exitCode = 1; });
