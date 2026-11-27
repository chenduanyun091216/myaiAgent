const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor() { this.children = []; this.listeners = {}; this.classList = {add() {}, contains: () => true, toggle: (name, active) => { this[name] = active; }}; this.hidden = false; this.open = false; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  get childElementCount() { return this.children.length; }
  setAttribute() {} addEventListener(name, callback) { this.listeners[name] = callback; } focus() {} close() { if (!this.open) return; this.open = false; this.listeners.close?.(); } showModal() { this.open = true; this.opens = (this.opens || 0) + 1; }
  querySelectorAll() { return []; }
  getClientRects() { return [{}]; }
}
const ids = Object.fromEntries(['abaoInboxTrigger','abaoInbox','abaoInboxRows','abaoInboxBadge','abaoInboxOverview','abaoInboxStatus','abaoInboxReadAll','abaoInboxMore','abaoInboxClose','abaoInboxTicker','abaoInboxAnnouncementPager','abaoInboxAnnouncementPrev','abaoInboxAnnouncementNext','abaoInboxAnnouncementPage','view-dashboard-v2'].map(id => [id, new Element()]));
const store = new Map([['jxai-abao-inbox-seen:alice', JSON.stringify(['a:a'])]]);
let lastRead = null;
let data = {announcements: [{id:'a',title:'公告一',summary:'内容'}], messages: [], scheduler_alerts: [], announcement_unread:1,message_unread:0,next_offset:null};
const context = {document:{addEventListener(){},getElementById:id=>ids[id],createElement:()=>new Element(),createTextNode:text=>text}, window:{addEventListener(){},matchMedia:()=>({matches:false})}, localStorage:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v)}, fetch:async(url, options)=>({ok:true,json:async()=>{ if (url.endsWith('/read')) { lastRead = JSON.parse(options.body); const announcements=data.announcements.filter(row=>!lastRead.announcement_ids.includes(row.id)); data={...data,announcements,announcement_unread:announcements.length}; return {...data, announcement_results:lastRead.announcement_ids.map(id=>({id,success:true})), message_results:[]}; } return data; }}), AbortController, AbortSignal, setInterval:()=>1,clearInterval(){}, URL, location:{origin:'https://example.test'}, console};
vm.runInNewContext(fs.readFileSync('static/manager/wichat/abao-inbox.js','utf8'),context);
const flush = () => new Promise(resolve => setImmediate(resolve));
(async()=>{
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'initial unread announcement stays in the dashboard entry');
  assert.equal(ids.abaoInboxTrigger.hidden,false);
  assert.equal(ids.abaoInboxBadge.textContent,'1');
  assert.match(ids.abaoInboxTicker.textContent,/公告一/);
  data = {...data, announcements:[{id:'b',title:'公告二',summary:'内容'},...data.announcements],announcement_unread:2};
  context.window.refreshAbaoInbox(); await flush();
  assert.equal(ids.abaoInbox.open,false,'a new announcement only refreshes the entry');
  assert.equal(ids.abaoInboxBadge.textContent,'2');
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'unread announcements stay in the entry after reentry');
  ids.abaoInboxTrigger.onclick(); await flush();
  assert.equal(ids.abaoInbox.open,true,'clicking the dashboard entry opens the board');
  const groups = ids.abaoInboxRows.children;
  assert.equal(groups.length, 1, 'only the populated announcement section renders');
  assert.equal(groups[0].children.length, 2, 'only one announcement is displayed');
  assert.equal(ids.abaoInboxAnnouncementPage.textContent, '公告 1 / 2');
  assert.equal(ids.abaoInboxAnnouncementPrev.disabled, true);
  ids.abaoInboxAnnouncementNext.onclick();
  assert.equal(ids.abaoInboxAnnouncementPage.textContent, '公告 2 / 2');
  assert.equal(ids.abaoInboxAnnouncementNext.disabled, true);
  ids.abaoInboxAnnouncementPrev.onclick();
  assert.equal(ids.abaoInboxAnnouncementPage.textContent, '公告 1 / 2');
  ids.abaoInboxAnnouncementNext.onclick();
  ids.abaoInboxReadAll.onclick(); await flush();
  assert.deepEqual(lastRead.announcement_ids, ['a'], 'batch read only submits the displayed announcement');
  assert.equal(ids.abaoInbox.open, false, 'batch read closes even when other reminders remain');
  assert.equal(ids.abaoInboxTrigger.hidden, false, 'remaining unread reminders keep the entry visible');
  assert.equal(ids.abaoInboxAnnouncementPager.hidden, true, 'pager hides when only one announcement remains');
  assert.equal(ids.abaoInboxRows.children[0].children[1].children[0].children[0].textContent, '公告二');
  ids.abaoInboxTrigger.onclick(); await flush();
  let finishFade;
  ids.abaoInboxTrigger.animate = () => ({cancel() {}, finished: new Promise(resolve => { finishFade = resolve; })});
  ids.abaoInboxReadAll.onclick(); await flush();
  assert.deepEqual(lastRead.announcement_ids, ['b'], 'remaining announcement can be read separately');
  assert.equal(ids.abaoInbox.open, false, 'batch read also closes when all reminders are read');
  assert.equal(ids.abaoInboxTrigger.hidden, false, 'ticker stays visible during fade');
  assert.equal(typeof finishFade, 'function', 'fade starts when the dialog has closed');
  finishFade();
  await flush();
  assert.equal(ids.abaoInboxTrigger.hidden, true, 'ticker hides after fade');
  data = {...data, announcements:[], announcement_unread:0, messages:[{conversation_id:'c',title:'会话',unread:1,through_message_id:42}],message_unread:1};
  context.window.refreshAbaoInbox(); await flush();
  assert.equal(ids.abaoInbox.open,false,'an incoming message does not open the board');
  assert.equal(ids.abaoInboxTrigger.hidden, false, 'new unread items restore the dashboard entry');
  assert.equal(ids.abaoInboxRows.children.length, 1, 'empty sections are omitted');
  ids['view-dashboard-v2'].classList.contains = () => false;
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'initial WiChat messages do not open the board on another Manager view');
  data = {...data, messages:[{...data.messages[0],unread:2,through_message_id:43}],message_unread:2};
  context.window.refreshAbaoInbox(); await flush();
  assert.equal(ids.abaoInbox.open,false,'an incoming message does not open the dialog on another Manager view');
  assert.match(ids.abaoInboxTicker.textContent, /2条未读/);
  ids['view-dashboard-v2'].classList.contains = () => true;
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'initial WiChat messages stay in the dashboard entry');
  ids.abaoInboxTrigger.onclick(); await flush();
  assert.equal(ids.abaoInbox.open,true,'the entry still opens manually');
  ids.abaoInboxClose.onclick();
  context.window.refreshAbaoInbox(); await flush();
  assert.equal(ids.abaoInbox.open,false,'refreshing after closing keeps the board closed');
  assert.equal(ids.abaoInboxBadge.textContent,'2','closing preserves the unread count');
  data = {...data, messages:[], scheduler_alerts:[{conversation_id:'c',title:'调度失败',unread:1,through_message_id:44}], message_unread:1};
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'initial scheduler alerts stay in the dashboard entry');
  assert.equal(ids.abaoInboxTrigger.hidden,false);
  assert.match(ids.abaoInboxTicker.textContent,/调度失败/);
  data = {...data, scheduler_alerts:[], message_unread:0};
  context.window.initAbaoInbox({username:'alice'}); await flush();
  assert.equal(ids.abaoInbox.open,false,'initial load with no unread items stays closed');
  data = {...data, messages:[{conversation_id:'c',title:'会话',unread:1,through_message_id:44}],message_unread:1};
  context.window.refreshAbaoInbox(); await flush();
  assert.equal(ids.abaoInbox.open,false,'a message arriving after an empty initial load stays in the entry');
  data.messages[0].category = 'chat';
  context.window.refreshAbaoInbox(); await flush();
  const viewMessage = () => ids.abaoInboxRows.children[0].children[1].children[1].children[0];
  lastRead = null;
  context.window.openWiChatInboxMessage = async () => false;
  ids.abaoInboxTrigger.onclick(); await flush();
  await viewMessage().onclick();
  assert.equal(lastRead,null,'a message that could not be opened stays unread');
  let unreadRefreshes = 0;
  context.window.refreshWiChatInboxUnread = () => { unreadRefreshes++; };
  context.window.openWiChatInboxMessage = async (conversationId, messageId) => {
    assert.equal(conversationId,'c');
    assert.equal(messageId,44);
    data = {...data, messages:[{...data.messages[0],through_message_id:45}]};
    context.window.refreshAbaoInbox();
    return true;
  };
  ids.abaoInboxTrigger.onclick(); await flush();
  await viewMessage().onclick(); await flush();
  assert.deepEqual(lastRead?.conversations,[{conversation_id:'c',through_message_id:44,category:'chat'}],
    'viewing marks the opened boundary even when a newer message arrives during the jump');
  assert.equal(unreadRefreshes,1,'WiChat immediately reloads its unread badges');
  data = {...data, messages:[], message_unread:0, announcement_unread:2,
    announcements:[{id:'c',title:'公告三'}, {id:'d',title:'公告四'}]};
  ids.abaoInboxTrigger.onclick(); await flush();
  const dismissAnnouncement = () => ids.abaoInboxRows.children[0].children[1].children.at(-1).children.at(-1).onclick();
  await dismissAnnouncement();
  assert.equal(ids.abaoInbox.open, true, 'dismissing one reminder leaves the board open while unread reminders remain');
  await dismissAnnouncement();
  assert.equal(ids.abaoInbox.open, false, 'dismissing the last unread reminder closes the board');
  console.log('abao inbox UI tests passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
