const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const render = script.slice(script.indexOf('  function renderChatAgentMessages('), script.indexOf('  function updateChatAgentMode('));
function node() {
  return {
    children: [],
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children.length = 0; },
  };
}

const root = node();
const userAvatar = '<span class="chat-avatar">我</span>';
const attachments = [{filename:'天气.txt'}];
vm.runInNewContext(render + '\nrenderChatAgentMessages();', {
  el: () => root,
  document: {createElement: node},
  chatAgentMessages: [
    {role:'user', content:'南昌天气如何？', attachments},
    {role:'assistant', content:'晴天', meta:'纯Chat · 10 ms'},
    {role:'assistant', content:'', pending:true},
  ],
  managerChatUserAvatarMarkup: () => userAvatar,
  chatAgentBubbleMarkup: message => message.content,
  renderChatAgentMessageFiles(content, files) { content.append(files); },
});

assert.equal(root.children.length, 2);
const [user, assistant] = root.children;
assert.match(user.className, /is-user/);
assert.equal(user.innerHTML, userAvatar);
assert.equal(user.children[0].children[0].textContent, '南昌天气如何？');
assert.equal(user.children[0].children[1], attachments);
assert.doesNotMatch(assistant.className, /is-user/);
assert.match(assistant.innerHTML, /chat-avatar.*avatar-assistant\.png/);
assert.equal(assistant.children[0].children[0].innerHTML, '晴天');
assert.equal(assistant.children[0].children[1].textContent, '纯Chat · 10 ms');
console.log('PASS chat-mode avatars, message content, attachments and response metadata');
