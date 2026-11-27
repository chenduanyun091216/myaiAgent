const assert = require('node:assert/strict');
const WiChatDrag = require('../../static/manager/wichat/wichat-drag.js');

let position = null;
let committed = 0;
const drag = WiChatDrag.create((left, top) => { position = { left, top }; }, () => { committed += 1; });
drag.begin(20, 30, 10, 10);
assert.equal(drag.move(45, 50, 300, 200, 40, 40), true);
assert.deepEqual(position, { left: 35, top: 30 });
assert.equal(drag.end(), true);
assert.equal(committed, 1);
assert.equal(drag.shouldOpen(), false, 'a drag-generated click must not open the chat window');
assert.equal(drag.shouldOpen(), true, 'a later deliberate click must open the chat window');

drag.begin(0, 0, 4, 7);
assert.equal(drag.move(2, 2, 300, 200, 40, 40), false, 'small pointer movement remains a click');
assert.equal(drag.end(), false);
assert.equal(drag.shouldOpen(), true);



const uiSource = require('node:fs').readFileSync('static/manager/wichat/wichat.js', 'utf8');
const shortcutSource = uiSource.slice(uiSource.indexOf('  const captureShortcutKey='), uiSource.indexOf('  function hideCaptureChrome('));
const store = new Map();
let modalOpen = false;
const shortcutApi = new Function('state', 'localStorage', 'document', `${shortcutSource}; return {captureShortcutKey,currentCaptureShortcut,shortcutFromEvent,matchesCaptureShortcut,canDispatchCaptureShortcut};`) (
  { user: { username: 'alice' } },
  { getItem: key => store.get(key) || null, setItem: (key,value) => store.set(key,value) },
  { querySelector: selector => { assert.match(selector, /wichat-dialog-backdrop/); assert.match(selector, /wichat-file-preview/); assert.match(selector, /wichat-capture-settings/); assert.match(selector, /screen-shot-scroll/); return modalOpen ? {hidden:false} : null; } },
);
assert.equal(shortcutApi.currentCaptureShortcut(), 'Ctrl+Alt+A', 'the per-user default shortcut is Ctrl+Alt+A');
assert.equal(shortcutApi.matchesCaptureShortcut({ key: 'a', ctrlKey: true, altKey: true, shiftKey: false, metaKey: false }), true);
assert.equal(shortcutApi.matchesCaptureShortcut({ key: 'a', ctrlKey: true, altKey: false, shiftKey: false, metaKey: false }), false);
const custom = shortcutApi.shortcutFromEvent({ key: 'f', ctrlKey: true, altKey: false, shiftKey: true, metaKey: false });
assert.equal(custom, 'Ctrl+Shift+F', 'the shortcut recorder canonicalizes custom combinations');
store.set(shortcutApi.captureShortcutKey(), custom);
assert.equal(shortcutApi.currentCaptureShortcut(), 'Ctrl+Shift+F');
assert.equal(shortcutApi.matchesCaptureShortcut({ key: 'F', ctrlKey: true, altKey: false, shiftKey: true, metaKey: false }), true, 'custom shortcut dispatch matches its saved modifiers');
assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:false,keyCode:70,target:{closest:()=>null}}),true);
assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:false,keyCode:70,target:{closest:()=>({})}}),false,'shortcuts do not fire inside inputs or editable controls');
assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:true,keyCode:70,target:{closest:()=>null}}),false,'shortcuts do not fire while an IME is composing');
assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:false,keyCode:229,target:{closest:()=>null}}),false,'IME keyCode 229 is ignored');
modalOpen = true;
for (const modalName of ['group dialog','forward dialog','attachment preview','capture settings','capture region overlay']) {
  assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:false,keyCode:70,target:{closest:()=>null,modalName}}),false,`capture shortcut is ignored while a ${modalName} is open, including when a button has focus`);
}
modalOpen = false;
assert.equal(shortcutApi.canDispatchCaptureShortcut({key:'F',ctrlKey:true,shiftKey:true,altKey:false,metaKey:false,isComposing:false,keyCode:70,target:{closest:()=>null}}),true,'the non-modal chat window does not block its global shortcut');
assert.notEqual(shortcutApi.captureShortcutKey(), 'wichat.capture.shortcut:bob', 'shortcut preference is user scoped');

const menuIndexSource=uiSource.match(/  function captureMenuFocusIndex\(key,currentIndex,itemCount\)\{[\s\S]*?\n  \}/)?.[0];
assert.ok(menuIndexSource, 'the screenshot menu exposes a deterministic keyboard focus order');
const menuFocusIndex=new Function(`${menuIndexSource};return captureMenuFocusIndex;`)();
assert.equal(menuFocusIndex('ArrowDown',0,2),1,'ArrowDown advances through menu items');
assert.equal(menuFocusIndex('ArrowDown',1,2),0,'ArrowDown wraps from the last menu item');
assert.equal(menuFocusIndex('ArrowUp',0,2),1,'ArrowUp wraps to the last menu item');
assert.equal(menuFocusIndex('ArrowUp',1,2),0,'ArrowUp moves to the previous menu item');
assert.equal(menuFocusIndex('Home',1,2),0,'Home focuses the first menu item');
assert.equal(menuFocusIndex('End',0,2),1,'End focuses the last menu item');
assert.equal(menuFocusIndex('Enter',0,2),-1,'activation keys keep their native button behavior');

