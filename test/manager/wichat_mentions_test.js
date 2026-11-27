const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const start = source.indexOf('  function renderBodyHtml(body){');
const end = source.indexOf('  function renderLlmAnswer', start);
const alice = {username: 'alice', full_name: '小明'};
const bob = {username: 'bob', full_name: '小明明'};
const state = {user: alice, mentionMembers: [alice, bob]};
const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const context = {state, esc};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
const render = text => context.renderBodyHtml(text);
assert.match(render('@alice 请看一下'), /wichat-mention-self/);
assert.match(render('@所有人 请看一下'), /wichat-mention-all/);
assert.match(render('@小明 请看一下'), /wichat-mention-self/);
assert.doesNotMatch(render('@小明明 请看一下'), /wichat-mention-self/);
assert.doesNotMatch(render('@alice_other @alice2'), /wichat-mention-self/);
state.user = bob;
assert.doesNotMatch(render('@alice 请看一下'), /wichat-mention-self/);
assert.match(render('@bob 请看一下'), /wichat-mention-self/);
state.mentionMembers.push({username: 'other', full_name: '小明明'});
assert.doesNotMatch(render('@小明明'), /wichat-mention-self/);
state.user = alice;
state.mentionMembers = [];
assert.match(render('@alice'), /wichat-mention-self/);
assert.match(render('@所有人'), /wichat-mention-all/);
assert.ok(!render('<script>@alice</script>').includes('<script>'));
console.log('PASS viewer-specific mentions, prefix boundaries, duplicate names and escaping');

const input = {
  getBoundingClientRect: () => ({left: 0, top: 220, width: 280}),
  setSelectionRange() {},
  focus() {},
};
const menu = {hidden: true, style: {}, offsetHeight: 150};
Object.assign(context, {
  $: id => ({'wichat-input': input, 'wichat-at-menu': menu, 'wichat-mode-menu': {hidden: true}}[id]),
  avatarMarkup: () => '',
  isAbaoConversation: () => false,
  updateModelChip() {},
});
const composeStart = source.indexOf('  function onComposeInput(){');
const composeEnd = source.indexOf('  function replacePendingFiles', composeStart);
vm.runInContext(source.slice(composeStart, composeEnd), context);
const abao = {username: 'abao', full_name: 'A宝'};
state.current = 'group';
state.conversations = [{id: 'group', kind: 'group'}, {id: 'direct', kind: 'direct'}];
state.mentionMembers = [alice, abao, bob];
function typeMention(value) {
  input.value = value;
  input.selectionStart = input.selectionEnd = value.length;
  context.onComposeInput();
  return Array.from(menu.innerHTML.matchAll(/data-at-username="([^"]+)"/g), match => match[1]);
}
assert.deepEqual(typeMention('@'), ['__all__', 'abao', 'alice', 'bob']);
assert.match(menu.innerHTML, /data-at-username="abao"[^>]*><span class="wichat-at-name">A宝<\/span><span class="wichat-item-badge">AI智能助手<\/span>/);
assert.equal(menu.innerHTML.match(/AI智能助手/g).length, 1);
context.onComposeKeydown({key: 'ArrowDown', preventDefault() {}});
context.onComposeKeydown({key: 'Enter', preventDefault() {}});
assert.equal(input.value, '@A宝 ');
assert.equal(menu.hidden, true);
assert.deepEqual(typeMention('@小'), ['alice', 'bob']);
assert.deepEqual(typeMention('@ABAO'), ['abao']);
state.current = 'direct';
state.mentionMembers = [];
typeMention('@');
assert.equal(menu.hidden, true);
console.log('PASS group mention ordering, assistant label, filtering and keyboard selection');
