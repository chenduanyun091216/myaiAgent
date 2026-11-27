const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const cacheStart = source.indexOf('  async function cacheAttachmentPreviewText(');
const cacheEnd = source.indexOf('  async function cacheAttachmentLocally(', cacheStart);
let previewRequests = 0, cachedPreview;
const cacheContext = {
  state:{user:{username:'alice'}},
  fetch:async()=>{previewRequests++;return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({kind:'text',text:'preview'})};},
  window:{ManagerFilePreview:{kind:(name,type)=>type?.startsWith('video/')?'video':name.endsWith('.pdf')?'pdf':name.endsWith('.html')?'html':name.endsWith('.xlsx')?'office':'text'},WiChatAttachments:{savePreviewData:async(...args)=>{cachedPreview=args;}}}
};
vm.runInNewContext(source.slice(cacheStart,cacheEnd)+'\nthis.cachePreview=cacheAttachmentPreviewText;',cacheContext);
const start = source.indexOf('  function openAttachmentPreview(');
const end = source.indexOf('  function closeAttachmentPreview(', start);
const opened = [], loads = [], cached = [];
let loader, htmlTabs = 0, warned = 0;
const context = {
  state: {user:{username:'alice'}},
  cacheAttachmentLocally: (...args) => cached.push(args),
  warnAttachmentCacheFailure: () => warned++,
  window: {ManagerFilePreview: {kind: name => name.endsWith('.html')?'html':name.endsWith('.xlsx')?'office':name.endsWith('.png')?'image':'video',open: options => opened.push(options),openCached: load => {loader = load;}, openHtmlTab: (load, filename) => {htmlTabs++; assert.equal(filename,'animation.html'); return load();}}, WiChatAttachments:{getOrFetch: async (...args) => {loads.push(args);return {blob:{},saved:true};}}}
};
vm.runInNewContext(source.slice(start,end)+'\nthis.openPreview=openAttachmentPreview;', context);
(async () => {
  await cacheContext.cachePreview('video-id','alice','movie.mp4','video/mp4');
  await cacheContext.cachePreview('pdf-id','alice','manual.pdf','application/pdf');
  await cacheContext.cachePreview('html-id','alice','animation.html','text/html');
  assert.equal(previewRequests,0,'video, PDF and HTML do not request JSON preview data');
  await cacheContext.cachePreview('sheet-id','alice','report.xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
  assert.equal(previewRequests,1,'structured Office previews are still cached locally');
  assert.equal(cachedPreview[1],'sheet-id');
  context.openPreview('video','movie.mp4','video/mp4',false);
  assert.equal(opened.at(-1).previewUrl, '/jxai/manager/files/video/preview');
  assert.equal(cached.length,1,'server preview still caches attachment bytes');
  context.openPreview('office','report.xlsx','',false);
  assert.equal(opened.at(-1).previewUrl, '/jxai/manager/files/office/preview');
  assert.equal(cached.length,2,'Office content uses authenticated server preview and local caching');
  await context.openPreview('html','animation.html','text/html');
  assert.equal(opened.length,2,'HTML does not open the shared preview modal');
  assert.equal(loader,undefined,'HTML does not open the local-cache modal');
  assert.deepEqual(loads.at(-1),['alice','html','animation.html','text/html',false]);
  await context.openPreview('expired-html','animation.html','text/html',true);
  assert.equal(htmlTabs,2,'both active and cached HTML open a separate tab');
  assert.deepEqual(loads.at(-1),['alice','expired-html','animation.html','text/html',true]);
  context.openPreview('expired','photo.png','image/png',true);
  await loader();
  assert.deepEqual(loads.at(-1),['alice','expired','photo.png','image/png',true],'expired previews request only the current account local copy');
  assert.equal(warned,0);
  console.log('WiChat shared preview integration: server entry, Office modal content and expired per-account cache passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
