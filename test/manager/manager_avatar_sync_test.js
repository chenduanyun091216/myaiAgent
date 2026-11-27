const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const lines = fs.readFileSync('static/manager/account-avatar.js', 'utf8').split('\n');
const functions = ['renderManagerAccount', 'managerUserAvatarInitial', 'managerUserAvatarSource',
  'managerChatUserAvatarSource', 'managerAvatarImageMarkup', 'managerChatUserAvatarMarkup'];
const source = functions.map(name => lines.find(line => line.startsWith(`function ${name}(`))).join('\n');
const avatars = [{ outerHTML: 'old' }, { outerHTML: 'old' }];
const account = { innerHTML: '', querySelector: () => ({}) };
const messages = { scrollTop: 123 };
const context = {
  managerCurrentUser: { username: 'alice', full_name: 'Alice', avatar_mode: 'default' },
  $: id => id === 'account' ? account : id === 'shell' ? { dataset: {} } : messages,
  document: { body: {dataset: {}}, querySelectorAll: selector => {
    assert.equal(selector, '#managerChatMessages .chat-message.user .chat-avatar');
    return avatars;
  } },
  window: {}, escapeHtml: value => String(value ?? ''),
  managerUserDisplayName: user => typeof user === 'object' ? (user.full_name || user.username || user.sender) : user,
};
vm.createContext(context);
vm.runInContext(source, context);
function update(user) {
  context.nextUser = user;
  vm.runInContext('renderManagerAccount(nextUser)', context);
}
update({ username: 'alice', avatar_mode: 'preset', avatar_preset: 'head_01' });
avatars.forEach(avatar => assert.match(avatar.outerHTML, /head_01\.png/));
update({ username: 'alice', avatar_mode: 'custom', avatar_file_id: 'new-file' });
avatars.forEach(avatar => assert.match(avatar.outerHTML, /new-file\/download/));
update({ username: 'alice', avatar_mode: 'default', avatar_file_id: null });
avatars.forEach(avatar => assert.match(avatar.outerHTML, /manager-user-avatar-default/));
const previous = avatars.map(avatar => avatar.outerHTML);
update({ username: 'bob', avatar_mode: 'preset', avatar_preset: 'head_30' });
assert.deepEqual(avatars.map(avatar => avatar.outerHTML), previous);
assert.equal(messages.scrollTop, 123);
const embedTemplate = fs.readFileSync('templates/chat_embed.html', 'utf8');
const avatarSource = embedTemplate.match(/data-chat-user-avatar="([^"]+)"/)?.[1];
assert.match(avatarSource, /^\/jxai\/manager\/assets\/manager\/chat\/avatar-user\.png\?v=/);
context.document.body.dataset.chatUserAvatar = avatarSource;
context.managerCurrentUser = null;
const embedded = vm.runInContext('managerChatUserAvatarMarkup()', context);
assert.ok(embedded.includes(`<img src="${avatarSource}" alt="我"`));
assert.doesNotMatch(embedded, /manager-user-avatar-initial/);
console.log('PASS preset/custom/default avatar updates, account isolation and preserved chat scroll');