let settingsFocused='';
const settingsItems=['shortcut','cancel','save'].map(name=>({name,hidden:false,focus(){settingsFocused=name;settingsDocument.activeElement=this;}}));
const settingsPanel={hidden:false,querySelectorAll:()=>settingsItems,contains:element=>settingsItems.includes(element)};
const settingsDocument={activeElement:settingsItems[0]};
const trapSource=uiSource.match(/  function trapCaptureSettingsFocus\(event\)\{[\s\S]*?\n  \}/)?.[0];
assert.ok(trapSource, 'the settings modal has a bounded Tab focus trap');
const trapFocus=new Function('$','document',`${trapSource};return trapCaptureSettingsFocus;`)(id=>id==='wichat-capture-settings'?settingsPanel:null,settingsDocument);
const tabEvent=(shiftKey=false)=>({key:'Tab',shiftKey,prevented:false,preventDefault(){this.prevented=true;}});
let tab=tabEvent(true);assert.equal(trapFocus(tab),true);assert.equal(tab.prevented,true);assert.equal(settingsFocused,'save','Shift+Tab from the first setting wraps to Save');
settingsDocument.activeElement=settingsItems[2];settingsFocused='';tab=tabEvent();assert.equal(trapFocus(tab),true);assert.equal(tab.prevented,true);assert.equal(settingsFocused,'shortcut','Tab from Save wraps to the shortcut input');
settingsPanel.hidden=true;tab=tabEvent(true);assert.equal(trapFocus(tab),false,'a closed settings panel does not intercept Tab');settingsPanel.hidden=false;
settingsDocument.activeElement={name:'background'};settingsFocused='';tab=tabEvent();assert.equal(trapFocus(tab),true);assert.equal(settingsFocused,'shortcut','focus moved outside a modal is recovered to its first control');

let returnedFocus='';const settingsTrigger={focus(){returnedFocus='settings-menu-item';}},settingsMenu={hidden:true},settingsMenuButton={attributes:{},setAttribute(name,value){this.attributes[name]=value;},focus(){returnedFocus='menu-button';}};
const focusItemSource=uiSource.match(/  function focusCaptureMenuItem\(menu,item\)\{[\s\S]*?\n  \}/)?.[0];
assert.ok(focusItemSource, 'menu items use a roving tab stop for accessible menu navigation');
const restoreSource=uiSource.match(/  function restoreCaptureSettingsFocus\(trigger,menu,button\)\{[\s\S]*?\n  \}/)?.[0];
assert.ok(restoreSource, 'settings close restores focus to its actual menu item trigger');
const restoreSettingsFocus=new Function(`${focusItemSource};${restoreSource};return restoreCaptureSettingsFocus;`)();
const otherMenuItem={tabIndex:-1,focus(){returnedFocus='hide-menu-item';}};
settingsMenu.querySelectorAll=()=>[otherMenuItem,settingsTrigger];settingsTrigger.tabIndex=-1;
restoreSettingsFocus(settingsTrigger,settingsMenu,settingsMenuButton);
assert.equal(settingsMenu.hidden,false,'the trigger menu reopens so the triggering item can receive focus');
assert.equal(settingsMenuButton.attributes['aria-expanded'],'true','the reopened menu exposes its expanded state');
assert.equal(returnedFocus,'settings-menu-item','settings close returns focus to the Settings menu item');
assert.equal(otherMenuItem.tabIndex,-1);assert.equal(settingsTrigger.tabIndex,0,'only the focused menu item participates in the Tab order');

