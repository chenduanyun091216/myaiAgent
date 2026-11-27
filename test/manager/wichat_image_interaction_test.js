const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const script = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const listenerStart = script.indexOf("initListener($('wichat-window'),'contextmenu',");
assert.notEqual(listenerStart, -1, 'WiChat installs a context menu listener');
const listenerLine = script.slice(listenerStart, script.indexOf('\n', listenerStart));
const callback = listenerLine.slice(listenerLine.indexOf(',', listenerLine.indexOf("'contextmenu'")) + 1, listenerLine.lastIndexOf(');'));
const state = {messages:[{id:7, body:'text'}]};
const opened = [];
const handler = new Function('state', 'showMessageMenu', `return (${callback});`)(state, (...args) => {opened.push(args);});

function eventFor(imageTarget = false, messageTarget = false) {
  const article = {dataset:{messageId:'7'}};
  const bubble = {closest:selector => selector === '[data-message-id]' ? article : null};
  let prevented = false;
  return {
    event:{
      target:{closest:selector=>selector==='.wichat-message-image img'&&imageTarget?{}:selector==='.wichat-bubble,.chat-bubble'&&messageTarget?bubble:null},
      preventDefault(){prevented=true;}, clientX:10, clientY:20,
    },
    wasPrevented:()=>prevented,
  };
}

const image = eventFor(true, true);
handler(image.event);
assert.equal(image.wasPrevented(), true, 'right-clicking an inline image opens the WiChat menu');
assert.equal(opened.length, 1, 'right-clicking an inline image opens its message menu');
assert.equal(opened[0].length, 4, 'images use the same menu as other messages');
assert.doesNotMatch(script, /copy-image/, 'there is no separate image copy action');

const text = eventFor(false, true);
handler(text.event);
assert.equal(text.wasPrevented(), true, 'right-clicking message text suppresses the browser menu');
assert.equal(opened.length, 2, 'right-clicking message text opens the WiChat message menu');
assert.equal(opened[1].length, 4, 'text uses the same message menu');

(async()=>{
  const copyStart = script.indexOf('  const clipboardFileType=');
  const copyEnd = script.indexOf('  function canRecallMessage(', copyStart);
  const calls = [], queued = [], notices = [];
  const canvas = {width:0,height:0,getContext:()=>({drawImage:bitmap=>calls.push([bitmap.width,bitmap.height])}),toBlob:callback=>callback(new Blob(['png'],{type:'image/png'}))};
  let clipboard = [], bitmapClosed = false, paste, pasted;
  class ClipboardItemMock {
    constructor(data) { this.types=Object.keys(data); this.getType=async type=>data[type]; }
    static supports() { return true; }
  }
  const copyContext = {
    state:{current:'chat-1',user:{username:'alice'}},syncGeneration:0,
    window:{WiChatAttachments:{getOrFetch:async(...args)=>{
      calls.push(args);
      return {name:args[2],type:args[3],blob:new Blob(['payload'],{type:args[3]})};
    }}},
    navigator:{clipboard:{write:async items=>{clipboard=items;},read:async()=>clipboard}},
    ClipboardItem:ClipboardItemMock,Blob,File,
    isImageMedia:type=>type?.startsWith('image/'),
    copyManagerText:async text=>calls.push(text),
    addPendingFiles:files=>queued.push(...files),
    notify:message=>notices.push(message),
    createImageBitmap:async()=>({width:20,height:12,close(){bitmapClosed=true;}}),
    document:{createElement:tag=>{assert.equal(tag,'canvas');return canvas;}},
  };
  const attachments = fs.readFileSync('static/manager/chat/attachments.js', 'utf8');
  vm.runInNewContext(attachments+script.slice(copyStart,copyEnd)+'\nObject.assign(this,{copyMessage,pasteCopiedFile,clipboardFileMarker});',copyContext);
  const addFiles = copyContext.addPendingFiles;
  copyContext.bindFilePaste({},addFiles,(_target,_type,handler)=>{paste=handler;},event=>{
    pasted=copyContext.pasteCopiedFile(event);
  });
  await copyContext.copyMessage({kind:'text',body:'hello'});
  assert.equal(calls[0],'hello','the copy action still supports text');
  await copyContext.copyMessage({attachment_id:'file-7',attachment_name:'photo.jpg',attachment_type:'image/jpeg',attachment_expired:false});
  assert.deepEqual(calls[1],['alice','file-7','photo.jpg','image/jpeg',false]);
  assert.deepEqual(calls[2],[20,12]);
  assert.equal((await clipboard[0].getType('image/png')).type,'image/png');
  assert.equal(bitmapClosed,true);
  await copyContext.copyMessage({body:'caption',attachment_id:'file-8',attachment_name:'报告.pdf',attachment_type:'application/pdf',attachment_expired:true});
  assert.deepEqual(calls[3],['alice','file-8','报告.pdf','application/pdf',true]);
  assert.ok(!clipboard[0].types.includes('text/plain'),'the file is never replaced with a filename string');
  const event = {
    clipboardData:{
      getData:type=>type==='text/html'?copyContext.clipboardFileMarker:'',
      files:[new File(['payload'],'clipboard.vnd.wichat.file',{type:'web application/vnd.wichat.file'})],
    },
    defaultPrevented:false,
    preventDefault(){this.defaultPrevented=true;},
  };
  paste(event);
  await pasted;
  assert.equal(event.defaultPrevented,true);
  assert.equal(queued.length,1);
  assert.equal(queued[0].name,'报告.pdf');
  assert.equal(queued[0].type,'application/pdf');
  assert.equal(await queued[0].text(),'payload');
  assert.deepEqual(notices,[]);
  console.log('PASS WiChat unified copy and file paste');
})().catch(error=>{console.error(error);process.exitCode=1;});
