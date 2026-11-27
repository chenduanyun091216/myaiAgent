const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const favoritesCss = fs.readFileSync(path.join(__dirname, '../../static/manager/personal-favorites/personal-favorites.css'), 'utf8');
const favoritesHtml = fs.readFileSync(path.join(__dirname, '../../templates/manager/personal-favorites.html'), 'utf8');
assert.match(favoritesHtml, /class="favorites-title-icon"[^>]*>[\s\S]*?<svg/, 'favorites drawer title uses its own bookmark icon');
assert.doesNotMatch(favoritesHtml, /quick-access-title-bubble/, 'favorites drawer title does not reuse the quick access icon');
assert.match(favoritesCss, /\.favorites-title-icon\s*\{[^}]*width:\s*14px/, 'favorites title icon has a compact dedicated size');
assert.match(favoritesCss, /#shell \.favorite-card:focus\s*\{[^}]*outline:none/, 'cards must override the browser blue focus ring');
assert.match(favoritesCss, /#shell \.favorite-card:focus-visible\s*\{[^}]*outline:1px solid var\(--brand\);[^}]*outline-offset:-2px/, 'keyboard focus must use an inset theme ring that cannot be clipped at the list top');

const elements = new Map();
function element(id) {
  assert.notEqual(id, 'refreshPersonalFavorites', 'removed refresh button must not be accessed');
  assert.notEqual(id, 'favoritesCount', 'removed count element must not be accessed');
  if (!elements.has(id)) elements.set(id, {
    open: false, hidden: true, value: '', disabled: false, textContent: '', innerHTML: '', dataset: {}, files: [],
    classList: {add() {}, remove() {}, contains: () => true},
    setAttribute(name, value) { this[name] = value; }, removeAttribute(name) { delete this[name]; },
    addEventListener(name, callback) { this[name === 'close' ? 'onclose' : name] = callback; },
    showModal() { this.open = true; }, close() { this.open = false; this.onclose?.(); }, showPopover() { this.popoverOpen = true; }, hidePopover() { this.popoverOpen = false; }, scrollIntoView() {}, click() {}, reset() {}, focus() {}, reportValidity: () => true, replaceChildren() { this.innerHTML = ''; },
    querySelector: () => ({scrollTop: 0}), querySelectorAll: () => []
  });
  return elements.get(id);
}
const requests = [];
const renderedMarkdown = [];
const openedPreviews = [];
const openedDownloads = [];
const previewCalls = [];
const {marked} = require('../../static/manager/vendor/marked-12.0.2.min.js');
const context = {
  document: {createTextNode: text => ({textContent: text}), createElement: tag => tag === 'a' ? {click() { openedDownloads.push(this.href); }} : ({innerHTML: '', querySelectorAll() {
    const body = this;
    return [...body.innerHTML.matchAll(/<a href="([^"]*)">([\s\S]*?)<\/a>/g)].map(match => {
      const link = {textContent: match[2], getAttribute: () => match[1].replace(/&amp;/g, '&'), replaceWith(node) { body.innerHTML = body.innerHTML.replace(match[0], node.textContent); }};
      for (const key of ['href', 'target', 'rel']) Object.defineProperty(link, key, {set(value) { this['_' + key] = value; if (key === 'rel') body.innerHTML = body.innerHTML.replace(match[0], `<a href="${context.escapeHtml(this._href)}" target="${this._target}" rel="${value}">${match[2]}</a>`); }});
      return link;
    });
  }}), getElementById: element, body: {classList: {add() {}, remove() {}}}, addEventListener() {}},
  window: {ManagerFilePreview: {open: options => previewCalls.push(options), close() {}}, open: (...args) => openedPreviews.push(args)}, $: element, URL, URLSearchParams, setTimeout, clearTimeout,
  AbortController,
  FormData: class { constructor() { this.entries = []; } append(...args) { this.entries.push(args); } },
  escapeHtml: value => String(value ?? '').replace(/[&<>"']/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char])),
  api: (url, options) => new Promise((resolve, reject) => requests.push({url, options, resolve, reject})),
  renderManagerMarkdown: value => { renderedMarkdown.push(value); return marked.parse(context.escapeHtml(value), {gfm: true, breaks: true}); },
  copyManagerText: async () => {}, uiConfirm: async () => false
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../static/manager/personal-favorites/personal-favorites.js'), 'utf8'), context);
const tick = () => new Promise(resolve => setImmediate(resolve));

(async () => {
  element('agentStudioWorkbench').open = true;
  element('openPersonalFavorites').onclick();
  assert.equal(element('personalFavoritesPanel').popover, 'manual', 'favorites enter the top layer from work mode');
  assert.equal(element('personalFavoritesPanel').popoverOpen, true);
  element('closePersonalFavorites').onclick();
  assert.equal(element('personalFavoritesPanel').popoverOpen, false, 'closing the drawer leaves the top layer');
  requests.shift().resolve({items: [], total: 0, max_file_bytes: 1024});
  await tick();
  element('agentStudioWorkbench').open = false;
  element('personalFavoritesPanel').hidePopover();
  element('personalFavoritesPanel').removeAttribute('popover');
  delete element('personalFavoritesPanel').dataset.agentStudioWorkbenchPopover;

  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'a'.repeat(32), kind: 'link', title: '<img src=x onerror=alert(1)>', url: 'javascript:alert(1)', content: '<script>bad</script>', created_at: '2026-10-01T12:00:00'}], total: 1, max_file_bytes: 1024});
  await tick();
  assert.equal(element('favoritesStatus').hidden, true, 'successful automatic loads must leave no footer');
  assert.equal(element('favoritesMessage').textContent, '');
  assert.match(element('favoritesList').innerHTML, /&lt;img/);
  assert.match(element('favoritesList').innerHTML, /&lt;script&gt;/);
  assert.doesNotMatch(element('favoritesList').innerHTML, /href="javascript:/);

  // URLs inside existing notes must be clickable without changing the note type or executing markup.
  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'c'.repeat(32), kind: 'text', title: 'Mixed note', content: '普通备注\nhttp://www.example.com\n网址：https://example.com/path?a=1&b=2。 <script>bad</script> https://user:pass@example.com'}], total: 1});
  await tick();
  assert.match(element('favoritesList').innerHTML, /点击卡片编辑文本/);
  assert.doesNotMatch(element('favoritesList').innerHTML, /data-favorite-action="edit"/);
  assert.match(element('favoritesList').innerHTML, /href="http:\/\/www.example.com\/" target="_blank"/);
  assert.match(element('favoritesList').innerHTML, /href="https:\/\/example.com\/path\?a=1&amp;b=2/);
  assert.doesNotMatch(element('favoritesList').innerHTML, /href="https:\/\/user:/);
  assert.match(element('favoritesList').innerHTML, /&lt;script&gt;bad&lt;\/script&gt;/);
  assert.equal(renderedMarkdown.at(-1).includes('普通备注'), true);
  const card = {dataset: {favoriteId: 'c'.repeat(32)}};
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? card : selector === '[data-favorite-action]' ? {dataset: {favoriteAction: 'view'}} : null}});
  assert.equal(element('favoriteDetailDialog').open, true);
  assert.equal(element('favoritesForm').hidden, true, 'opening a card keeps the inline creation form closed');
  assert.equal(element('favoriteDetailEditor').hidden, false);
  assert.equal(element('favoriteDetailEditTitle').value, 'Mixed note');
  assert.equal(element('favoriteDetailEditContent').value, '普通备注\nhttp://www.example.com\n网址：https://example.com/path?a=1&b=2。 <script>bad</script> https://user:pass@example.com');
  element('favoriteDetailEditTitle').value = 'Updated note';
  element('favoriteDetailEditContent').value = 'https://example.com/new\n# Updated';
  const failedDetailSave = element('favoriteDetailEditor').onsubmit({preventDefault() {}});
  requests.shift().reject(new Error('save unavailable'));
  await failedDetailSave;
  assert.equal(element('favoriteDetailDialog').open, true);
  assert.equal(element('favoriteDetailEditContent').value, 'https://example.com/new\n# Updated');
  assert.equal(element('favoriteDetailMessage').textContent, 'save unavailable');
  const detailSaving = element('favoriteDetailEditor').onsubmit({preventDefault() {}});
  const detailSaveRequest = requests.shift();
  assert.equal(detailSaveRequest.options.method, 'PUT');
  assert.deepEqual(JSON.parse(detailSaveRequest.options.body), {title: 'Updated note', kind: 'link', url: 'https://example.com/new', content: '# Updated'});
  detailSaveRequest.resolve({item: {id: 'c'.repeat(32), kind: 'link', title: 'Updated note', url: 'https://example.com/new', content: '# Updated'}});
  await tick();
  requests.shift().resolve({items: [{id: 'c'.repeat(32), kind: 'link', title: 'Updated note', url: 'https://example.com/new', content: '# Updated'}], total: 1});
  await detailSaving;
  assert.equal(element('favoriteDetailDialog').open, false);
  assert.equal(element('favoriteDetailTitle').textContent, '编辑收藏');
  assert.equal(element('favoriteDetailEditor').hidden, false, 'save keeps the form visible during dialog exit');
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? card : selector === '[data-favorite-action]' ? {dataset: {favoriteAction: 'view'}} : null}});
  element('closeFavoriteDetail').onclick();
  assert.equal(element('favoriteDetailDialog').open, false);
  assert.equal(element('favoriteDetailEditor').hidden, false, 'close keeps the form visible during dialog exit');

  element('openPersonalFavorites').onclick();
  const markdown = '# 标题\n\n**加粗**\n\n- 列表\n\n`代码`';
  requests.shift().resolve({items: [{id: 'c'.repeat(32), kind: 'text', title: 'Markdown', content: markdown}], total: 1});
  await tick();
  assert.match(element('favoritesList').innerHTML, /<h1>标题<\/h1>/);
  assert.match(element('favoritesList').innerHTML, /<strong>加粗<\/strong>/);
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? card : null}});
  assert.equal(element('favoriteDetailEditor').hidden, false);
  assert.equal(element('favoriteDetailEditContent').value, markdown);
  element('closeFavoriteDetail').onclick();

  // Uploaded files continue to use the file preview.
  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'f'.repeat(32), kind: 'file', title: 'Uploaded file', filename: 'note.txt', size_bytes: 12}], total: 1});
  await tick();
  assert.doesNotMatch(element('favoritesList').innerHTML, /data-favorite-action="edit"/);
  assert.match(element('favoritesList').innerHTML, /下载文件/);
  const fileCard = {dataset: {favoriteId: 'f'.repeat(32)}};
  assert.match(element('favoritesList').innerHTML, /data-favorite-action="pin" aria-pressed="false"><svg[\s\S]*?<span>置顶卡片<\/span><\/button>\s*<button[^>]*data-favorite-action="delete"/);
  const pinButton = {dataset: {favoriteAction: 'pin'}, disabled: false};
  const pinClick = () => element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? fileCard : selector === '[data-favorite-action]' ? pinButton : null}});
  const pinning = pinClick();
  const pinRequest = requests.shift();
  assert.equal(pinRequest.url.endsWith('/pin'), true);
  assert.equal(pinRequest.options.method, 'PUT');
  assert.deepEqual(JSON.parse(pinRequest.options.body), {pinned: true});
  assert.equal(pinButton.disabled, true);
  await pinClick();
  assert.equal(requests.length, 0);
  pinRequest.resolve({});
  await tick();
  requests.shift().resolve({items: [{id: 'f'.repeat(32), kind: 'file', title: 'Uploaded file', filename: 'note.txt', pinned: 1}], total: 1});
  await pinning;
  assert.match(element('favoritesList').innerHTML, /aria-pressed="true"><svg[\s\S]*?<span>取消置顶/);
  const unpinning = pinClick();
  const unpinRequest = requests.shift();
  assert.deepEqual(JSON.parse(unpinRequest.options.body), {pinned: false});
  unpinRequest.reject(new Error('pin unavailable'));
  await unpinning;
  assert.equal(pinButton.disabled, false);
  assert.equal(element('favoritesMessage').textContent, 'pin unavailable');
  assert.match(element('favoritesList').innerHTML, /aria-pressed="true"><svg[\s\S]*?<span>取消置顶/);
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? fileCard : null}});
  assert.equal(previewCalls.at(-1).previewUrl, '/jxai/apijson/manager/personal-favorites/' + 'f'.repeat(32) + '/preview');
  assert.equal(element('favoriteDetailDialog').open, false);

  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'f'.repeat(32), kind: 'file', filename: 'report.xlsx', title: 'Spreadsheet'}], total: 1});
  await tick();
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? fileCard : null}});
  assert.equal(previewCalls.at(-1).filename, 'report.xlsx');
  assert.equal(previewCalls.at(-1).downloadUrl.endsWith('/download'), true);
  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'f'.repeat(32), kind: 'file', filename: 'clip.mp4', title: 'Video'}], total: 1});
  await tick();
  const openCount = openedPreviews.length;
  await element('favoritesList').click({target: {closest: selector => selector === '[data-favorite-id]' ? fileCard : null}});
  assert.equal(openedPreviews.length, openCount);
  assert.equal(previewCalls.at(-1).filename, 'clip.mp4');

  // A response from the previous account must not repopulate the drawer.
  element('openPersonalFavorites').onclick();
  const oldRequest = requests.shift();
  context.window.resetPersonalFavorites();
  oldRequest.resolve({items: [{id: 'a'.repeat(32), kind: 'text', title: 'old account', content: 'private'}], total: 1});
  await tick();
  assert.equal(element('favoritesList').innerHTML, '');
  assert.equal(element('personalFavoritesPanel').hidden, true);

  element('openPersonalFavorites').onclick();
  requests.shift().resolve({items: [{id: 'b'.repeat(32), kind: 'text', title: 'new account', content: 'visible'}], total: 1});
  await tick();
  assert.match(element('favoritesList').innerHTML, /new account/);
  element('openPersonalFavorites').onclick();
  requests.shift().reject(new Error('database unavailable'));
  await tick();
  assert.doesNotMatch(element('favoritesList').innerHTML, /new account/);
  assert.equal(element('favoritesMessage').textContent, 'database unavailable');
  assert.equal(element('favoritesStatus').hidden, false, 'load failures must remain visible');

  // Failed saves retain entered text and re-enable the editor.
  element('addPersonalFavorite').onclick();
  assert.equal(element('favoritesCreateChoices').hidden, false);
  element('favoriteChooseText').onclick();
  element('favoriteTitle').value = 'draft';
  element('favoriteContent').value = 'keep this content';
  const saving = element('favoritesForm').onsubmit({preventDefault() {}});
  const saveRequest = requests.shift();
  assert.equal(saveRequest.options.method, 'POST');
  assert.equal(JSON.parse(saveRequest.options.body).content, 'keep this content');
  assert.equal(element('savePersonalFavorite').disabled, true);
  saveRequest.reject(new Error('save unavailable'));
  await saving;
  assert.equal(element('favoriteContent').value, 'keep this content');
  assert.equal(element('favoriteFormMessage').textContent, 'save unavailable');
  assert.equal(element('savePersonalFavorite').disabled, false);
  // Text entry detects links without a type selector; malformed links stay in the editor.
  element('favoriteChooseText').onclick();
  element('favoriteTitle').value = 'URL';
  element('favoriteContent').value = 'https://example.com/path\n系统备注';
  const linkSaving = element('favoritesForm').onsubmit({preventDefault() {}});
  const linkRequest = requests.shift();
  assert.deepEqual(JSON.parse(linkRequest.options.body), {title: 'URL', kind: 'link', url: 'https://example.com/path', content: '系统备注'});
  linkRequest.resolve({});
  await tick();
  requests.shift().resolve({items: [], total: 0, max_file_bytes: 1024});
  await linkSaving;
  element('favoriteChooseText').onclick();
  element('favoriteContent').value = 'https://user:pass@example.com';
  await element('favoritesForm').onsubmit({preventDefault() {}});
  assert.equal(requests.length, 0);
  assert.match(element('favoriteFormMessage').textContent, /有效/);

  // The real drop handler shares uploads with the picker, skips oversize files and reports partial failure.
  const dragEvent = {preventDefault() {}, dataTransfer: {types: ['Files'], files: [{name: 'big.txt', size: 2048}, {name: 'ok.txt', size: 12}, {name: 'bad.txt', size: 12}]}};
  element('favoritesDropZone').drop(dragEvent);
  assert.equal(element('favoritesAddCard').disabled, true);
  let upload = requests.shift();
  assert.equal(upload.options.uploadProgress.anchor, element('favoritesDropZone'));
  assert.match(upload.options.uploadProgress.label, /2\/3.*ok\.txt/);
  assert.equal(upload.url.endsWith('/upload'), true);
  assert.equal(upload.options.body.entries.find(entry => entry[0] === 'title')[1], 'ok.txt');
  element('favoritesDropZone').drop(dragEvent);
  assert.equal(requests.length, 0, 'a second drop while uploading must not duplicate requests');
  upload.resolve({});
  await tick();
  requests.shift().reject(new Error('upload unavailable'));
  await tick();
  requests.shift().resolve({items: [], total: 1, max_file_bytes: 1024});
  await tick();
  assert.match(element('favoritesMessage').textContent, /已上传1个/);
  assert.match(element('favoritesMessage').textContent, /big.txt/);
  assert.match(element('favoritesMessage').textContent, /upload unavailable/);
  assert.equal(element('favoritesAddCard').disabled, false);
  console.log('Personal favorites UI: escaping, account isolation, text/link detection, failed-save recovery and drop upload boundaries passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