const hiddenHelperSource = uiSource.match(/  function hideCaptureChrome\(hideWindow\)\{[\s\S]*?\n  \}/)?.[0];
assert.ok(hiddenHelperSource, 'one-shot hidden-window capture has a restoration helper');
const liveWindow = { hidden: false, style: { cssText: 'left:277px;top:16px' } };
const livePet = { hidden: false, style: { cssText: 'left:120px;top:300px' } };
let focused = 0, restoredScroll = null;
const hideChrome = new Function('$','document','scrollX','scrollY','scrollTo',`${hiddenHelperSource}; return hideCaptureChrome;`)(
  id => id === 'wichat-window' ? liveWindow : livePet,
  { activeElement: { focus: options => { assert.deepEqual(options, { preventScroll: true }); focused += 1; } } },
  17, 29, (x,y) => { restoredScroll = [x,y]; },
);
const restoreChrome = hideChrome(true);
assert.equal(liveWindow.hidden,true);assert.equal(livePet.hidden,true);
assert.match(liveWindow.style.cssText,/display:none!important/);assert.match(livePet.style.cssText,/display:none!important/);
restoreChrome();
assert.equal(liveWindow.hidden,false);assert.equal(livePet.hidden,false);
assert.equal(liveWindow.style.cssText,'left:277px;top:16px');assert.equal(livePet.style.cssText,'left:120px;top:300px');
assert.deepEqual(restoredScroll,[17,29]);assert.equal(focused,1);
const pendingGuardSource = uiSource.match(/  function pendingMatchesConversation\(pending, pendingConversationId, conversationId\)\{[^}]+\}/)?.[0];
assert.ok(pendingGuardSource, 'pending attachments have a conversation binding guard');
assert.match(uiSource, /state\.modelMode==='search'&&pending/, 'query mode retains its attachment restriction');
assert.match(uiSource, /attachment_id:attachmentId[\s\S]*attachment_message_id:attachmentId\?userSaved\.message_id/, 'direct LLM messages persist the attachment and identify its message for server parsing');
const pendingMatchesConversation = new Function(`${pendingGuardSource}; return pendingMatchesConversation;`)();
const ordinaryFile = {name:'notes.txt'};
const screenshotFile = {name:'screenshot.png'};
for (const pending of [ordinaryFile,screenshotFile]) {
  assert.equal(pendingMatchesConversation(pending,'conversation-A','conversation-A'),true);
  assert.equal(pendingMatchesConversation(pending,'conversation-A','conversation-B'),false,'neither a file nor screenshot can be sent to another conversation');
}
assert.match(uiSource, /function replacePendingFiles\(files,conversationId=state\.current\)[\s\S]*?state\.pendingConversationId=pending\?conversationId:''/);
assert.match(uiSource, /addPendingFiles\(\[new File\(\[blob\]/, 'screenshots enter the same conversation-bound pending path');
assert.match(uiSource, /wichat-file-input'\)\.onchange=.*?addPendingFiles\(Array\.from\(e\.target\.files\)\)/s, 'ordinary files enter the same conversation-bound pending path');
assert.match(uiSource, /function activateConversation\(id\)[\s\S]*?pendingByConversation\.get\(id\)/, 'switching conversations restores each conversation’s pending attachment');
assert.match(uiSource, /draftByConversation:new Map\(\)/, 'composer drafts use a per-conversation map');
const draftSwapSource=uiSource.match(/  function swapConversationDraft\(drafts,currentId,nextId,currentValue\)\{[^}]+\}/)?.[0];
assert.ok(draftSwapSource, 'plain-text drafts are saved per conversation');
const swapConversationDraft=new Function(`${draftSwapSource};return swapConversationDraft;`)();
const drafts=new Map();assert.equal(swapConversationDraft(drafts,'A','B','draft for A'),'');assert.equal(swapConversationDraft(drafts,'B','A','draft for B'),'draft for A');assert.equal(drafts.get('B'),'draft for B');
assert.match(uiSource, /const conversationId=state\.current,abao=isAbaoConversation\(conversationId\),input=\$\('wichat-input'\),draft=input\.value,text=draft\.trim\(\),pending=state\.pending,pendingConversationId=state\.pendingConversationId,replyId=state\.reply\?\.id\|\|null/);
assert.match(uiSource, /function beginScreenshotCapture\(\)\{if\(state\.captureInProgress\)return false;state\.captureInProgress=true;return true;\}/);
assert.match(uiSource, /closeCallback:release,\s*cancelCallback:release/, 'screenshot single-flight state is released after complete, cancel, or failure');
const captureGateSource=uiSource.match(/  function beginScreenshotCapture\(\)\{[^}]+\}[\s\S]*?function finishScreenshotCapture\(\)\{[^}]+\}/)?.[0];
assert.ok(captureGateSource, 'capture uses a single-flight gate');
const captureGate=new Function('state',`${captureGateSource};return {beginScreenshotCapture,finishScreenshotCapture};`)({captureInProgress:false});
assert.equal(captureGate.beginScreenshotCapture(),true);assert.equal(captureGate.beginScreenshotCapture(),false,'a second click or hotkey cannot start another large capture');captureGate.finishScreenshotCapture();assert.equal(captureGate.beginScreenshotCapture(),true,'the gate reopens after cancel/failure cleanup');captureGate.finishScreenshotCapture();
assert.match(uiSource, /form\.append\('conversation_id',conversationId\)/, 'file upload uses the send-start conversation snapshot');
assert.match(uiSource, /api\(`\/\$\{encodeURIComponent\(conversationId\)\}\/messages`/);
assert.match(uiSource, /if\(state\.sending\)return notify\('消息正在发送/);
console.log('PASS WiChat pending attachment conversation binding');
console.log('PASS WiChat screenshot shortcut and temporary chrome restoration');
