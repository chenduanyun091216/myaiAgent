const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const nodes = [], listeners = {}, clicks = [], opened = [], revoked = [];
const previewCss = fs.readFileSync('static/manager/shared/file-preview.css', 'utf8');
assert.match(previewCss, /\.manager-file-preview\[data-preview-type="image"\] \.manager-file-preview-body \{[^}]*overflow:hidden/, 'image previews hide container overflow');
assert.match(previewCss, /\.manager-file-preview-body > img \{[^}]*max-width:100%; max-height:100%/, 'images scale within the preview body');
class Node {
  constructor(tag) { this.tagName = tag; this.children = []; this.events = {}; this.dataset = {}; this.open = false; this.openCalls = 0; this.closeCalls = 0; this.isConnected = false; this.textContent = ''; const classes = new Set(); this.classList = {add: name => classes.add(name), remove: (...names) => names.forEach(name => classes.delete(name)), contains: name => classes.has(name)}; }
  append(...children) { for (const child of children) { child.isConnected = true; this.children.push(child); } }
  replaceChildren(...children) { this.children.forEach(child => { child.isConnected = false; }); this.children = []; this.append(...children); }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, callback) { this.events[name] = callback; }
  showModal() { this.open = true; this.openCalls++; }
  close() { this.open = false; this.closeCalls++; this.events.close?.(); }
  click() { clicks.push({href: this.href, download: this.download}); }
  remove() { this.isConnected = false; }
}
const document = {body: new Node('body'), createElement: tag => {const node = new Node(tag); nodes.push(node); return node;}, getElementById: id => nodes.find(node => node.id === id), addEventListener: (name, callback) => {listeners[name] = callback;}};
let objectId = 0;
const Url = URL; Url.createObjectURL = () => `blob:${++objectId}`; Url.revokeObjectURL = url => revoked.push(url);
const renders = [];
const context = {AbortController, fetch: async () => ({ok:true,json:async()=>({kind:'text',text:'preview',language:'plaintext'})}), document, location: {href: 'http://localhost/jxai/manager', origin: 'http://localhost'}, URL: Url, requestAnimationFrame: callback => callback(), setTimeout: callback => callback(), clearTimeout: () => {}, window: {open: (...args) => opened.push(args), managerNormalizeLanguage: value => ({py: 'python', sql: 'sql'}[value] || 'plaintext'), ManagerFileContent: {render: (...args) => renders.push(args), renderPreview: (...args) => renders.push(args)}}};
vm.runInNewContext(fs.readFileSync('static/manager/shared/file-preview.js', 'utf8'), context);
const api = context.window.ManagerFilePreview;
const options = name => ({filename: name, previewUrl: '/preview', downloadUrl: '/download'});
(async () => {
  await api.open(options('report.xlsx'));
  assert.equal(document.getElementById('managerFilePreview')?.open, true, 'Office must preview in the current page');
  const dialog = document.getElementById('managerFilePreview');
  const body = nodes.find(node => node.className === 'manager-file-preview-body');
  assert.equal(clicks.length, 0, 'preview never starts a download');
  const officeHint = document.getElementById('managerFilePreviewOfficeHint');
  assert.ok(officeHint.textContent.includes('仅提供简单文本预览'));
  assert.ok(officeHint.textContent.includes('WPS'));
  for (const extension of ['doc', 'docx', 'xls', 'xlsx', 'xlsm', 'ppt', 'pptx']) {
    await api.open(options(`report.${extension}`));
    assert.equal(officeHint.hidden, false, `${extension} shows the Office download hint`);
  }
  await api.open(options('note.md'));
  assert.equal(officeHint.hidden, true, 'other file types hide the Office hint');
  assert.equal(opened.length, 0, 'text preview must not open another tab');
  let pdfRequestUrl = '';
  context.fetch = async url => { pdfRequestUrl = url; return {ok:true, blob:async()=>new Blob(['%PDF-1.7 test'])}; };
  await api.open(options('broken.pdf'));
  assert.equal(opened.length, 0, 'PDF stays in the current page');
  assert.equal(document.getElementById('managerFilePreview')?.open, true, 'PDF opens the modal preview');
  assert.equal(new URL(pdfRequestUrl).pathname, '/download', 'PDF bytes come from the original file endpoint');
  assert.equal(new URL(pdfRequestUrl).searchParams.get('inline'), '1', 'the modal requests a browser-renderable PDF response');
  assert.equal(body.children[0].tagName, 'iframe', 'the modal uses the browser PDF renderer');
  api.open(options('clip.mp4'));
  assert.equal(dialog.open, true);
  assert.equal(body.children[0].tagName, 'video');
  assert.equal(body.children[0].controls, true);
  const oldVideo = body.children[0];
  api.open(options('photo.png'));
  dialog.events.close(); // A delayed close from the old dialog must not clear its replacement.
  assert.equal(body.children[0].tagName, 'img');
  oldVideo.onerror();
  assert.equal(body.children.length, 1, 'late errors from detached media are ignored');
  api.close();
  assert.equal(body.children.length, 0);
  assert.equal(api.kind('animation.HTM', 'application/octet-stream'), 'html');
  assert.equal(api.kind('animation', 'Text/HTML; charset=UTF-8'), 'html');
  const html = '<!doctype html><h1>动画</h1><script>requestAnimationFrame(() => {});</script>';
  const tab = {opener: context.window, document: {
    body: new Node('body'), head: new Node('head'),
    createElement: tag => ({...new Node(tag), setAttribute: Node.prototype.setAttribute, style: {}}),
  }};
  const openTab = context.window.open;
  context.window.open = (...args) => {
    assert.deepEqual(args, ['about:blank', '_blank']);
    return tab;
  };
  await api.openHtmlTab(() => {
    assert.equal(tab.opener, null, 'the new tab is opened and detached before loading attachment bytes');
    return Promise.resolve({blob: new Blob([html], {type: 'text/html'})});
  }, 'animation.html');
  assert.equal(dialog.open, false, 'HTML leaves the chat modal closed');
  assert.equal(tab.document.title, 'animation.html');
  const htmlFrame = tab.document.body.children[0];
  assert.equal(htmlFrame.tagName, 'iframe');
  assert.equal(htmlFrame.sandbox, 'allow-scripts');
  assert.match(htmlFrame.srcdoc, /^<!doctype html>.*Content-Security-Policy/);
  assert.ok(htmlFrame.srcdoc.endsWith(html.slice('<!doctype html>'.length)));
  await api.openHtmlTab(() => Promise.reject(new Error('文件已过期')), 'animation.html');
  assert.equal(tab.document.body.textContent, '文件已过期', 'attachment errors are reported in the tab');
  context.window.open = () => null;
  await assert.rejects(api.openHtmlTab(() => assert.fail('blocked tabs must not load data'), 'animation.html'), /浏览器阻止/);

  context.fetch = async () => ({ok: true, json: async () => ({kind: 'text', text: html, language: 'html'})});
  let htmlLoads = 0;
  const loadHtml = async () => { htmlLoads++; return {blob: new Blob([html])}; };
  await api.open({...options('animation.html'), loadHtml});
  const openFile = document.getElementById('managerFilePreviewOpen');
  const status = document.getElementById('managerFilePreviewActionStatus');
  assert.equal(openFile.hidden, false);
  assert.equal(htmlLoads, 0, 'source preview does not load the full file');
  await openFile.onclick();
  assert.match(status.textContent, /浏览器阻止/);
  assert.equal(htmlLoads, 0);
  context.window.open = () => tab;
  await openFile.onclick();
  assert.equal(htmlLoads, 1);
  assert.equal(status.textContent, '');
  assert.equal(dialog.open, true, 'opening the tab preserves the source preview');
  assert.equal(tab.document.body.children[0].sandbox, 'allow-scripts');
  await api.open({...options('note.md'), loadHtml});
  assert.equal(openFile.hidden, true);
  await api.open(options('chat.html'));
  assert.equal(openFile.hidden, true, 'other preview callers retain their existing controls');
  context.window.open = openTab;
  await api.openLocal({blob: new Blob(['def run():\n    return True'])}, options('script.py'));
  assert.equal(renders.at(-1)[1], 'def run():\n    return True');
  assert.equal(renders.at(-1)[2], 'python');
  const hugeBlob = new Blob(['x'.repeat(1024 * 1024)]);
  hugeBlob.text = () => {throw new Error('must not read the full local file');};
  await api.openLocal({blob: hugeBlob}, options('large.txt'));
  assert.equal(renders.at(-1)[1].length, 256 * 1024);
  assert.equal(renders.at(-1)[3], true, 'local byte truncation is visible even if line and character budgets differ');
  api.close();
  assert.ok(revoked.includes('blob:1'));
  let resolve;
  const loading = api.openCached(() => new Promise(done => {resolve = done;}), options('cached.txt'));
  api.open(options('latest.png'));
  resolve({blob: new Blob(['old'])}); await loading;
  assert.equal(body.children[0].tagName, 'img', 'an old cached response cannot overwrite a newer preview');
  api.close();
  const openCalls = dialog.openCalls, closeCalls = dialog.closeCalls;
  await api.openCached(() => Promise.resolve({blob: new Blob(['cached image'])}), options('cached.png'));
  assert.equal(dialog.openCalls - openCalls, 1, 'loading a cached preview keeps the same dialog open');
  assert.equal(dialog.closeCalls - closeCalls, 0, 'loading a cached preview does not close and reopen the dialog');
  assert.equal(body.children[0].tagName, 'img', 'cached image content replaces the loading state in place');
  const link = {href:'http://localhost/jxai/manager/files/abc/preview',dataset:{filename:'clip.webm'},title:'',textContent:'clip.webm',hasAttribute:()=>false};
  let prevented = false;
  listeners.click({target:{closest:()=>link},preventDefault(){prevented=true;}});
  assert.equal(prevented, true);
  assert.equal(body.children[0].tagName, 'video', 'existing smart chat preview links use the shared player');
  await api.openLocal({blob:new Blob(['xlsx']),previewData:{kind:'office',sections:[]}},options('cached.xlsx'));
  assert.equal(renders.at(-1)[1].kind,'office','cached Office uses the same structured renderer');
  assert.equal(dialog.dataset.pdfPreview,'false','switching away from PDF restores the normal preview layout');
  assert.equal(officeHint.hidden, false, 'cached Office also shows the hint');
  await api.openLocal({blob:new Blob(['%PDF-test'])},options('cached.pdf'));
  assert.equal(body.children[0].tagName,'iframe');
  assert.equal(dialog.dataset.pdfPreview,'true','PDF preview uses the dedicated no-outer-scroll layout');
  assert.equal(document.getElementById('managerFilePreviewDownload').href,body.children[0].src,'cached PDF download keeps a live object URL');
  await api.openLocal({blob:new Blob(['bad pdf'])},options('broken.pdf'));
  assert.equal(body.children[0].textContent,'不支持预览，请下载后用专业软件打开！');
  context.fetch = async () => ({ok:true,json:async()=>{throw new SyntaxError('internal parse detail');}});
  await api.open(options('broken.docx'));
  assert.equal(officeHint.hidden, false, 'Office hint remains visible if parsing fails');
  assert.equal(body.children[0].textContent,'不支持预览，请下载后用专业软件打开！');
  let oldSignal;
  context.fetch = (_url, options) => {oldSignal=options.signal;return new Promise(done=>{resolve=done;});};
  const oldRemote = api.open(options('old.docx'));
  api.open(options('new.png'));
  assert.equal(oldSignal.aborted, true, 'switching previews aborts the old network request');
  resolve({ok:true,json:async()=>({kind:'text',text:'stale'})}); await oldRemote;
  assert.equal(body.children[0].tagName,'img','old server response cannot overwrite a new preview');
  const closing = api.open(options('closing.txt'));
  api.close();
  assert.equal(oldSignal.aborted, true, 'closing aborts the active request');
  resolve({ok:true,json:async()=>({kind:'text',text:'closed'})}); await closing;
  assert.equal(clicks.length,0); assert.equal(opened.length,0);
  console.log('Shared file previews: Office modal, media switching, local cache, cancellation and delegated chat links passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
