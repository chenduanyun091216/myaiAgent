(() => {
  const $ = id => document.getElementById(id);
  let initializationCleanup=null, initializationRetry=null, initializationAttempts=0;
  const diagnosticEvents=[];
  function diagnoseWiChat(phase,details={}){
    diagnosticEvents.push({time:Date.now(),phase,...details});
    if(diagnosticEvents.length>40)diagnosticEvents.shift();
  }
  window.getWiChatDiagnostics=()=>diagnosticEvents.map(event=>({...event}));
  function initListener(target,type,handler,options){
    if(!target)return;
    target.addEventListener(type,handler,options);
    initializationCleanup?.push(()=>target.removeEventListener(type,handler,options));
  }
  function initObserver(observer,target,options){
    initializationCleanup?.push(()=>observer.disconnect());
    observer.observe(target,options);
  }

  function syncWiChatPopoverOverlay(element){
    if(!element)return;
    element.setAttribute('popover','manual');
    const sync=()=>{
      if(element.hidden){try{element.hidePopover?.();}catch(_){}return;}
      try{if(!element.matches(':popover-open'))element.showPopover?.();}catch(_){}
    };
    if(typeof MutationObserver==='function')initObserver(new MutationObserver(sync),element,{attributes:true,attributeFilter:['hidden']});
    sync();
  }
  function syncWiChatPetLayer(){
    const pet=$('wichat-pet');
    if(!pet)return;
    pet.setAttribute('popover','manual');
    const sync=()=>{
      if(pet.hidden){try{pet.hidePopover?.();}catch(_){}return;}
      try{if(!pet.matches(':popover-open'))pet.showPopover?.();}catch(_){}
    };
    initObserver(new MutationObserver(sync),pet,{attributes:true,attributeFilter:['hidden']});
    sync();
  }
  function raiseWiChatPet(){
    const pet=$('wichat-pet');
    if(!pet||pet.hidden)return;
    try{
      if(pet.matches(':popover-open'))pet.hidePopover?.();
      pet.showPopover?.();
    }catch(_){}
  }
  function initWiChatPopoverOverlays(){
    ['wichat-dialog-backdrop','wichat-search-backdrop','wichat-file-preview','wichat-capture-settings','wichat-user-card'].forEach(id=>syncWiChatPopoverOverlay($(id)));
    const modal=$('modal');
    if(modal){
      modal.setAttribute('popover','manual');
      const sync=()=>{
        if(modal.classList.contains('hidden')){try{modal.hidePopover?.();}catch(_){}return;}
        try{if(!modal.matches(':popover-open'))modal.showPopover?.();}catch(_){}
      };
      initObserver(new MutationObserver(sync),modal,{attributes:true,attributeFilter:['class']});
      sync();
    }
  }
  let conversationDeleteAnimating=false;
  let messageDeleteAnimating=false;
  let pendingMessageReflowTops=null;
  let conversationLoadingTimer=null;
  const state = { user:null, contacts:[], conversations:[], current:'', selected:new Set(), selectionMode:false, reply:null, pending:null, pendingConversationId:'', pendingByConversation:new Map(), draftByConversation:new Map(), sending:false, sendingMessageId:null, llmStreaming:false, replyStatus:'', messageRefreshSequence:0, historyLoaded:false, conversationsLoaded:false, conversationsLoadError:false, captureInProgress:false, timer:null, searchTimer:null, searchSequence:0, currentSearchSequence:0, groupDrawerData:null, favorites:false, messages:[], hasOlder:false, loadingOlder:false, emojiCategory:'常用', mentionMembers:[], atOpen:false, atResults:[], atActive:0, atAtPos:-1, modelMode:false, modelModeIndex:0, dragging:false, initialized:false };
  const pendingPreviewUrls=[];
  let syncCursor=null,eventSource=null,eventReady=false,eventRetry=0,pollDelay=3000,listRetryDelay=1500,syncGeneration=0,pollGeneration=0,needsReconcile=false,syncSupported=true;
  const readPositions=new Map(),pendingReads=new Map(),sendAttempts=new Map(),forwardAttempts=new Map();
  let inlineAttachmentObserver=null,attachmentCacheWarningShown=false;
  let windowRestoreRect=null;
  const inlineAttachmentUrls=new Set();
  let composeHint='';
  let currentSearchPreviousFocus=null;
  const avatarGroups = [
    {name:'基础头像',items:Array.from({length:30},(_,i)=>`head_${String(i+1).padStart(2,'0')}`)},
    {name:'写实风格',items:[...Array.from({length:8},(_,i)=>`portrait_${String(i+1).padStart(2,'0')}`),...Array.from({length:16},(_,i)=>`realistic_${String(i+1).padStart(2,'0')}`)]},
    {name:'卡通风格',items:Array.from({length:16},(_,i)=>`cartoon_${String(i+1).padStart(2,'0')}`)},
  ];
  const emojiGroups = [
    {name:'常用',items:'😀 😃 😄 😁 😆 😅 😂 🙂 🙃 😉 😊 😍 🥰 😘 😎 🤔 😭 😡 👍 👎 👏 🙌 👋 🙏 ❤️ 💔 💯 ✨ 🎉 🔥 ✅ ⭐'},
    {name:'表情',items:'😀 😃 😄 😁 😆 😅 😂 🤣 🥲 ☺️ 😊 😇 🙂 🙃 😉 😌 😍 🥰 😘 😗 😙 😚 😋 😛 😜 🤪 😝 🤑 🤗 🤭 🤫 🤔 🤐 🤨 😐 😑 😶 😏 😒 🙄 😬 🤥 😌 😔 😪 🤤 😴 😷 🤒 🤕 🤢 🤮 🤧 🥵 🥶 🥴 😵 🤯 🤠 🥳 😎 🤓 🧐 😕 😟 🙁 ☹️ 😮 😯 😲 😳 🥺 😦 😧 😨 😰 😥 😢 😭 😱 😖 😣 😞 😓 😩 😫 🥱 😤 😠 😡 🤬 😈 👿 💀 ☠️ 💩 🤡 👻 👽 🤖'},
    {name:'人物',items:'👋 🤚 🖐️ ✋ 🖖 👌 🤌 🤏 ✌️ 🤞 🤟 🤘 🤙 👈 👉 👆 👇 ☝️ 👍 👎 ✊ 👊 🤛 🤜 👏 🙌 👐 🤲 🙏 ✍️ 💅 🤳 💪 🦾 🧑 👨 👩 🧒 👶 👵 👴 🧑‍💻 👩‍💻 👨‍💻 🧑‍🎓 👩‍🎓 👨‍🎓 🧑‍🏫 👩‍🏫 👨‍🏫'},
    {name:'动物',items:'🐶 🐱 🐭 🐹 🐰 🦊 🐻 🐼 🐨 🐯 🦁 🐮 🐷 🐸 🐵 🙈 🙉 🙊 🐔 🐧 🐦 🐤 🦆 🦅 🦉 🦇 🐺 🐗 🐴 🦄 🐝 🪱 🐛 🦋 🐌 🐞 🐜 🪰 🪲 🦟 🦗 🕷️ 🦂 🐢 🐍 🦎 🦖 🐙 🦑 🦐 🦀 🐡 🐠 🐟 🐬 🐳 🦈 🐊 🐅 🐆 🦓 🦍 🦧 🐘 🦛 🦏 🐪 🐫 🦒 🦘 🦬 🐄 🐎 🐖 🐑 🦙 🐐 🦌 🐕 🐈 🐓 🦃 🦚 🦜 🦢 🦩 🕊️ 🐇 🦝 🦨 🦦 🦥 🐁 🐀 🐿️ 🦔 🌵 🌲 🌳 🌴 🌱 🌿 ☘️ 🍀 🌷 🌹 🌻 🌼 🌸 🌺 🍁 🍂 🍃'},
    {name:'食物',items:'🍇 🍈 🍉 🍊 🍋 🍌 🍍 🥭 🍎 🍏 🍐 🍑 🍒 🍓 🫐 🥝 🍅 🫒 🥥 🥑 🍆 🥔 🥕 🌽 🌶️ 🫑 🥒 🥬 🥦 🧄 🧅 🍄 🥜 🌰 🍞 🥐 🥖 🫓 🥨 🥯 🥞 🧇 🧀 🍖 🍗 🥩 🥓 🍔 🍟 🍕 🌭 🥪 🌮 🌯 🫔 🥙 🧆 🥚 🍳 🥘 🍲 🥣 🥗 🍿 🧈 🧂 🥫 🍱 🍘 🍙 🍚 🍛 🍜 🍝 🍠 🍢 🍣 🍤 🍥 🥮 🍡 🥟 🥠 🥡 🍦 🍧 🍨 🍩 🍪 🎂 🍰 🧁 🥧 🍫 🍬 🍭 🍮 🍯 🍼 🥛 ☕ 🫖 🍵 🍶 🍺 🍻 🥂 🍷 🥃 🍸 🍹 🍾 🧋'},
    {name:'活动',items:'⚽ 🏀 🏈 ⚾ 🥎 🎾 🏐 🏉 🥏 🎱 🪀 🏓 🏸 🏒 🏑 🥍 🏏 🥅 ⛳ 🪁 🏹 🎣 🤿 🥊 🥋 🎽 🛹 🛼 🛷 ⛸️ 🥌 🎿 ⛷️ 🏂 🏋️ 🤼 🤸 ⛹️ 🤺 🤾 🏌️ 🏇 🧘 🏄 🏊 🤽 🚣 🧗 🚵 🚴 🏆 🥇 🥈 🥉 🏅 🎖️ 🏵️ 🎗️ 🎫 🎟️ 🎪 🤹 🎭 🩰 🎨 🎬 🎤 🎧 🎼 🎹 🥁 🎷 🎺 🎸 🪕 🎻 🎲 ♟️ 🎯 🎳 🎮 🕹️'},
    {name:'旅行',items:'🚗 🚕 🚙 🚌 🚎 🏎️ 🚓 🚑 🚒 🚐 🛻 🚚 🚛 🚜 🛵 🏍️ 🚲 🛴 🚏 🛣️ 🛤️ ⛽ 🚨 🚥 🚦 🚧 ⚓ 🛟 🚢 🛩️ ✈️ 🛫 🛬 🪂 💺 🚁 🚟 🚠 🚡 🚀 🛸 🌍 🌎 🌏 🌐 🗺️ 🧭 🏔️ ⛰️ 🌋 🗻 🏕️ 🏖️ 🏜️ 🏝️ 🏞️ 🏟️ 🏛️ 🏗️ 🧱 🏘️ 🏚️ 🏠 🏡 🏢 🏣 🏤 🏥 🏦 🏨 🏩 🏪 🏫 🏬 🏭 🏯 🏰 💒 🗼 🗽 ⛪ 🕌 🛕 🕍 ⛩️ 🕋 ⛲ ⛺ 🌁 🌃 🌄 🌅 🌆 🌇 🌉 🌌 🎠 🎡 🎢'},
    {name:'物品',items:'⌚ 📱 📲 💻 🖥️ 🖨️ ⌨️ 🖱️ 🖲️ 💽 💾 💿 📀 🧮 🎥 📷 📸 📹 🎞️ 📞 ☎️ 📟 📠 📺 📻 🎙️ ⏱️ ⏲️ ⏰ 🕰️ ⌛ ⏳ 📡 🔋 🪫 🔌 💡 🔦 🕯️ 🧯 🛢️ 💸 💵 💴 💶 💷 🪙 💰 💳 💎 ⚖️ 🪜 🧰 🔧 🔨 ⚒️ 🛠️ ⛏️ 🪚 🔩 ⚙️ 🪛 🔗 🧲 🧪 🧫 🧬 🔬 🔭 📚 📖 📝 ✏️ 🖊️ 🖋️ 🖌️ 🖍️ 📎 🔒 🔑 🗝️ 🔨 ⚒️'},
    {name:'符号',items:'❤️ 🧡 💛 💚 💙 💜 🖤 🤍 🤎 💔 ❣️ 💕 💞 💓 💗 💖 💘 💝 💟 ☮️ ✝️ ☪️ 🕉️ ☸️ ✡️ 🔯 🕎 ☯️ ☦️ 🛐 ⛎ ♈ ♉ ♊ ♋ ♌ ♍ ♎ ♏ ♐ ♑ ♒ ♓ 🆔 ⚛️ 🉑 ☢️ ☣️ 📴 📳 🈶 🈚 🈸 🈺 🈷️ ✴️ 🆚 💮 🉐 ㊙️ ㊗️ 🈴 🈵 🈹 🈲 🅰️ 🅱️ 🆎 🆑 🅾️ 🆘 ❌ ⭕ 🛑 ⛔ 📛 🚫 💯 💢 ♨️ 🚷 🚯 🚳 🚱 🔞 📵 🚭 ❗ ❕ ❓ ❔ ‼️ ⁉️ 🔅 🔆 🔱 ⚜️ 🔰 ♻️ ✅ 🈯 💹 ❇️ ✳️ ❎ 🌐 💠 Ⓜ️ 🌀 💤 🏧 🚾 ♿ 🚹 🚺 🚻 🚼 🚮 🎦 🔟 🔠 🔡 🔢 🔣 🔤 🅿️ 🆕 🆓 🆙 🆒 🆗 🔴 🟠 🟡 🟢 🔵 🟣 ⚫ ⚪ 🟤 🔺 🔻 🔸 🔹 🔶 🔷 🔳 🔲 ⭐ 🌟 ✨ ⚡ 🔥 💧 🌊'},
    {name:'旗帜',items:'🏳️ 🏴 🏁 🚩 🎌 🏳️‍🌈 🏳️‍⚧️ 🇨🇳 🇺🇸 🇬🇧 🇯🇵 🇰🇷 🇫🇷 🇩🇪 🇮🇹 🇪🇸 🇨🇦 🇦🇺 🇧🇷 🇮🇳 🇷🇺 🇸🇬 🇭🇰 🇲🇴 🇹🇼 🇳🇿 🇲🇽 🇿🇦 🇸🇪 🇳🇴 🇫🇮 🇩🇰 🇳🇱 🇨🇭 🇮🇪 🇵🇹 🇹🇷 🇦🇪 🇸🇦 🇹🇭 🇻🇳 🇮🇩 🇲🇾 🇵🇭'},
  ];
  const avatarPresets = new Set(avatarGroups.flatMap(group=>group.items));
  const avatarUrl = preset => `/myai/manager/assets/manager/wichat/avatars/${encodeURIComponent(avatarPresets.has(preset)||preset==='abao'?preset:'portrait_01')}.png?v=20261104-abao-avatar-01`;
  const defaultAvatarChar = user => {
    const name=String(user?.full_name||user?.username||'?').trim();
    const match=name.match(/./u);
    return match?match[0].toUpperCase():'?';
  };
  const defaultAvatarMarkup = (user, classes='wichat-avatar') => `<span class="${classes} wichat-avatar-default manager-user-avatar-default" aria-hidden="true"><span class="wichat-avatar-initial manager-user-avatar-initial">${esc(defaultAvatarChar(user))}</span></span>`;
  function avatarMarkup(user, className='wichat-avatar'){
    const classes=[...new Set(['wichat-avatar',...className.split(/\s+/).filter(Boolean)])].join(' ');
    if(user&&user.kind==='llm')return `<span class="${classes}"><img src="/myai/manager/assets/manager/chat/avatar-assistant.png?v=20261008-images-01" alt="AI助手" loading="lazy"></span>`;
    const preset=String(user?.avatar_preset||'');
    if((user?.username==='abao'||user?.sender==='abao')&&preset==='abao')return `<span class="${classes}"><img src="${avatarUrl('abao')}" alt="A宝" loading="lazy"></span>`;
    if(user?.avatar_mode==='custom'&&user?.avatar_file_id)return `<span class="${classes}"><img src="/myai/apijson/files/${encodeURIComponent(user.avatar_file_id)}/download?inline=true" alt="" loading="lazy"></span>`;
    if(user?.avatar_mode==='preset'&&avatarPresets.has(preset))return `<span class="${classes}"><img src="${avatarUrl(preset)}" alt="" loading="lazy"></span>`;
    return defaultAvatarMarkup(user,classes);
  }
  const api = async (path, options={}) => {
    const {timeoutMs=String(options.method||'GET').toUpperCase()==='GET'?15000:0,timeoutMessage,...requestOptions}=options;
    let requestPath=path;
    let preparedOptions=requestOptions;
    const parsed=new URL(`/myai/apijson/manager/wichat${path}`,location.origin);
    if(String(requestOptions.method||'GET').toUpperCase()==='GET'){
      const pathname=parsed.pathname;
      let targetPath='';
      if(/^\/myai\/apijson\/manager\/wichat\/(?:sync|contacts|forward-targets|search|conversations)$/.test(pathname)
        || /^\/myai\/apijson\/manager\/wichat\/users\/[^/]+\/profile$/.test(pathname)) targetPath=pathname;
      else if(/^\/myai\/apijson\/manager\/wichat\/[^/]+\/members$/.test(pathname)) targetPath=`${pathname}/query`;
      else if(/^\/myai\/apijson\/manager\/wichat\/[^/]+\/messages$/.test(pathname)) targetPath=`${pathname}/query`;
      else if(pathname==='/myai/apijson/manager/wichat/favorites') targetPath=`${pathname}/query`;
      if(targetPath){
        const payload={};
        for(const [key,value] of parsed.searchParams){if(Object.hasOwn(payload,key))payload[key]=[].concat(payload[key],value);else payload[key]=value;}
        requestPath=`${targetPath.replace('/myai/apijson/manager/wichat','')}`;
        preparedOptions={...requestOptions,method:'POST',headers:{'Content-Type':'application/json',...(requestOptions.headers||{})},body:JSON.stringify(payload)};
      }
    }
    const controller=timeoutMs?new AbortController():null;
    let timedOut=false,abortSignal,abortHandler;
    const requestStarted=Date.now();
    const requestKind=/^\/(sync|conversations)(?:\?|$)/.exec(path)?.[1]||(/\/messages(?:\?|$)/.test(path)?'messages':'other');
    const timer=controller?setTimeout(()=>{timedOut=true;controller.abort();},timeoutMs):null;
    try{
      const signal=controller?(requestOptions.signal?AbortSignal.any([controller.signal,requestOptions.signal]):controller.signal):requestOptions.signal;
      abortSignal=signal;
      const aborted=new Promise((_,reject)=>{
        abortHandler=()=>reject(Object.assign(new Error('请求已取消'),{name:'AbortError'}));
        if(signal?.aborted)abortHandler();else signal?.addEventListener('abort',abortHandler,{once:true});
      });
      const response = await Promise.race([fetch(requestPath.startsWith('/myai/apijson/manager/wichat')?requestPath:`/myai/apijson/manager/wichat${requestPath}`, {credentials:'same-origin', ...preparedOptions, signal}),aborted]);
      const data = await Promise.race([response.json().catch(error=>{if(signal?.aborted)throw error;return {};}),aborted]);
      if(signal?.aborted)throw Object.assign(new Error('请求已取消'),{name:'AbortError'});
      if (!response.ok) { if(response.status===403) window.showManagerPermissionToast?.(data.error || '无权执行该操作'); const error=new Error(data.error || 'WiChat请求失败');error.status=response.status;throw error; }
      if(requestKind!=='other')diagnoseWiChat('request',{kind:requestKind,status:response.status||200,durationMs:Date.now()-requestStarted});
      return data;
    }catch(error){if(requestKind!=='other')diagnoseWiChat('request-failed',{kind:requestKind,status:Number(error.status)||0,durationMs:Date.now()-requestStarted,timedOut});if(timedOut){const failure=new Error(timeoutMessage||(String(options.method||'GET').toUpperCase()==='GET'?'聊天记录加载超时，将自动重试':'消息保存超时，可在当前页面重试'));failure.wichatTimeout=true;throw failure;}throw error;}
    finally{if(timer)clearTimeout(timer);abortSignal?.removeEventListener('abort',abortHandler);}
  };
  async function readWiChatList(path,field,options,isCurrent,fast=false){
    for(let attempt=0;attempt<2;attempt++){
      if(!isCurrent())return null;
      let timedOut=false;
      try{
        const result=await api(path,{...options,timeoutMs:fast&&attempt===0?2500:15000});
        if(!isCurrent())return null;
        if(result?.success===false||!Array.isArray(result?.[field]))throw new Error(field==='messages'?'聊天记录响应无效，将自动重试':'会话列表响应无效，将自动重试');
        if(result[field].length||attempt===1)return result;
      }catch(error){
        if(!isCurrent())return null;
        if(attempt===1||(error.status>=400&&error.status<500)||document.hidden)throw error;
        timedOut=Boolean(error.wichatTimeout);
      }
      diagnoseWiChat('read-retry',{kind:field,reason:timedOut?'timeout':'empty-or-failed'});
      // Abort the first slow read before retrying; allow the retry more time on slow networks.
      if(!timedOut)await new Promise(resolve=>setTimeout(resolve,2500));
      if(document.hidden||!isCurrent())return null;
    }
  }
  let transfers, transferPromptOpen=false;
  const body = value => ({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
  const esc = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let toastTimer=null;
  const notify = message => {
    if (/无权|权限|仅.*(?:管理员|创建者|创建人)/.test(String(message)) && window.showManagerPermissionToast) { window.showManagerPermissionToast(message); return; }
    let toast=$('wichat-toast');
    if(!toast){toast=document.createElement('div');toast.id='wichat-toast';toast.setAttribute('role','status');toast.setAttribute('aria-live','polite');toast.hidden=true;document.body.append(toast);syncWiChatPopoverOverlay(toast);}
    clearTimeout(toastTimer);toast.textContent=String(message||'');toast.hidden=false;
    toastTimer=setTimeout(()=>{toast.hidden=true;},2600);
  };
  function showDialog(title, content, submitText='确认'){
    const backdrop=$('wichat-dialog-backdrop'),form=$('wichat-dialog'),previous=document.activeElement;
    $('wichat-dialog-title').textContent=title;$('wichat-dialog-content').innerHTML=content;const submit=form.querySelector('.wichat-dialog-submit'),icon=submit?.querySelector('svg');if(submit){submit.disabled=false;submit.textContent='';if(icon)submit.append(icon);submit.append(document.createTextNode(submitText));}backdrop.hidden=false;wireContactSearch(form);wireTargetSearch(form);
    form.querySelectorAll('input[name="mode"]').forEach(input=>input.addEventListener('change',()=>{const file=form.querySelector('[data-avatar-file]');if(file)file.hidden=input.value!=='custom';}));
    const first=form.querySelector('input:not([type=hidden]),select,button');first?.focus();
    return new Promise(resolve=>{
      let finished=false;
      const finish=value=>{if(finished)return;finished=true;backdrop.hidden=true;form.onsubmit=null;form.onkeydown=null;backdrop.onclick=null;form.querySelector('[data-dialog-close]').onclick=null;form.querySelector('[data-dialog-cancel]').onclick=null;previous?.focus?.();resolve(value);};
      form.onsubmit=event=>{event.preventDefault();resolveOnce();};
      const resolveOnce=()=>finish(form);
      form.onkeydown=event=>{
        if(event.key==='Escape'){event.preventDefault();finish(null);return;}
        if(event.key==='Tab'){
          const items=[...form.querySelectorAll('button:not([disabled]),input:not([disabled]),select:not([disabled])')].filter(item=>item.offsetParent!==null);
          if(event.shiftKey&&document.activeElement===items[0]){event.preventDefault();items.at(-1)?.focus();}
          else if(!event.shiftKey&&document.activeElement===items.at(-1)){event.preventDefault();items[0]?.focus();}
        }
      };
      backdrop.onclick=event=>{if(event.target===backdrop)finish(null);};
      form.querySelector('[data-dialog-close]').onclick=()=>finish(null);form.querySelector('[data-dialog-cancel]').onclick=()=>finish(null);
    });
  }
  async function ensureContacts(){if(!state.contacts.length)state.contacts=(await api('/contacts')).contacts||[];return state.contacts;}
  function contactOptions(name, multiple, excluded=[]){
    const rows=state.contacts.filter(contact=>!excluded.includes(contact.username));
    return `<input class="wichat-dialog-search" type="search" data-contact-search placeholder="搜索姓名或用户名" aria-label="搜索联系人"><div class="wichat-dialog-options" data-contact-options>${rows.map(c=>`<label class="wichat-dialog-option" data-contact-label="${esc(`${c.full_name||''} ${c.username}`.toLowerCase())}"><input type="${multiple?'checkbox':'radio'}" name="${name}" value="${esc(c.username)}">${avatarMarkup(c,'wichat-contact-avatar')}<span>${esc(managerUserDisplayName(c))}</span></label>`).join('')||'<div class="wichat-dialog-empty">没有其他已审批用户</div>'}${rows.length?'<div class="wichat-dialog-empty" data-contact-no-results role="status" hidden>没有匹配的联系人</div>':''}</div>`;
  }
  function wireContactSearch(form){
    const search=form.querySelector('[data-contact-search]');
    if(!search)return;
    const rows=[...form.querySelectorAll('[data-contact-label]')],empty=form.querySelector('[data-contact-no-results]');
    search.addEventListener('input',()=>{
      const value=search.value.trim().toLowerCase();
      rows.forEach(row=>{row.hidden=!row.dataset.contactLabel.includes(value);});
      if(empty)empty.hidden=rows.some(row=>!row.hidden);
    });
  }
  function wireTargetSearch(form){const search=form.querySelector('[data-target-search]');search?.addEventListener('input',()=>{const value=search.value.trim().toLowerCase();form.querySelectorAll('[data-target-label]').forEach(row=>{row.hidden=!row.dataset.targetLabel.includes(value);});});}
  function renderEmojiPicker(query=''){
    const picker=$('wichat-emoji-picker'),previous=picker.querySelector('.wichat-emoji-search'),restoreFocus=previous&&document.activeElement===previous,text=query.trim();
    const categories=text?[]:emojiGroups.map(group=>group.name);
    const items=text?emojiGroups.flatMap(group=>group.items.split(/\s+/)).filter((emoji,index,all)=>emoji.includes(text)&&all.indexOf(emoji)===index):emojiGroups.find(group=>group.name===state.emojiCategory)?.items.split(/\s+/)||[];
    picker.innerHTML=`<input type="search" class="wichat-emoji-search" aria-label="搜索表情" placeholder="搜索表情或粘贴emoji"><div class="wichat-emoji-categories">${categories.map(name=>`<button type="button" data-emoji-category="${esc(name)}" class="${name===state.emojiCategory?'active':''}">${esc(name)}</button>`).join('')}</div><div class="wichat-emoji-grid">${items.map(emoji=>`<button type="button" data-emoji="${esc(emoji)}" aria-label="插入表情${esc(emoji)}" title="${esc(emoji)}">${emoji}</button>`).join('')||'<span class="wichat-emoji-empty">没有匹配的表情</span>'}</div>`;
    const search=picker.querySelector('input');search.value=text;search.oninput=()=>renderEmojiPicker(search.value);if(restoreFocus){search.focus();search.setSelectionRange(text.length,text.length);}picker.querySelectorAll('[data-emoji-category]').forEach(button=>button.onclick=event=>{event.stopPropagation();state.emojiCategory=button.dataset.emojiCategory;renderEmojiPicker();});
  }
  function insertEmoji(emoji){const input=$('wichat-input'),start=input.selectionStart,end=input.selectionEnd;input.setRangeText(emoji,start,end,'end');input.focus();}
  function savedWindowPosition(){try{return JSON.parse(localStorage.getItem('wichat.window.position')||'null');}catch(_){return null;}}
  let manualPetPosition=null;
  let petLayoutObserver=null;
  function placePet(){
    const pet=$('wichat-pet');
    if(pet.classList.contains('is-docked'))return;
    const width=pet.offsetWidth||40,height=pet.offsetHeight||40;
    const topbar=document.querySelector('#shell')?.dataset.layout==='topbar';
    const sidebarElement=document.querySelector('#shell .sidebar');
    let sidebar=null;
    if(sidebarElement){
      let left=0,top=0;
      for(let element=sidebarElement;element;element=element.offsetParent){left+=element.offsetLeft;top+=element.offsetTop;}
      const height=sidebarElement.offsetHeight;
      sidebar={right:left+sidebarElement.offsetWidth,top,height,bottom:top+height};
    }
    const x=manualPetPosition?.x??(topbar?(innerWidth-width)/2:((sidebar?.right||0)-width/2));
    const y=manualPetPosition?.y??(topbar?(sidebar?sidebar.bottom-height/2:(innerHeight-height)/2):((sidebar?sidebar.top+sidebar.height/2:innerHeight/2)-height/2-16));
    pet.style.left=`${Math.max(0,Math.min(innerWidth-width,x))}px`;
    pet.style.top=`${Math.max(0,Math.min(innerHeight-height,y))}px`;
  }
  function placeWindow(){
    const win=$('wichat-window'),position=savedWindowPosition();
    const mobile=innerWidth<=700;
    let width=Math.min(980,innerWidth-24),height=Math.min(660,innerHeight-24);
    const oldDefault=position?.width===920&&position.height===620&&position.manualSize!==true;
    if(!mobile&&!oldDefault&&Number.isFinite(position?.width)&&Number.isFinite(position?.height)){
      const maxWidth=Math.max(0,innerWidth-16),maxHeight=Math.max(0,innerHeight-16);
      width=Math.max(Math.min(360,maxWidth),Math.min(maxWidth,position.width));height=Math.max(Math.min(240,maxHeight),Math.min(maxHeight,position.height));
      win.style.width=`${width}px`;win.style.height=`${height}px`;
    }else{win.style.width='';win.style.height='';}
    let left=mobile?6:(position?.manualPosition===true&&Number.isFinite(position.x)?position.x:(innerWidth-width)/2);
    let top=mobile?6:(position?.manualPosition===true&&Number.isFinite(position.y)?position.y:(innerHeight-height)/2);
    left=Math.max(0,Math.min(innerWidth-width,left));top=Math.max(0,Math.min(innerHeight-height,top));
    win.style.left=`${left}px`;win.style.top=`${top}px`;
  }
  function saveWindowGeometry(manualPosition=false,manualSize=false){
    const win=$('wichat-window');if(!win||win.hidden||innerWidth<=700||win.classList.contains('is-maximized')||win.classList.contains('is-window-flying'))return;
    const rect=win.getBoundingClientRect();if(!rect.width||!rect.height)return;
    const saved=savedWindowPosition();
    localStorage.setItem('wichat.window.position',JSON.stringify({x:rect.left,y:rect.top,width:rect.width,height:rect.height,manualPosition:manualPosition||saved?.manualPosition===true,manualSize:manualSize||saved?.manualSize===true}));
  }
  function clampWindow(){
    const win=$('wichat-window');if(!win||win.hidden)return;
    if(win.classList.contains('is-maximized'))return;
    if(innerWidth<=700){win.style.width='';win.style.height='';win.style.left='6px';win.style.top='6px';return;}
    const rect=win.getBoundingClientRect(),left=Math.max(0,Math.min(innerWidth-rect.width,rect.left)),top=Math.max(0,Math.min(innerHeight-rect.height,rect.top));
    win.style.left=`${left}px`;win.style.top=`${top}px`;
    saveWindowGeometry();
  }
  function toggleWindowMaximized(){
    const win=$('wichat-window');if(!win)return;
    const from=win.getBoundingClientRect();window.WiChatWindowMotion?.cancel();
    const button=$('wichat-maximize');
    if(win.classList.contains('is-maximized')){
      win.classList.remove('is-maximized');
      if(windowRestoreRect){win.style.left=`${windowRestoreRect.left}px`;win.style.top=`${windowRestoreRect.top}px`;win.style.width=`${windowRestoreRect.width}px`;win.style.height=`${windowRestoreRect.height}px`;}
      windowRestoreRect=null;button?.setAttribute('aria-label','最大化WiChat');button?.setAttribute('title','最大化WiChat');clampWindow();window.WiChatWindowMotion?.resize(from,syncCloseButtonPosition);return;
    }
    const rect=win.getBoundingClientRect();windowRestoreRect={left:rect.left,top:rect.top,width:rect.width,height:rect.height};
    win.classList.add('is-maximized');syncMaximizedBounds();button?.setAttribute('aria-label','还原WiChat');button?.setAttribute('title','还原WiChat');
    window.WiChatWindowMotion?.resize(from,syncCloseButtonPosition);
  }
  function syncMaximizedBounds(){
    const win=$('wichat-window');if(!win?.classList.contains('is-maximized'))return;
    const content=document.querySelector('#shell > .content'),reference=document.querySelector('#view-chat .chat-workspace');if(!content||!reference)return;
    const rect=content.getBoundingClientRect(),contentStyle=getComputedStyle(content),frame=getComputedStyle(reference),pixels=value=>Number.parseFloat(value)||0;
    const hasFloatingBase=pixels(contentStyle.getPropertyValue('--floating-base-padding'))>0;
    const left=hasFloatingBase?rect.left:Math.max(0,Math.min(innerWidth,rect.left+pixels(contentStyle.borderLeftWidth)+pixels(contentStyle.paddingLeft)));
    const top=hasFloatingBase?rect.top:Math.max(0,Math.min(innerHeight,rect.top+pixels(contentStyle.borderTopWidth)+pixels(contentStyle.paddingTop)));
    const right=hasFloatingBase?rect.right:Math.max(left,Math.min(innerWidth,rect.right-pixels(contentStyle.borderRightWidth)-pixels(contentStyle.paddingRight)));
    const bottom=hasFloatingBase?rect.bottom:Math.max(top,Math.min(innerHeight,rect.bottom-pixels(contentStyle.borderBottomWidth)-pixels(contentStyle.paddingBottom)+pixels(contentStyle.paddingTop)));
    if(right<=left||bottom<=top)return;
    win.style.setProperty('--wichat-max-left',`${left}px`);
    win.style.setProperty('--wichat-max-top',`${top}px`);
    win.style.setProperty('--wichat-max-width',`${right-left}px`);
    win.style.setProperty('--wichat-max-height',`${bottom-top}px`);
    win.style.setProperty('--wichat-max-border-width',frame.borderTopWidth);
    win.style.setProperty('--wichat-max-border-style',frame.borderTopStyle);
    win.style.setProperty('--wichat-max-border-color',frame.borderTopColor);
    win.style.setProperty('--wichat-max-radius',`${frame.borderTopLeftRadius} ${frame.borderTopRightRadius} ${frame.borderBottomRightRadius} ${frame.borderBottomLeftRadius}`);
    win.style.setProperty('--wichat-max-shadow',frame.boxShadow);
  }
  function syncPetVisibility(){const pet=$('wichat-pet'),win=$('wichat-window'),dock=!win.hidden&&innerWidth<=700;if(dock)pet.classList.add('is-docked');else{pet.classList.remove('is-docked');placePet();}}
  function syncCloseButtonPosition(){
    const win=$('wichat-window'),closeButton=$('wichat-window-close');
      if(win.hidden||win.classList.contains('is-window-flying')){closeButton.hidden=true;try{closeButton.hidePopover?.();}catch(_){}return;}
      const rect=win.getBoundingClientRect();
      closeButton.hidden=false;
      closeButton.style.left=`${rect.right-14}px`;
      closeButton.style.top=`${rect.top-6}px`;
      if(!closeButton.matches(':popover-open')){try{closeButton.showPopover?.();}catch(_){}}
  }
  function initDrag(){
    const pet=$('wichat-pet'),drag=window.WiChatDrag.create((left,top)=>{manualPetPosition={x:left,y:top};pet.style.left=`${left}px`;pet.style.top=`${top}px`;},()=>{});
    initListener(pet,'pointerdown',e=>{drag.begin(e.clientX,e.clientY,pet.offsetLeft,pet.offsetTop);pet.setPointerCapture(e.pointerId);});
    initListener(pet,'pointermove',e=>drag.move(e.clientX,e.clientY,innerWidth,innerHeight,pet.offsetWidth,pet.offsetHeight));
    initListener(pet,'pointerup',()=>drag.end());
    initListener(pet,'pointercancel',()=>drag.end());
    initListener(pet,'click',()=>{
      if(!drag.shouldOpen())return;
      if($('wichat-window').hidden||window.WiChatWindowMotion?.closing){
        window.WiChatWindowMotion?.bounceLauncher?.();
        openWindow();
      }else closeWindow();
    });
    const win=$('wichat-window'),head=win.querySelector('.wichat-main>header'),closeButton=$('wichat-window-close');
    initListener(closeButton,'click',closeWindow);
    initListener(head,'dblclick',e=>{if(!e.target.closest('button,a,input,textarea,select'))toggleWindowMaximized();});
    initListener($('wichat-minimize'),'click',closeWindow);
    initListener($('wichat-maximize'),'click',toggleWindowMaximized);
    const windowDrag=window.WiChatDrag.create((left,top)=>{win.style.left=`${left}px`;win.style.top=`${top}px`;syncCloseButtonPosition();},()=>saveWindowGeometry(true));
    const resizeHandle=win.querySelector('[data-window-resize]');let resizeStart=null;
    initListener(resizeHandle,'pointerdown',e=>{if(innerWidth<=700||win.classList.contains('is-maximized'))return;e.preventDefault();const rect=win.getBoundingClientRect();resizeStart={x:e.clientX,y:e.clientY,width:rect.width,height:rect.height};resizeHandle.setPointerCapture(e.pointerId);});
    initListener(resizeHandle,'pointermove',e=>{if(!resizeStart)return;const left=win.getBoundingClientRect().left,maxWidth=Math.max(0,innerWidth-left-8),maxHeight=Math.max(0,innerHeight-win.offsetTop-8);win.style.width=`${Math.max(Math.min(360,maxWidth),Math.min(maxWidth,resizeStart.width+e.clientX-resizeStart.x))}px`;win.style.height=`${Math.max(Math.min(240,maxHeight),Math.min(maxHeight,resizeStart.height+e.clientY-resizeStart.y))}px`;syncCloseButtonPosition();});
    const finishResize=()=>{if(!resizeStart)return;resizeStart=null;saveWindowGeometry(false,true);};
    initListener(resizeHandle,'pointerup',finishResize);initListener(resizeHandle,'pointercancel',finishResize);
    initListener(head,'pointerdown',e=>{if(e.target.closest('button,a,input,textarea,select')||innerWidth<=700)return;const rect=win.getBoundingClientRect();windowDrag.begin(e.clientX,e.clientY,rect.left,rect.top);head.setPointerCapture(e.pointerId);});
    initListener(head,'pointermove',e=>windowDrag.move(e.clientX,e.clientY,innerWidth,innerHeight,win.offsetWidth,win.offsetHeight));
    initListener(head,'pointerup',()=>windowDrag.end());initListener(head,'pointercancel',()=>windowDrag.end());
    const syncSidebarBounds=()=>{placePet();syncMaximizedBounds();};
    const sidebar=document.querySelector('#shell .sidebar');initListener(sidebar,'transitionend',syncSidebarBounds);
    if(sidebar&&typeof ResizeObserver==='function')initObserver(new ResizeObserver(syncSidebarBounds),sidebar);
    const chatWorkspace=document.querySelector('#view-chat .chat-workspace');
    if(chatWorkspace&&typeof ResizeObserver==='function')initObserver(new ResizeObserver(syncMaximizedBounds),chatWorkspace);
    const content=document.querySelector('#shell > .content');
    if(content&&typeof ResizeObserver==='function')initObserver(new ResizeObserver(syncMaximizedBounds),content);
    if(typeof ResizeObserver==='function')initObserver(new ResizeObserver(()=>{saveWindowGeometry();syncCloseButtonPosition();}),win);
    const shell=document.querySelector('#shell');
    if(shell&&typeof MutationObserver==='function')initObserver(new MutationObserver(syncMaximizedBounds),shell,{attributes:true,attributeFilter:['class','data-theme','data-layout']});
    initListener(window,'resize',syncMaximizedBounds);
    initListener(window,'scroll',()=>{
      if(win.hidden||!win.classList.contains('is-maximized'))return;
      syncMaximizedBounds();syncCloseButtonPosition();
    },{passive:true});
    initListener(window,'resize',()=>{placePet();clampWindow();syncPetVisibility();syncCloseButtonPosition();});
    initListener(window,'pointerup',()=>saveWindowGeometry());
  }
  function finishWiChatOpening(){
    syncCloseButtonPosition();
    const win=$('wichat-window');if(win.hidden)return;
    let rect=win.getBoundingClientRect();
    if(!rect.width||!rect.height){placeWindow();clampWindow();rect=win.getBoundingClientRect();}
    const style=getComputedStyle(win),body=win.querySelector('.wichat-body')?.getBoundingClientRect();
    diagnoseWiChat('window-visible',{width:Math.round(rect.width),height:Math.round(rect.height),bodyHeight:Math.round(body?.height||0),opacity:style.opacity,display:style.display,visibility:style.visibility});
  }
  function openWindow(loadMessages=true){ if(loadMessages)state.inboxPreview=false;const origin=$('wichat-pet').getBoundingClientRect(),from=window.WiChatWindowMotion?.snapshot();window.WiChatWindowMotion?.cancel();placeWindow();$('wichat-window').hidden=false;window.recordManagerActivity?.('wichat');try{$('wichat-window').showPopover?.();}catch(_){}raiseWiChatPet();window.raiseAgentStudioWorkbenchOverlayControls?.();window.raisePersonalFavoritesAboveWiChat?.();$('wichat-pet').setAttribute('aria-label','关闭WiChat');clampWindow();try{$('wichat-window-close').hidePopover?.()}catch(_){}$('wichat-window-close').hidden=true;syncPetVisibility();if(!state.conversationsLoaded&&!$('wichat-search').value.trim()){$('wichat-list').innerHTML='<div class="wichat-empty" role="status">正在加载会话…</div>';startPolling();}refresh(loadMessages,loadMessages);if(window.WiChatWindowMotion)window.WiChatWindowMotion.open(origin,from,finishWiChatOpening);else finishWiChatOpening();transfers?.refresh(); }
  function closeWindow(immediate=false){const finish=()=>{try{$('wichat-window').hidePopover?.();}catch(_){}try{$('wichat-window-close').hidePopover?.();}catch(_){}$('wichat-window').hidden=true;$('wichat-window-close').hidden=true;$('wichat-pet').setAttribute('aria-label','打开WiChat');window.restorePersonalFavoritesAfterWiChat?.();syncPetVisibility();transfers?.refresh();};if(immediate===true||!window.WiChatWindowMotion){window.WiChatWindowMotion?.cancel();finish();}else window.WiChatWindowMotion.close(finish);}
  const requestRefresh=WiChatSync.serial(async ({load,bottom,background})=>{
    if(!state.user)return false;
    const generation=syncGeneration,username=state.user.username;
    try{
      let changed=false;
      const initialList=!state.conversationsLoaded;
      if(initialList)changed=await refreshUnreadOnly(background);
      if(generation!==syncGeneration||username!==state.user?.username)return false;
      if(load&&!$('wichat-window').hidden&&!state.favorites){
        if(!state.current&&state.conversations.length)await selectConversation(state.conversations[0].id);
        else if(showingCurrentHistory()&&!state.historyLoaded)await loadMessagesForCurrent(bottom,background,false);
      }
      if(syncCursor===null&&syncSupported){
        try{const initial=await api('/sync?cursor=-1',{headers:{'X-Manager-Activity':'0'}});if(generation!==syncGeneration||username!==state.user?.username)return false;if(!/^\d+$/.test(String(initial.cursor??'')))throw new Error('WiChat同步响应无效');syncCursor=initial.cursor;startEvents();}
        catch(error){if([404,503].includes(error.status))syncSupported=false;else console.warn('WiChat sync bootstrap failed',error);}
      }
      if(background&&syncCursor!==null&&!state.llmStreaming){try{changed=await syncChanges();if(needsReconcile&&showingCurrentHistory()){await reconcileLoadedMessages();needsReconcile=false;}}catch(error){if([401,403].includes(error.status))throw error;if([404,503].includes(error.status)){syncCursor=null;syncSupported=false;stopEvents();}else console.warn('WiChat event sync failed; retrying with direct reads',error);if(showingCurrentHistory()){try{await reconcileLoadedMessages();needsReconcile=false;}catch(reconcileError){if([401,403].includes(reconcileError.status))throw reconcileError;needsReconcile=true;console.warn('WiChat old-message check failed; retrying later',reconcileError);}if(showingCurrentHistory())await loadIncrementalMessages(bottom,true);}changed=await refreshUnreadOnly(true);}}
      else{
        if(load&&showingCurrentHistory()){
          if(needsReconcile||!syncSupported){await reconcileLoadedMessages();needsReconcile=false;}
          if(showingCurrentHistory())await loadIncrementalMessages(bottom,background);
        }
        if(!initialList)changed=await refreshUnreadOnly(background);
      }
      if(generation!==syncGeneration||username!==state.user?.username)return false;
      if(!state.conversationsLoaded)changed=await refreshUnreadOnly(background)||changed;
      // A quiet event stream cannot recover a failed initial history request.
      if(load&&showingCurrentHistory()){
        if(!state.historyLoaded)await loadMessagesForCurrent(bottom,background,false);
        else if(background)await advanceRead(state.current,Number(state.messages.at(-1)?.id),true);
      }
      pollDelay=changed?3000:Math.min(30000,pollDelay*2);
      if(!state.current&&!state.favorites&&load&&!$('wichat-window').hidden&&state.conversations.length)await selectConversation(state.conversations[0].id);
      return true;
    }catch(error){
      if(generation!==syncGeneration||username!==state.user?.username)return false;
      pollDelay=Math.min(30000,pollDelay*2);
      if(!state.conversationsLoaded){
        listRetryDelay=Math.min(12000,Math.max(1500,listRetryDelay*2));
        if(!state.conversations.length&&!document.hidden){state.conversationsLoadError=true;if(!$('wichat-search').value.trim())renderConversations();}
      }
      diagnoseWiChat('refresh-failed',{status:Number(error.status)||0,errorType:error?.name||'Error'});
      console.warn('WiChat sync failed',error);
      return false;
    }
  });
  function refresh(loadMessages=false,forceBottom=false,background=false){
    return requestRefresh({load:loadMessages,bottom:forceBottom,background});
  }
  const reopenWiChatKey='jxai.wichat.reopenAfterReload';
  function manualRefresh(){
    if(!state.user)return;
    if(state.llmStreaming)return notify('请等待大模型回复完成后再刷新信息');
    if(state.sending)return notify('请等待消息发送完成后再刷新信息');
    diagnoseWiChat('manual-recovery');
    window.WiChatWindowMotion?.settle();
    syncGeneration++;syncCursor=null;syncSupported=true;needsReconcile=true;
    stopPolling();
    state.conversationsLoaded=false;state.historyLoaded=false;
    pollDelay=3000;listRetryDelay=1500;
    openWindow();
  }

  function consumeWiChatReopen(){
    try{
      const user=sessionStorage.getItem(reopenWiChatKey);
      if(user===null)return false;
      sessionStorage.removeItem(reopenWiChatKey);
      return user===JSON.stringify([state.user.id,state.user.username]);
    }catch(_){return false;}
  }
  async function syncChanges(){
    const generation=syncGeneration;
    let changed=false;
    for(;;){
      const result=await api(`/sync?cursor=${encodeURIComponent(syncCursor)}`,{headers:{'X-Manager-Activity':'0'}});
      if(generation!==syncGeneration||!state.user)return false;
      if(!/^\d+$/.test(String(result.cursor??''))||(!result.reset&&!Array.isArray(result.events)))throw new Error('WiChat同步响应无效');
      if(result.reset){
        needsReconcile=true;
        if(showingCurrentHistory()){
          await reconcileLoadedMessages();
          if(showingCurrentHistory())await loadIncrementalMessages();
          needsReconcile=false;
        }
        await refreshUnreadOnly(true);
        if(generation===syncGeneration)syncCursor=result.cursor;
        return true;
      }
      const events=result.events||[];
      if(events.length){
        if(state.llmStreaming)throw new Error('WiChat等待流式回答完成后同步');
        changed=true;
        const cid=state.current;
        const recalledIds=events.filter(event=>event.kind==='recall').flatMap(event=>event.message_ids||[]);
        if(recalledIds.length)clearRecalledMessageViews(new Set(recalledIds.map(Number)));
        if(events.some(event=>!['send','read'].includes(event.kind)))needsReconcile=true;
        if(showingCurrentHistory()){
          const relevant=events.filter(event=>!event.conversation_id||event.conversation_id===cid);
          if(needsReconcile||relevant.some(event=>!['send','read'].includes(event.kind))){await reconcileLoadedMessages();needsReconcile=false;}
          if(showingCurrentHistory()&&relevant.some(event=>event.kind!=='read'))await loadIncrementalMessages();
        }
        await refreshUnreadOnly(true);
        if(events.some(event=>['avatar','add_group_members','remove_group_member','account_deleted'].includes(event.kind))){state.contacts=[];if(state.current)await loadMembersForCurrent();}
      }
      if(generation!==syncGeneration)return false;
      if(state.llmStreaming)throw new Error('WiChat等待流式回答完成后同步');
      syncCursor=result.cursor;
      if(!result.has_more)return changed;
    }
  }
  function clearRecalledMessageViews(ids){
    if(ids.has(Number(state.reply?.id))){state.reply=null;$('wichat-replying').hidden=true;}
    for(const id of ids)state.selected.delete(id);
    const containsRecall=state.messages.some(message=>ids.has(Number(message.id)));
    if(containsRecall){closeMessageMenu();closeFileMenu();closeAttachmentPreview();}
    if(!$('wichat-search-backdrop')?.hidden)closeCurrentSearch();
    const favorites=$('wichat-dialog-content');
    if($('wichat-dialog')?.classList.contains('wichat-favorites-dialog')){
      favorites.querySelectorAll('[data-favorite-remove]').forEach(button=>{
        if(ids.has(Number(button.dataset.favoriteRemove)))button.closest('.wichat-favorite-item')?.remove();
      });
      favorites.onchange?.({target:favorites});
      if(!favorites.querySelector('.wichat-favorite-item'))favorites.innerHTML='<div class="wichat-dialog-empty">暂无收藏消息</div>';
    }
  }
  async function reconcileLoadedMessages(){
    const cid=state.current,username=state.user?.username,ids=state.messages.map(message=>message.id).filter(id=>Number(id)>0);
    for(let offset=0;offset<ids.length;offset+=100){
      const batch=ids.slice(offset,offset+100);
      let result;
      try{result=await api(`/${encodeURIComponent(cid)}/messages?mark_read=false&limit=100&ids=${batch.join(',')}`,{headers:{'X-Manager-Activity':'0'}});}
      catch(error){if(error.status===403){if(cid===state.current){state.messages=[];renderMessages([]);state.current='';}return;}throw error;}
      if(cid!==state.current||username!==state.user?.username)return;
      const recalled=new Set((result.messages||[]).filter(message=>message.recalled_at&&
        state.messages.some(previous=>previous.id===message.id&&!previous.recalled_at)).map(message=>Number(message.id)));
      if(recalled.size)clearRecalledMessageViews(recalled);
      state.messages=WiChatSync.merge(state.messages,result.messages||[],batch);
    }
    if(cid===state.current)renderMessages(state.messages);
  }
  function showingCurrentHistory(){
    return state.current&&!state.favorites&&!state.llmStreaming&&!document.hidden&&!$('wichat-window').hidden;
  }
  async function loadIncrementalMessages(forceBottom=false,background=true){
    const cid=state.current,generation=syncGeneration,sequence=state.messageRefreshSequence;
    let after=state.messages.reduce((last,message)=>Math.max(last,Number(message.id)||0),0);
    if(!after||!state.historyLoaded)return loadMessagesForCurrent(forceBottom,background,false);
    const incoming=[];
    for(;;){
      const result=await api(`/${encodeURIComponent(cid)}/messages?after=${after}&limit=100&mark_read=false`,{headers:{'X-Manager-Activity':'0'}});
      if(cid!==state.current||generation!==syncGeneration||sequence!==state.messageRefreshSequence||state.llmStreaming)return;
      if(!Array.isArray(result.messages))throw new Error('聊天记录响应无效，将自动重试');
      const messages=result.messages;
      if(messages.length){
        const lastId=Number(messages.at(-1).id);
        if(!Number.isSafeInteger(lastId)||lastId<=after)throw new Error('聊天增量位置无效，将自动重试');
        incoming.push(...messages);after=lastId;
      }
      if(!result.has_more||!messages.length)break;
    }
    if(incoming.length)state.messages=WiChatSync.merge(state.messages,incoming);
    if(incoming.length||forceBottom)renderMessages(state.messages,forceBottom);
    await advanceRead(cid,after,background);
  }
  async function advanceRead(cid,id,background){
    const box=$('wichat-messages');
    const firstUnread=Number(state.conversations.find(item=>item.id===cid)?.first_unread_id);
    const firstLoaded=Number(state.messages.find(message=>Number(message.id)>0)?.id);
    if(state.hasOlder&&firstUnread&&firstLoaded>firstUnread)return;
    if(!showingCurrentHistory()||state.inboxPreview||cid!==state.current||!Number.isSafeInteger(id)||id<=0||
      document.querySelector?.('dialog:modal')||!box.querySelector(`[data-message-id="${id}"]`)||
      box.scrollHeight-box.scrollTop-box.clientHeight>=48||(readPositions.get(cid)||0)>=id||(pendingReads.get(cid)?.id||0)>=id)return;
    const generation=syncGeneration,request={id};
    pendingReads.set(cid,request);
    try{
      await api(`/${encodeURIComponent(cid)}/read`,{...body({message_id:id}),timeoutMs:15000,timeoutMessage:'已读状态更新超时，将自动重试',headers:{'Content-Type':'application/json','X-Manager-Activity':background?'0':'1'}});
      if(generation===syncGeneration)readPositions.set(cid,Math.max(readPositions.get(cid)||0,id));
    }finally{if(pendingReads.get(cid)===request)pendingReads.delete(cid);}
  }
  function sameConversations(current,next){
    if(current.length!==next.length)return false;
    const fields=['id','kind','title','unread','first_unread_id','through_message_id','last_message','is_pinned','is_dissolved','is_retired_direct','is_abao'];
    return current.every((conversation,index)=>{
      const candidate=next[index];
      return fields.every(field=>conversation[field]===candidate[field])&&JSON.stringify(conversation.avatar_users||[])===JSON.stringify(candidate.avatar_users||[]);
    });
  }
  function renderConversations(){
    if(state.dragging||conversationDeleteAnimating)return;
    $('wichat-list').innerHTML=state.conversations.map(c=>{const unread=Number(c.unread||0)+(transfers?.unread(c.id)||0),people=(c.avatar_users||[]).filter(user=>c.kind==='group'||user.username!==state.user?.username),avatar=c.kind==='group'?`<span class="wichat-group-avatars" aria-label="${people.length}位成员">${people.slice(0,4).map(user=>avatarMarkup(user,'wichat-item-avatar')).join('')}</span>`:avatarMarkup(people[0]||c.avatar_users?.[0]||{},'wichat-item-avatar');return `<button class="wichat-item ${state.current===c.id?'active':''} ${c.is_pinned&&!c.is_abao?'is-pinned':''}" data-conversation="${esc(c.id)}" data-abao="${c.is_abao?'true':'false'}" draggable="${c.is_abao?'false':'true'}" title="${c.is_abao?'AI个人助手':c.is_pinned?'已置顶 · 可拖动排序':''}">${avatar}<span class="wichat-item-copy"><span class="wichat-item-title"><b>${esc(c.kind==='group'?c.title||'讨论组':String(people[0]?.full_name||'').trim()||people[0]?.username||c.title||'私聊')}${c.is_dissolved?' · 已解散':''}</b>${c.is_abao?'<span class="wichat-item-badge">AI个人助手</span>':''}</span><small>${esc(c.last_message||'尚无消息')}</small></span>${unread>0?`<em>${unread>99?'99+':unread}</em>`:''}</button>`;}).join('')||`<div class="wichat-empty">${state.conversationsLoadError?'会话列表加载失败，正在自动重试…':'暂无会话'}</div>`;
    syncConversationHeader();
  }
  function isAbaoConversation(id=state.current){return Boolean(state.conversations.find(conversation=>conversation.id===id)?.is_abao);}
  function syncConversationWritable(conversation){
    const readOnly=Boolean(conversation?.is_dissolved||conversation?.is_retired_direct),compose=$('.wichat-compose');
    $('wichat-readonly-notice').textContent=conversation?.is_retired_direct?'对方账号已注销，仅可查看历史聊天记录':'该讨论组已解散，仅支持查看历史聊天记录';
    compose?.classList.toggle('is-readonly',readOnly);$('wichat-readonly-notice').hidden=!readOnly;
    $('wichat-input').disabled=readOnly;
    compose?.querySelectorAll('.wichat-compose-field button').forEach(button=>button.disabled=readOnly);
    if(readOnly&&state.modelMode){state.modelMode=false;updateModelChip();}
  }
  function syncConversationHeader(){
    const active=state.conversations.find(c=>c.id===state.current);
    if(active){const peer=(active.avatar_users||[]).find(user=>user.username!==state.user?.username);$('wichat-conversation-title').textContent=`${active.kind==='group'?active.title||'讨论组':String(peer?.full_name||'').trim()||peer?.username||active.title||'聊天'}${active.is_dissolved?' · 已解散':''}`;}
    $('wichat-conversation-abao').hidden=!active?.is_abao;
    $('wichat-group-manage').hidden=active?.kind!=='group';syncConversationWritable(active);transfers?.refresh();
  }
  function syncActiveConversationItem(){
    const current=String(state.current);
    $('wichat-list').querySelectorAll('[data-conversation]').forEach(item=>item.classList.toggle('active',String(item.dataset.conversation)===current));
  }
  async function searchWiChat(query){
    const text=String(query||'').trim(),sequence=++state.searchSequence;
    if(!text){renderConversations();return;}
    $('wichat-list').innerHTML='<div class="wichat-search-loading">正在搜索…</div>';
    try{
      const result=await api(`/search?q=${encodeURIComponent(text)}`);
      if(sequence!==state.searchSequence||$('wichat-search').value.trim()!==text)return;
      const users=result.users||[],messages=result.messages||[];
      const userHtml=users.map(user=>`<button type="button" class="wichat-search-result" data-search-user="${esc(user.username)}">${avatarMarkup(user,'wichat-search-avatar')}<span><b>${esc(managerUserDisplayName(user))}</b><small>用户 · ${esc(user.username)}</small></span></button>`).join('');
      const messageHtml=messages.map(message=>`<button type="button" class="wichat-search-result message-hit" data-search-message="${esc(message.id)}" data-conversation-id="${esc(message.conversation_id)}"><span><b>${esc(message.conversation_title||'聊天')} · ${esc(managerUserDisplayName(message.sender,message.sender_name))}</b><small>${esc(message.body||message.attachment_name||'附件')} · ${esc(message.created_at||'')}</small></span></button>`).join('');
      $('wichat-list').innerHTML=`${users.length?'<div class="wichat-search-label">用户</div>'+userHtml:''}${messages.length?'<div class="wichat-search-label">聊天记录</div>'+messageHtml:''}${users.length||messages.length?'':'<div class="wichat-search-empty">没有匹配结果</div>'}`;
    }catch(error){if(sequence===state.searchSequence)$('wichat-list').innerHTML=`<div class="wichat-search-empty">${esc(error.message)}</div>`;}
  }
  function closeCurrentSearch(){const backdrop=$('wichat-search-backdrop');if(backdrop)backdrop.hidden=true;state.currentSearchSequence++;currentSearchPreviousFocus?.focus?.();currentSearchPreviousFocus=null;}
  async function searchCurrentConversation(){
    const conversationId=state.current;
    if(!conversationId||state.favorites)return notify('请先打开一个对话');
    const backdrop=$('wichat-search-backdrop'),input=$('wichat-current-search'),results=$('wichat-current-search-results');
    currentSearchPreviousFocus=document.activeElement;backdrop.hidden=false;input.value='';results.innerHTML='<p>输入关键词搜索当前对话</p>';input.focus();
    const run=async()=>{
      const query=input.value.trim(),sequence=++state.currentSearchSequence;
      if(!query){results.innerHTML='<p>输入关键词搜索当前对话</p>';return;}
      results.innerHTML='<p>正在搜索…</p>';
      try{
        const data=await api(`/search?q=${encodeURIComponent(query)}&conversation_id=${encodeURIComponent(conversationId)}`);
        if(sequence!==state.currentSearchSequence||backdrop.hidden||state.current!==conversationId||input.value.trim()!==query)return;
        const messages=data.messages||[];
        results.innerHTML=messages.map(message=>`<button type="button" class="wichat-search-result message-hit" data-current-search-message="${esc(message.id)}"><span><b>${esc(managerUserDisplayName(message.sender,message.sender_name))}</b><small>${esc(message.body||message.attachment_name||'附件')} · ${esc(message.created_at||'')}</small></span></button>`).join('')||'<p>没有匹配的聊天记录</p>';
      }catch(error){if(sequence===state.currentSearchSequence&&input.value.trim()===query)results.innerHTML=`<p>${esc(error.message)}</p>`;}
    };
    let timer=null;input.oninput=()=>{clearTimeout(timer);timer=setTimeout(run,180);};
    await new Promise(resolve=>{
      const finish=messageId=>{input.oninput=null;clearTimeout(timer);closeCurrentSearch();resolve(messageId);};
      backdrop.onclick=event=>{if(event.target===backdrop||event.target.closest('[data-current-search-close]'))finish('');};
      results.onclick=event=>{const hit=event.target.closest('[data-current-search-message]');if(hit)finish(hit.dataset.currentSearchMessage);};
      backdrop.onkeydown=event=>{
        if(event.key==='Escape'){event.preventDefault();finish('');return;}
        if(event.key==='Tab'){
          const items=[...backdrop.querySelectorAll('button,input')].filter(item=>item.offsetParent!==null);
          if(event.shiftKey&&document.activeElement===items[0]){event.preventDefault();items.at(-1)?.focus();}
          else if(!event.shiftKey&&document.activeElement===items.at(-1)){event.preventDefault();items[0]?.focus();}
        }
      };
    }).then(messageId=>{if(messageId)openSearchMessage(conversationId,messageId);});
  }
  async function openSearchUser(username){
    if(state.sending)return notify('消息正在发送，请稍候再切换会话');
    try{const result=await api('/direct',body({username}));if(state.sending)return notify('消息正在发送，请稍候再切换会话');$('wichat-search').value='';state.searchSequence++;activateConversation(result.conversation_id);state.favorites=false;state.selectionMode=false;state.selected.clear();await refresh(true);}
    catch(error){notify(error.message);}
  }
  async function openSearchMessage(conversationId,messageId){
    if(state.sending)return notify('消息正在发送，请稍候再切换会话');
    const generation=syncGeneration;
    try{
      $('wichat-search').value='';state.searchSequence++;activateConversation(conversationId);state.favorites=false;state.selected.clear();state.selectionMode=false;state.reply=null;$('wichat-replying').hidden=true;renderConversations();
      state.inboxPreview=true;
      const sequence=++state.messageRefreshSequence;
      const conversation=state.conversations.find(item=>item.id===conversationId);$('wichat-conversation-title').textContent=conversation?.title||'聊天';$('wichat-group-manage').hidden=conversation?.kind!=='group';await loadMembersForCurrent();updateModelChip();
      if(generation!==syncGeneration||sequence!==state.messageRefreshSequence||state.current!==conversationId)return;
      const page=await api(`/${encodeURIComponent(conversationId)}/messages?before=${encodeURIComponent(Number(messageId)+1)}&limit=60&mark_read=false`);
      if(generation!==syncGeneration||sequence!==state.messageRefreshSequence||state.current!==conversationId)return;
      state.messages=page.messages||[];state.hasOlder=Boolean(page.has_more);state.historyLoaded=true;renderMessages(state.messages);await refreshUnreadOnly();
      if(generation!==syncGeneration||sequence!==state.messageRefreshSequence||state.current!==conversationId)return;
      const target=$('wichat-messages').querySelector(`[data-message-id="${CSS.escape(String(messageId))}"]`);
      if(!target){notify('未找到该消息，可能已被隐藏或不再可见');return false;}
      if(!showingCurrentHistory())return false;
      target.scrollIntoView({block:'center'});
      target.classList.add('wichat-message-highlight');
      setTimeout(()=>target.classList.remove('wichat-message-highlight'),2200);
      renderConversations();
      return true;
    }catch(error){notify(error.message);}
  }
  async function selectConversation(id){if(state.sending)return notify('消息正在发送，请稍候再切换会话');activateConversation(id);transfers?.markSeen(id);if(state.inboxPreview)state.messageRefreshSequence++;state.inboxPreview=false;state.favorites=false;state.selected.clear();state.selectionMode=false;state.reply=null;$('wichat-replying').hidden=true;const c=state.conversations.find(x=>x.id===id);if(!c)$('wichat-conversation-title').textContent='聊天';syncConversationHeader();syncActiveConversationItem();await loadIncrementalMessages(true,false);await refreshUnreadOnly();await loadMembersForCurrent();updateModelChip();}
  function renderGroupMembers(query=''){
    const data=state.groupDrawerData;if(!data)return;
    const term=query.trim().toLowerCase(),owner=data.created_by===state.user?.username;
    const members=(data.members||[]).slice().sort((a,b)=>Number(b.username===data.created_by)-Number(a.username===data.created_by)).filter(member=>`${member.full_name||''} ${member.username}`.toLowerCase().includes(term));
    $('wichat-group-member-count').textContent=String((data.members||[]).length);
    $('wichat-group-members').innerHTML=`${members.map(member=>{const displayName=String(member.full_name||'').trim()||member.username;return `<article class="wichat-group-member" data-group-member-chat="${esc(member.username)}" data-group-member-name="${esc(`${member.full_name||''} ${member.username}`.toLowerCase())}">${avatarMarkup(member,'wichat-group-member-avatar')}<span title="${esc(displayName)}">${esc(displayName)}</span>${owner&&!data.is_dissolved&&member.username!==state.user?.username&&member.username!=='abao'?`<button type="button" data-group-remove="${esc(member.username)}" aria-label="移除${esc(displayName)}">×</button>`:''}</article>`;}).join('')}${data.is_dissolved?'':'<button type="button" class="wichat-group-add" data-group-add aria-label="添加成员"><span>＋</span><small>添加</small></button>'}`;
  }
  async function openGroupMemberDirectChat(username){
    if(!username||username===state.user?.username)return;
    if(state.sending)return notify('消息正在发送，请稍候再切换会话');
    try{
      const result=await api('/direct',body({username}));
      if(state.sending)return notify('消息正在发送，请稍候再切换会话');
      state.favorites=false;state.selected.clear();state.selectionMode=false;state.reply=null;$('wichat-replying').hidden=true;
      activateConversation(result.conversation_id);await refresh(true);
    }catch(error){notify(error.message);}
  }
  async function openGroupDrawer(){
    const conversation=state.conversations.find(item=>item.id===state.current);
    if(!conversation||conversation.kind!=='group')return;
    $('wichat-group-drawer').hidden=false;$('wichat-group-drawer').classList.add('is-open');$('wichat-group-manage').setAttribute('aria-expanded','true');
    try{
      const data=await api(`/${encodeURIComponent(state.current)}/members`);
      if(state.current!==conversation.id||$('wichat-group-drawer').hidden)return;
      state.groupDrawerData=data;$('wichat-group-title').textContent=data.title||conversation.title||'讨论组';$('wichat-group-remark').value=data.remark||'';$('wichat-group-remark').disabled=Boolean(data.is_dissolved);document.querySelector('[data-group-remark-save]').disabled=Boolean(data.is_dissolved);const leaveButton=document.querySelector('[data-group-leave]');leaveButton.textContent=data.is_dissolved?'讨论组已解散':data.created_by===state.user?.username?'解散讨论组':'退出讨论组';leaveButton.disabled=Boolean(data.is_dissolved);renderGroupMembers($('wichat-group-member-search').value);
      await loadGroupAbaoSettings(conversation.id);
    }catch(error){notify(error.message);closeGroupDrawer();}
  }
  async function loadGroupAbaoSettings(cid) {
    const section = $('wichat-group-abao');
    if (!section) return;
    section.hidden = true;
    const path = `/${encodeURIComponent(cid)}/abao-settings`;
    try {
      const data = await api(path, body({}));
      if (state.current !== cid || $('wichat-group-drawer').hidden) return;
      section.hidden = false;
      const input = $('wichat-group-auto-abao');
      input.checked = data.settings.enabled;
      input.disabled = !data.can_manage;
      input.onchange = async () => {
        const active = input.checked;
        input.disabled = true;
        try {
          await api(path, body({settings: {enabled: active}}));
        } catch (error) {
          if (state.current === cid) input.checked = !active;
          notify(error.message);
        } finally {
          if (state.current === cid) input.disabled = false;
        }
      };
    } catch (error) {
      notify(error.message);
    }
  }
  function closeGroupDrawer(){const drawer=$('wichat-group-drawer');if(drawer){drawer.hidden=true;drawer.classList.remove('is-open');}$('wichat-group-manage')?.setAttribute('aria-expanded','false');state.groupDrawerData=null;}
  async function addGroupMember(){
    if(state.sending)return notify('消息正在发送，请稍候再管理会话');
    try{
      await ensureContacts();const existing=(state.groupDrawerData?.members||[]).map(member=>member.username);
      const form=await showDialog('添加讨论组成员',contactOptions('usernames',true,existing),'添加成员');if(!form)return;
      const usernames=new FormData(form).getAll('usernames');if(!usernames.length)return;
      await api(`/${encodeURIComponent(state.current)}/members`,body({usernames}));await refresh(true);await openGroupDrawer();
    }catch(error){notify(error.message);}
  }
  async function removeGroupMember(username){
    if(state.sending||state.groupDrawerData?.created_by!==state.user?.username)return notify('仅讨论组创建者可以移除成员');
    const member=state.groupDrawerData.members.find(item=>item.username===username);if(!member)return;
    const form=await showDialog('移除讨论组成员',`<p>确定将${esc(managerUserDisplayName(member))}移出讨论组吗？</p>`,'移除');if(!form)return;
    try{await api(`/${encodeURIComponent(state.current)}/members/${encodeURIComponent(username)}`,{method:'DELETE'});await refresh(true);await openGroupDrawer();}catch(error){notify(error.message);}
  }
  async function saveGroupRemark(){
    const input=$('wichat-group-remark');
    try{const result=await api(`/${encodeURIComponent(state.current)}/remark`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({remark:input.value})});input.value=result.remark||'';await refresh(true);notify('群聊备注已保存');}
    catch(error){notify(error.message);}
  }
  async function leaveGroup(){
    const owner=state.groupDrawerData?.created_by===state.user?.username;
    const cid=state.current;
    const message='解散后，所有成员都只能查看历史聊天记录，无法再发送消息。';
    const confirmed=owner
      ? await uiConfirm(message,{danger:true,okLabel:'确认解散'})
      : await showDialog('退出讨论组','<p>退出后将无法再查看该讨论组的消息。</p>','确认退出');
    if(!confirmed||state.current!==cid)return;
    try{const result=await api(`/${encodeURIComponent(state.current)}/members/${encodeURIComponent(state.user.username)}`,{method:'DELETE'});closeGroupDrawer();if(result.disbanded){await refresh(true);notify('讨论组已解散，现为只读历史记录');return;}activateConversation('');$('wichat-messages').innerHTML='<div class="wichat-empty">已退出讨论组</div>';await refresh(true);}
    catch(error){notify(error.message);}
  }
  function manageGroup(){openGroupDrawer();}
  function clearConversationLoading(){
    if(conversationLoadingTimer===null)return;
    clearTimeout(conversationLoadingTimer);conversationLoadingTimer=null;
  }
  async function loadMessagesForCurrent(forceBottom=false,background=false,updateUnread=true){
    if(!state.current)return;
    const cid=state.current,username=state.user?.username,generation=syncGeneration,sequence=++state.messageRefreshSequence;
    clearConversationLoading();
    if(!state.historyLoaded&&!state.messages.length){
      const messageBox=$('wichat-messages'),showLoading=()=>{conversationLoadingTimer=null;if(sequence===state.messageRefreshSequence&&cid===state.current&&username===state.user?.username&&!state.historyLoaded&&!state.llmStreaming)messageBox.innerHTML='<div class="wichat-empty" role="status">正在加载聊天记录…</div>';};
      // Keep the previous conversation visible while a fast local request resolves; only slow loads show the status.
      if(messageBox.querySelector('[data-message-id]'))conversationLoadingTimer=setTimeout(showLoading,180);else showLoading();
    }
    try{
      const result=await readWiChatList(`/${encodeURIComponent(cid)}/messages?limit=30&mark_read=false`,'messages',{headers:{'X-Manager-Activity':background?'0':'1'}},()=>sequence===state.messageRefreshSequence&&cid===state.current&&username===state.user?.username&&generation===syncGeneration&&!state.llmStreaming,!state.historyLoaded);
      if(!result)return;
      if(sequence!==state.messageRefreshSequence||cid!==state.current||username!==state.user?.username||state.llmStreaming)return;
      clearConversationLoading();
      if(!Array.isArray(result.messages))throw new Error('聊天记录响应无效，将自动重试');
      const incoming=result.messages,conversation=state.conversations.find(item=>item.id===cid);if(!incoming.length&&String(conversation?.last_message||'').trim())throw new Error('服务端暂未返回已有聊天记录，将自动重试');
      const firstLoad=!state.historyLoaded,messages=WiChatSync.latest(state.messages,incoming),hasOlder=state.messages.length>incoming.length?state.hasOlder:Boolean(result.has_more),changed=firstLoad||forceBottom||hasOlder!==state.hasOlder||!sameMessages(state.messages,messages);
      state.messages=messages;state.hasOlder=hasOlder;if(changed)renderMessages(state.messages,forceBottom,firstLoad);state.historyLoaded=true;
      if(incoming.length)await advanceRead(cid,Number(incoming.at(-1).id),background);
      if(updateUnread)await refreshUnreadOnly(background);
    }catch(error){if(sequence!==state.messageRefreshSequence||cid!==state.current||username!==state.user?.username||generation!==syncGeneration)return;if(sequence===state.messageRefreshSequence&&cid===state.current)clearConversationLoading();if(error.status===403&&cid===state.current){state.messages=[];state.current='';renderMessages([]);}else{if(sequence===state.messageRefreshSequence&&cid===state.current&&username===state.user?.username&&!state.historyLoaded&&!state.messages.length)$('wichat-messages').innerHTML='<div class="wichat-empty" role="status">聊天记录加载失败，将自动重试；也可重新点击会话</div>';throw error;}}
  }
  function sameMessages(current,next){
    if(current.length!==next.length)return false;
    const fields=['id','sender','full_name','avatar_mode','avatar_preset','avatar_file_id','kind','body','llm_answer','mine','loading','created_at','attachment_id','attachment_name','attachment_type','attachment_expired','attachment_retention_days','is_favorite'];
    return current.every((message,index)=>{
      const candidate=next[index];
      return fields.every(field=>message[field]===candidate[field])&&JSON.stringify(message.forward_meta||null)===JSON.stringify(candidate.forward_meta||null)&&JSON.stringify(message.reply_meta||null)===JSON.stringify(candidate.reply_meta||null)&&JSON.stringify(message.rag_references||[])===JSON.stringify(candidate.rag_references||[]);
    });
  }
  async function loadOlderMessages(){
    if(!state.current||state.favorites||!state.hasOlder||state.loadingOlder||!state.messages.length)return;
    state.loadingOlder=true;const cid=state.current,username=state.user?.username;
    try{const before=state.messages[0].id,result=await api(`/${encodeURIComponent(state.current)}/messages?before=${encodeURIComponent(before)}&limit=30&mark_read=false`);if(cid!==state.current||username!==state.user?.username)return;state.messages=WiChatSync.merge(state.messages,result.messages||[]);state.hasOlder=Boolean(result.has_more);state.loadingOlder=false;renderMessages(state.messages);}
    catch(error){notify(error.message);}
    finally{state.loadingOlder=false;}
  }
  function renderWiChatUnread(){
    const count=state.conversations.reduce((sum,item)=>sum+Number(item.unread||0),0)+(transfers?.unread()||0);
    $('wichat-unread').textContent=count>99?'99+':String(count);
    $('wichat-unread').hidden=!count;
  }
  async function refreshUnreadOnly(background=false){
    const username=state.user?.username,generation=syncGeneration;
    const options={headers:{'X-Manager-Activity':background?'0':'1'}};
    const result=await readWiChatList('/conversations','conversations',options,()=>username===state.user?.username&&generation===syncGeneration,!state.conversationsLoaded);
    if(!result)return false;
    const initialLoad=!state.conversationsLoaded,conversations=result.conversations,changed=!sameConversations(state.conversations,conversations),recovered=state.conversationsLoadError;
    if(changed){
      const before=state.conversations.filter(item=>item.unread>0),after=conversations.filter(item=>item.unread>0);
      const previous=new Map(before.map(item=>[item.id,item]));
      if(before.length!==after.length||after.some(item=>previous.get(item.id)?.unread!==item.unread||previous.get(item.id)?.through_message_id!==item.through_message_id))window.refreshAbaoInbox?.();
    }
    state.conversations=conversations;state.conversationsLoadError=false;listRetryDelay=1500;renderWiChatUnread();
    if((initialLoad||changed||recovered)&&!$('wichat-search').value.trim())renderConversations();
    state.conversationsLoaded=true;
    if(syncSupported&&syncCursor===null&&result.sync_cursor!=null){syncCursor=result.sync_cursor;startEvents();}
    return changed;
  }
  const attachmentShortRetentionBytes=128*1024*1024;
  const attachmentMaxBytes=256*1024*1024;
  const isImageMedia = mediaType => String(mediaType||'').toLowerCase().startsWith('image/');
  function fileBadge(name, mediaType){
    const extension=String(name||'').split('.').pop().toLowerCase();
    const badges={pdf:'PDF',doc:'DOC',docx:'DOC',xls:'XLS',xlsx:'XLS',ppt:'PPT',pptx:'PPT',zip:'ZIP',rar:'ZIP','7z':'ZIP',txt:'TXT',md:'TXT',csv:'CSV',png:'IMG',jpg:'IMG',jpeg:'IMG',gif:'IMG',webp:'IMG',svg:'IMG',mp4:'VID',mov:'VID',mp3:'AUD',wav:'AUD'};
    if(Object.prototype.hasOwnProperty.call(badges,extension))return badges[extension];
    const type=String(mediaType||'').toLowerCase();
    if(type.startsWith('image/'))return 'IMG';
    if(type.startsWith('video/'))return 'VID';
    if(type.startsWith('audio/'))return 'AUD';
    return extension?extension.slice(0,4).toUpperCase():'FILE';
  }
  function attachmentMarkup(message){
    if(!message.attachment_id)return '';
    const expired=Boolean(message.attachment_expired),fileId=esc(message.attachment_id),name=esc(message.attachment_name||'聊天附件'),type=esc(message.attachment_type||'');
    const expiredLabel=expired?'文件已过期':'点击预览';
    const retentionLabel=!expired&&message.attachment_retention_days===30?'服务器保留 30 天':'';
    if(isImageMedia(message.attachment_type))return `<button type="button" class="wichat-message-image" data-preview-attachment="${fileId}" data-file-name="${name}" data-file-type="${type}" data-attachment-expired="${expired?'1':'0'}" aria-label="${expired?'查看本机图片':'预览图片'} ${name}"><img data-inline-attachment="${fileId}" data-file-name="${name}" data-file-type="${type}" data-attachment-expired="${expired?'1':'0'}" alt="${name}" loading="lazy"></button>${retentionLabel?`<small>${retentionLabel}</small>`:''}`;
    return `<div class="wichat-file-card-wrap"><button type="button" class="wichat-file-card" data-preview-attachment="${fileId}" data-file-name="${name}" data-file-type="${type}" data-attachment-expired="${expired?'1':'0'}" aria-label="${expired?'查看本机附件':'预览附件'} ${name}" ${expired?'disabled':''}><span class="wichat-file-icon">${esc(fileBadge(message.attachment_name,message.attachment_type))}</span><span class="wichat-file-details"><b>${name}</b><small>${expired?expiredLabel:retentionLabel||`${type||'文件附件'} · 点击预览`}</small></span></button></div>`;
  }
  function releaseInlineAttachmentUrls(){
    inlineAttachmentObserver?.disconnect();inlineAttachmentObserver=null;
    inlineAttachmentUrls.forEach(url=>URL.revokeObjectURL(url));inlineAttachmentUrls.clear();
  }
  function warnAttachmentCacheFailure(){
    if(attachmentCacheWarningShown)return;
    attachmentCacheWarningShown=true;notify('浏览器未能保存附件到本机，文件过期后将无法查看');
  }
  async function loadInlineAttachment(image){
    const fileId=image.dataset.inlineAttachment,username=state.user?.username,expired=image.dataset.attachmentExpired==='1';
    if(!fileId||!username||!window.WiChatAttachments)return;
    try{
      const record=await window.WiChatAttachments.getOrFetch(username,fileId,image.dataset.fileName,image.dataset.fileType,expired);
      if(!image.isConnected)return;
      if(!record.saved)warnAttachmentCacheFailure();
      const messageBox=$('wichat-messages');
      image.addEventListener('load',()=>{
        const follow=messageBox.contains(image)&&messageBox.scrollHeight-messageBox.scrollTop-messageBox.clientHeight<48;
        image.classList.add('is-loaded');
        if(follow)messageBox.scrollTop=messageBox.scrollHeight;
      },{once:true});
      image.addEventListener('error',()=>{
        if(image.isConnected)image.outerHTML='<span class="wichat-expired-attachment">图片无法显示</span>';
      },{once:true});
      const url=URL.createObjectURL(record.blob);inlineAttachmentUrls.add(url);image.src=url;
    }catch(error){
      if(!image.isConnected)return;
      const button=image.closest('[data-preview-attachment]');
      if(error.code==='ATTACHMENT_EXPIRED'){
        button.disabled=true;button.innerHTML='<span class="wichat-expired-attachment">文件已过期</span>';
      }else{
        button.innerHTML=`<span class="wichat-expired-attachment">${esc(error.message||'附件读取失败')}</span>`;
      }
    }
  }
  function hydrateMessageAttachments(messageBox){
    releaseInlineAttachmentUrls();
    const images=[...messageBox.querySelectorAll('[data-inline-attachment]')];
    if(images.length){
      if(typeof IntersectionObserver==='function'){
        inlineAttachmentObserver=new IntersectionObserver(entries=>entries.forEach(entry=>{
          if(!entry.isIntersecting)return;
          inlineAttachmentObserver.unobserve(entry.target);loadInlineAttachment(entry.target);
        }),{root:messageBox,rootMargin:'160px'});
        images.forEach(image=>inlineAttachmentObserver.observe(image));
      }else images.forEach(loadInlineAttachment);
    }
    const expiredButtons=[...messageBox.querySelectorAll('.wichat-file-card[data-attachment-expired="1"]')];
    expiredButtons.forEach(button=>{
      const label=button.querySelector('.wichat-file-details small');
      if(label)label.textContent='文件已过期';
      const username=state.user?.username,fileId=button.dataset.previewAttachment;
      if(!username||!window.WiChatAttachments)return;
      window.WiChatAttachments.get(username,fileId).then(record=>{
        if(!button.isConnected)return;
        button.disabled=!record;
        if(record&&label)label.textContent='本机已保存 · 点击预览';
      }).catch(()=>{if(button.isConnected)button.disabled=true;});
    });
  }
  function animateSentMessage(messageBox,row,previousPositions,forceBottom=false){
    const bubble=row?.querySelector('.wichat-bubble'),win=$('wichat-window');
    if(!bubble||!win||typeof window==='undefined'||window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches||!row.animate)return;
    if(win.classList?.contains('is-window-flying'))window.WiChatWindowMotion?.settle();
    const animations=[],windowRect=win.getBoundingClientRect(),messageRect=messageBox.getBoundingClientRect(),rect=bubble.getBoundingClientRect();
    // Keep the flying copy outside the history scroller so its transform cannot change scrollHeight.
    const overlay=document.createElement('div'),flying=bubble.cloneNode(true);
    overlay.className=`${row.className} wichat-send-overlay`;overlay.setAttribute('aria-hidden','true');overlay.inert=true;
    const clipTop=Math.max(0,messageRect.top-windowRect.top-win.clientTop),clipBottom=Math.max(0,win.clientHeight-(messageRect.bottom-windowRect.top-win.clientTop));
    overlay.style.clipPath=`inset(${clipTop}px 0 ${clipBottom}px 0)`;
    Object.assign(flying.style,{position:'absolute',left:`${rect.left-windowRect.left-win.clientLeft}px`,top:`${rect.top-windowRect.top-win.clientTop}px`,maxWidth:'none',width:`${rect.width}px`,boxSizing:'border-box',margin:'0'});
    overlay.append(flying);win.append(overlay);bubble.style.visibility='hidden';
    const finish=()=>{clearTimeout(timer);overlay.remove();bubble.style.visibility='';animations.forEach(animation=>animation.cancel());if(messageBox.wichatSendCleanup===finish){messageBox.wichatSendCleanup=null;messageBox.wichatSendingId=null;const redraw=messageBox.wichatSendRender;messageBox.wichatSendRender=null;redraw?.();if(messageBox.wichatSendStickToBottom){messageBox.scrollTop=messageBox.scrollHeight;messageBox.wichatSendStickToBottom=false;}}};
    const timer=setTimeout(finish,900);messageBox.wichatSendCleanup=finish;messageBox.wichatSendingId=String(row.dataset.messageId);
    if(forceBottom)messageBox.wichatSendStickToBottom=true;
    for(const item of messageBox.querySelectorAll('[data-message-id]')){
      const oldTop=previousPositions.get(String(item.dataset.messageId));if(oldTop==null||item===row)continue;
      const delta=oldTop-item.getBoundingClientRect().top;
      if(delta>0.5)animations.push(item.animate([{transform:`translateY(${delta}px)`},{transform:'translateY(0)'}],{duration:360,easing:'cubic-bezier(.22,.61,.36,1)'}));
    }
    flying.addEventListener('animationend',event=>{if(event.target===flying&&event.animationName==='wichat-send-flight')finish();});
    flying.classList.add('is-sending-flight');
  }
  function animateMessageReflow(previousTops){
    if(!previousTops?.size||window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)return;
    const box=$('wichat-messages');
    box.querySelectorAll('[data-message-id]').forEach(article=>{
      const before=previousTops.get(String(article.dataset.messageId));
      if(!Number.isFinite(before))return;
      const delta=before-article.getBoundingClientRect().top;
      if(Math.abs(delta)<1)return;
      article.animate([
        {transform:`translateY(${delta}px)`},
        {transform:'translateY(0)'},
      ],{duration:280,easing:'cubic-bezier(.22,1,.36,1)'});
    });
  }
  function renderMessages(messages,forceBottom=false,conversationSwitch=false){
    if(messageDeleteAnimating)return;
    const messageBox=$('wichat-messages');
    messages=WiChatSync.order(messages);state.messages=messages;
    // A send refresh may render twice; keep the flight alive until its landing finishes.
    if(messageBox.wichatSendCleanup&&state.sendingMessageId==null&&!conversationSwitch&&messages.some(message=>String(message.id)===messageBox.wichatSendingId)){
      messageBox.wichatSendRender=()=>renderMessages(messages,forceBottom,conversationSwitch);return;
    }
    messageBox.wichatSendRender=null;
    const previousPositions=new Map(state.sendingMessageId!=null?Array.from(messageBox.querySelectorAll('[data-message-id]')).map(row=>[String(row.dataset.messageId),row.getBoundingClientRect?.().top]):[]);messageBox.wichatSendCleanup?.();
    const dividerIndex=abaoContextDividerIndex(messages),divider='<div class="wichat-context-divider" role="separator" aria-label="新一轮对话"><span>新一轮对话</span></div>';
    if(!messages.length){releaseInlineAttachmentUrls();messageBox.innerHTML=dividerIndex===0?divider:'<div class="wichat-empty">开始发送第一条消息</div>';updateSelectionTools();pendingMessageReflowTops=null;return;}
    const oldFirst=messageBox.querySelector?.('[data-message-id]')?.dataset.messageId,follow=forceBottom||messageBox.scrollHeight-messageBox.scrollTop-messageBox.clientHeight<48,oldHeight=messageBox.scrollHeight,oldTop=messageBox.scrollTop;
    let previousDay;
    $('wichat-messages').innerHTML=`<button type="button" class="wichat-older" data-load-older ${state.hasOlder?'':'hidden'} ${state.loadingOlder?'disabled':''}>${state.loadingOlder?'正在加载…':'加载更早消息'}</button>`+messages.map((m,index)=>{
      const mine=Boolean(m.mine),forwardName=String(m.forward_meta?.sender_name||state.contacts.find(contact=>contact.username===m.forward_meta?.sender)?.full_name||'').trim(),forward=m.forward_meta?`<span class="wichat-forward-label">${forwardName?`转发自${esc(forwardName)}`:'转发消息'}</span>`:'';
      const reply=m.reply_meta?`<button type="button" class="wichat-reply-quote" data-reply-target="${esc(m.reply_meta.message_id||'')}" ${m.reply_meta.message_id?'':'disabled'}><b>${esc(m.reply_meta.sender_name||m.reply_meta.sender||'')}</b>${esc(m.reply_meta.body||'')}</button>`:'';
      const selected=!m.recalled_at&&state.selected.has(Number(m.id));
      const attachment=attachmentMarkup(m);
      const references=m.sender==='abao'&&Array.isArray(m.rag_references)?m.rag_references:[];
      const referenceButton=references.length?`<button type="button" class="wichat-abao-reference-pill" data-abao-references>命中文档 ${references.length}</button>`:'';
      const generalNotice=m.sender==='abao'&&m.kind==='abao_rag_err'
        ?'<span class="wichat-abao-rag-status" role="status">知识检索失败，本轮回复可能缺少资料依据</span>'
        :m.sender==='abao'&&m.kind==='abao_general'
        ?'<span class="wichat-abao-general-notice" tabindex="0" aria-label="未在知识库查询到相关内容，已按通用进行回复！" data-tooltip="未在知识库查询到相关内容，已按通用进行回复！">!</span>':'';
      const isLlm=m.kind==='llm',messageClass=isLlm?'ai chat-message':(mine?'mine':''),bodyMarkup=m.loading&&m.mode==='abao'?'<span class="wichat-ai-loading-label">A宝思考中</span><span class="wichat-typing-dots"></span>':m.body?(m.sender==='abao'?renderAbaoBodyHtml(m.kind==='abao_offwork'?stripRetiredGameLink(m.body):m.body):renderBodyHtml(m.body)):'',bubbleClass=`wichat-bubble${m.sender==='abao'?' chat-markdown':''}${m.loading&&m.mode==='abao'?' wichat-ai-loading':''}`,messageContent=isLlm?`<span class="wichat-ai-badge">AI</span>${renderLlmAnswer(m)}${llmMetricsMarkup(m)}`:`<div class="${bubbleClass}">${generalNotice}${forward}${reply}${bodyMarkup}${attachment}</div>`,avatar=!mine&&!isLlm&&!String(m.sender||'').startsWith('~wichat-')?`<button type="button" class="wichat-profile-trigger" aria-label="查看${esc(managerUserDisplayName(m))}的用户信息">${avatarMarkup(m)}</button>`:avatarMarkup(m);
      const followUpButton=m.sender==='abao'&&m.kind==='abao_follow'?'<button type="button" class="wichat-abao-jump" data-abao-followups>打开主动跟进</button>':'';
      const metaName=isLlm?'AI助手':String(m.full_name||'').trim();
      const metadata=`<div class="wichat-meta">${metaName?`${esc(metaName)} · `:''}${esc(m.created_at||'')}</div>`;
      const footer=referenceButton||followUpButton?`<div class="wichat-abao-reference-footer">${metadata}${referenceButton}${followUpButton}</div>`:metadata;
      const day=/^\d{4}-\d{2}-\d{2}(?=[ T]|$)/.exec(m.created_at)?.[0];
      const crossesDay=previousDay&&day&&day!==previousDay;
      previousDay=day;
      const separator=index===dividerIndex?divider:crossesDay?`<div class="wichat-context-divider wichat-day-divider" role="separator" aria-label="跨日消息 ${day}"><span>${day}</span></div>`:'';
      return `${separator}<article class="wichat-message ${messageClass}${m.recalled_at?' is-recalled':''} ${m.attachment_id?'has-attachment':''} ${selected?'is-selected':''}" data-message-id="${m.id}">${state.selectionMode&&!m.recalled_at?`<input type="checkbox" aria-label="选择消息" data-select-message="${m.id}" ${selected?'checked':''}>`:''}${m.attachment_id?'':`<button type="button" class="wichat-message-more" data-message-menu="${m.id}" aria-label="消息操作">⋯</button>`}${avatar}<div class="${isLlm?'chat-message-content wichat-ai-content':'wichat-message-content'}">${messageContent}${footer}</div></article>`;
    }).join('')+(dividerIndex===messages.length?divider:'');hydrateWichatLinks(messageBox);updateSelectionTools();messageBox.scrollTop=follow?messageBox.scrollHeight:oldTop+(oldFirst&&String(messages[0]?.id)!==oldFirst?(messageBox.scrollHeight-oldHeight):0);
    if(state.sendingMessageId!=null){const row=Array.from(messageBox.querySelectorAll('[data-message-id]')).find(item=>String(item.dataset.messageId)===String(state.sendingMessageId));animateSentMessage(messageBox,row,previousPositions,forceBottom);state.sendingMessageId=null;}
    hydrateMessageAttachments(messageBox);
    const reflowTops=pendingMessageReflowTops;pendingMessageReflowTops=null;
    if(reflowTops)animateMessageReflow(reflowTops);
  }
  function updateSelectionTools(){
    $('wichat-selection-tools').hidden=!state.selectionMode;$('wichat-selection-count').textContent=String(state.selected.size);
    $('wichat-forward').disabled=!state.selected.size;$('wichat-favorite-selected').disabled=!state.selected.size;$('wichat-hide-selected').disabled=!state.selected.size;
    const publishButton=$('wichat-publish-selected');
    if(publishButton){const own=[...state.selected].every(id=>state.messages.find(message=>Number(message.id)===Number(id))?.sender===state.user?.username);publishButton.disabled=!state.selected.size||!own;publishButton.title=own?'将选中的消息逐条发布到知识库':'只能发布自己发送的消息';}
  }
  function llmMetricsMarkup(message){
    const pills=[],elapsed=message.elapsed_seconds==null?NaN:Number(message.elapsed_seconds),usage=message.token_usage,rag=message.rag_stats||{},sql=message.sql_stats;
    if(Number.isFinite(elapsed)&&elapsed>=0)pills.push(`<span class="chat-stat-pill chat-stat-elapsed chat-elapsed">耗时${esc(elapsed.toFixed(2))}秒</span>`);
    if(usage&&typeof usage==='object'){
      const input=usage.prompt_tokens??usage.input_tokens,output=usage.completion_tokens??usage.output_tokens,total=usage.total_tokens??((Number(input)||0)+(Number(output)||0));
      if(input!=null||output!=null||usage.total_tokens!=null)pills.push(`<span class="chat-stat-pill chat-stat-token">Token${esc(formatLlmTokenCount(total))}${input!=null||output!=null?`（入${esc(formatLlmTokenCount(input))}/出${esc(formatLlmTokenCount(output))}）`:''}</span>`);
      const generationSeconds=Number(message.generation_seconds),outputTokens=Number(output);
      if(message.mode==='llm'&&Number.isFinite(generationSeconds)&&generationSeconds>0&&Number.isFinite(outputTokens)&&outputTokens>0)pills.push(`<span class="chat-stat-pill chat-stat-speed">生成${esc((outputTokens/generationSeconds).toFixed(1))}tokens/s</span>`);
    }
    if(message.mode==='search'||(rag.status&&rag.status!=='skipped')){
      if(sql&&sql.tool_calls!=null)pills.push(`<span class="chat-stat-pill chat-stat-sql">SQL查询${esc(sql.tool_calls)}次</span>`);
      if(rag.vector_queries!=null)pills.push(`<span class="chat-stat-pill chat-stat-vector">向量查询${esc(rag.vector_queries)}次</span>`);
      if(rag.recall_hits!=null)pills.push(`<span class="chat-stat-pill chat-stat-recall">召回${esc(rag.recall_hits)}条</span>`);
      if(Array.isArray(message.rag_references))pills.push(`<span class="chat-stat-pill chat-stat-reference">引用${message.rag_references.length}条</span>`);
    }
    return pills.length?`<div class="chat-message-metrics">${pills.join('')}</div>`:'';
  }
  function formatLlmTokenCount(value){
    const count=Math.max(0,Number(value)||0);
    if(count>=100000000)return `${(count/100000000).toFixed(2)}亿`;
    if(count>=10000)return `${(count/10000).toFixed(2)}万`;
    return Math.round(count).toLocaleString();
  }
  function setSelectionMode(enabled,messageId=null){
    state.selectionMode=Boolean(enabled);if(!state.selectionMode)state.selected.clear();else if(messageId!=null)state.selected.add(Number(messageId));renderMessages(state.messages);
  }
  function setReply(message){
    state.reply={id:Number(message.id),sender:message.full_name||message.sender_name||message.sender||'',body:String(message.body||message.attachment_name||'附件').slice(0,240)};
    const box=$('wichat-replying');box.querySelector('span').textContent=`引用${state.reply.sender}：${state.reply.body}`;box.hidden=false;$('wichat-input').focus();
  }
  async function locateMessage(id){
    let target=[...$('wichat-messages').querySelectorAll('[data-message-id]')].find(message=>String(message.dataset.messageId)===String(id));
    while(!target&&state.hasOlder&&!state.loadingOlder){const previousCount=state.messages.length;await loadOlderMessages();if(state.messages.length===previousCount)break;target=[...$('wichat-messages').querySelectorAll('[data-message-id]')].find(message=>String(message.dataset.messageId)===String(id));}
    if(!target)return notify('引用的聊天记录不在当前已加载范围内');
    target.scrollIntoView({behavior:'smooth',block:'center'});target.classList.add('is-reply-target');setTimeout(()=>target.classList.remove('is-reply-target'),1800);
  }
  async function cacheAttachmentPreviewText(fileId,username,name,type){
    const store=window.WiChatAttachments;
    if(!username||!store||['image','video','audio','pdf','html'].includes(window.ManagerFilePreview.kind(name,type)))return;
    try{
      const response=await fetch(`/myai/apijson/manager/files/${encodeURIComponent(fileId)}/preview?content=json`,{credentials:'same-origin'});
      if(!response.ok)return;
      if(response.headers.get('content-type')?.includes('application/json'))await store.savePreviewData(username,fileId,await response.json());
    }catch(_){/* Original attachment bytes remain available in the local cache. */}
  }
  async function cacheAttachmentLocally(fileId,name,type){
    const username=state.user?.username,store=window.WiChatAttachments;
    if(!username||!store)return;
    try{
      const record=await store.getOrFetch(username,fileId,name,type,false);
      if(!record.saved)warnAttachmentCacheFailure();
      if(!isImageMedia(type))await cacheAttachmentPreviewText(fileId,username,name,type);
    }catch(_){warnAttachmentCacheFailure();}
  }
  async function downloadAttachment(fileId,name,type,expired=false){
    const username=state.user?.username;
    try{
      const record=await window.WiChatAttachments.getOrFetch(username,fileId,name,type,expired);
      if(!record.saved)warnAttachmentCacheFailure();
      if(!isImageMedia(type)&&!expired)void cacheAttachmentPreviewText(fileId,username,name,type);
      const url=URL.createObjectURL(record.blob),link=document.createElement('a');
      link.href=url;link.download=name||'聊天附件';document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){notify(error.message||'附件下载失败');}
  }
  async function setMessageFavorite(ids, remove=false){
    await api('/favorites',{...body({message_ids:ids}),method:remove?'DELETE':'POST'});
    state.messages.forEach(message=>{if(ids.includes(Number(message.id)))message.is_favorite=!remove;});
    notify(remove?'已取消收藏':'已收藏');
  }
  async function confirmMessageDeletion(count){
    const message=count===1?'确认删除这条消息？仅从你的聊天记录中移除，不影响其他成员。':`确认删除所选${count}条消息？仅从你的聊天记录中移除，不影响其他成员。`;
    return uiConfirm(message);
  }
  async function hideMessages(messageIds,{exitSelection=false}={}){
    const ids=[...new Set((messageIds||[]).map(Number).filter(id=>Number.isInteger(id)&&id>0))];
    if(!ids.length)return false;
    if(messageDeleteAnimating){notify('正在删除消息，请稍候');return false;}
    const deleteUser=state.user?.username,deleteGeneration=syncGeneration;
    messageDeleteAnimating=true;
    try{
      await api('/hide',body({message_ids:ids}));
      if(deleteUser!==state.user?.username||deleteGeneration!==syncGeneration){messageDeleteAnimating=false;return false;}
      const messageBox=$('wichat-messages'),allRows=[...messageBox.querySelectorAll('[data-message-id]')],rows=ids.map(id=>allRows.find(row=>String(row.dataset.messageId)===String(id))).filter(Boolean);
      const previousTops=new Map(allRows.filter(row=>!ids.includes(Number(row.dataset.messageId))).map(row=>[String(row.dataset.messageId),row.getBoundingClientRect().top]));
      await Promise.allSettled(rows.map(row=>{const particleTarget=row.querySelector?.('.wichat-bubble,.chat-bubble,.wichat-file-card,.wichat-message-image')||row;return animateManagerCardDelete(row,{collapse:false,particleTarget});}));
      if(deleteUser!==state.user?.username||deleteGeneration!==syncGeneration){messageDeleteAnimating=false;return false;}
      state.messages=state.messages.filter(message=>!ids.includes(Number(message.id)));
      ids.forEach(id=>state.selected.delete(id));
      if(exitSelection){state.selected.clear();state.selectionMode=false;}
      if(state.reply&&ids.includes(Number(state.reply.id))){state.reply=null;$('wichat-replying').hidden=true;}
      pendingMessageReflowTops=previousTops;
      messageDeleteAnimating=false;
      renderMessages(state.messages);
      return true;
    }catch(error){
      messageDeleteAnimating=false;
      notify(error.message);
      return false;
    }
  }
  let messageMenuTarget=null;
  function closeMessageMenu(){document.querySelector('.wichat-message-menu')?.remove();messageMenuTarget?.classList.remove('is-context-menu-open');messageMenuTarget=null;}
  const clipboardFileType='web application/vnd.wichat.file';
  const clipboardFileInfoType='web application/vnd.wichat.file-info+json';
  const clipboardFileMarker='<span data-wichat-clipboard-file="1"></span>';
  async function copyMessage(message){
    if(!message.attachment_id)return copyManagerText(String(message.body||''));
    const image=isImageMedia(message.attachment_type);
    const username=state.user?.username,store=window.WiChatAttachments;
    if(!username||!store)throw new Error('无法读取附件');
    if(!navigator.clipboard?.write||typeof ClipboardItem!=='function')throw new Error('当前环境无法写入附件剪贴板，请使用下载附件');
    if(image&&typeof createImageBitmap!=='function')throw new Error('当前浏览器不支持复制图片');
    if(!image&&(!navigator.clipboard.read||ClipboardItem.supports?.(clipboardFileType)===false))throw new Error('当前浏览器不支持复制文件，请使用 Chrome、Edge 或下载附件');
    const attachment=store.getOrFetch(username,message.attachment_id,message.attachment_name,message.attachment_type,message.attachment_expired);
    const data=image?{'image/png':attachment.then(async ({blob})=>{
      const bitmap=await createImageBitmap(blob);
      try{
        const canvas=document.createElement('canvas');canvas.width=bitmap.width;canvas.height=bitmap.height;
        const context=canvas.getContext('2d');if(!context)throw new Error('无法读取图片内容');context.drawImage(bitmap,0,0);
        const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!png)throw new Error('图片转换失败');return png;
      }finally{bitmap.close?.();}
    })}:{
      'text/html':new Blob([clipboardFileMarker],{type:'text/html'}),
      [clipboardFileType]:attachment.then(({blob})=>new Blob([blob],{type:clipboardFileType.slice(4)})),
      [clipboardFileInfoType]:attachment.then(({name,type})=>new Blob([JSON.stringify({name,type})],{type:clipboardFileInfoType.slice(4)})),
    };
    // Start the write while the menu click still grants clipboard access.
    await Promise.all([...Object.values(data),navigator.clipboard.write([new ClipboardItem(data)])]);
  }
  async function pasteCopiedFile(event){
    if(!event.clipboardData?.getData('text/html').includes('data-wichat-clipboard-file="1"'))return;
    event.preventDefault();
    const conversation=state.current,generation=syncGeneration;
    try{
      const items=await navigator.clipboard.read();
      const item=items.find(item=>item.types.includes(clipboardFileType)&&item.types.includes(clipboardFileInfoType));
      if(!item)throw new Error('剪贴板中的文件不可用，请重新复制');
      const [blob,info]=await Promise.all([item.getType(clipboardFileType),item.getType(clipboardFileInfoType)]);
      const {name,type}=JSON.parse(await info.text());
      if(typeof name!=='string'||!name||typeof type!=='string')throw new Error('剪贴板文件信息无效');
      if(generation===syncGeneration&&conversation===state.current)addPendingFiles([new File([blob],name,{type})]);
    }catch(error){notify(error.message||'粘贴文件失败');}
  }
  function canRecallMessage(message){
    return Boolean(message?.recallable&&Number.isSafeInteger(Number(message.id))&&Number(message.id)>0&&
      message.sender===state.user?.username&&!state.sending&&!state.llmStreaming&&
      !state.conversations.find(item=>item.id===state.current)?.is_dissolved);
  }
  async function recallMessage(message){
    const cid=state.current,generation=syncGeneration;
    if(!cid||!canRecallMessage(message))return;
    try{
      await api(`/${encodeURIComponent(cid)}/messages/${Number(message.id)}/recall`,body({}));
      if(generation!==syncGeneration)return;
      clearRecalledMessageViews(new Set([Number(message.id)]));
      if(state.current===cid)await reconcileLoadedMessages();
      await refreshUnreadOnly(true);
      notify('消息已撤回');
    }catch(error){if(generation===syncGeneration)notify(error.message||'撤回失败');}
  }
  function showMessageMenu(message,x,y,article){
    closeMessageMenu();messageMenuTarget=article||null;messageMenuTarget?.classList.add('is-context-menu-open');
    const menu=document.createElement('div');menu.className='wichat-file-menu wichat-message-menu';menu.setAttribute('role','menu');
    const actions=message.recalled_at?[['hide','删除']]:[['copy','复制'],['forward','转发'],['favorite','收藏'],['select','多选'],['quote','引用'],['hide','删除']];
    if(message.attachment_id)actions.splice(1,0,['preview','预览附件'],['download','下载附件']);
    if(!message.recalled_at&&message.sender===state.user?.username)actions.splice(actions.length-1,0,['publish-knowledge','发布到知识库']);
    if(canRecallMessage(message))actions.splice(actions.length-1,0,['recall','撤回']);
    menu.innerHTML=actions.map(([action,label])=>`<button type="button" role="menuitem" data-message-action="${action}">${action==='favorite'&&message.is_favorite?'取消收藏':label}</button>`).join('');menu.setAttribute('popover','manual');document.body.append(menu);try{menu.showPopover?.();}catch(_){}
    menu.style.left=`${Math.max(8,Math.min(innerWidth-176,x))}px`;menu.style.top=`${Math.max(8,Math.min(innerHeight-actions.length*38-12,y))}px`;
    menu.onkeydown=event=>{if(event.key==='Escape'){event.preventDefault();closeMessageMenu();document.querySelector(`[data-message-menu=\"${Number(message.id)}\"]`)?.focus();}};
    menu.onclick=async event=>{
      const action=event.target.closest('[data-message-action]')?.dataset.messageAction;if(!action)return;closeMessageMenu();
      if(action==='copy'){
        try{
          await copyMessage(message);
          notify(!message.attachment_id?'已复制':isImageMedia(message.attachment_type)?'图片已复制':'文件已复制，可粘贴到 WiChat 输入框');
        }catch(error){notify(error.name==='NotAllowedError'?'复制失败，请检查浏览器剪贴板权限':error.message||'复制失败');}
      }else if(action==='preview'&&message.attachment_id)openAttachmentPreview(message.attachment_id,message.attachment_name,message.attachment_type,message.attachment_expired);
      else if(action==='download'&&message.attachment_id)downloadAttachment(message.attachment_id,message.attachment_name,message.attachment_type,message.attachment_expired);
      else if(action==='forward')await forwardMessages([Number(message.id)]);
      else if(action==='favorite'){try{await setMessageFavorite([Number(message.id)],Boolean(message.is_favorite));}catch(error){notify(error.message);}}
      else if(action==='publish-knowledge'){
        try{await window.publishKnowledgeFromWiChat(state.current,Number(message.id));notify('已发布到知识库，后台正在建立检索内容');}
        catch(error){notify(error.message||'发布失败');}
      }
      else if(action==='recall')await recallMessage(message);
      else if(action==='select')setSelectionMode(true,message.id);
      else if(action==='quote')setReply(message);
      else if(action==='hide'){if(!await confirmMessageDeletion(1))return;await hideMessages([Number(message.id)]);}
    };
    menu.querySelector('button')?.focus();
  }
  function openAttachmentPreview(fileId,name,type,expired=false){
    const store=window.WiChatAttachments,username=state.user?.username;
    const options={filename:name||'聊天附件',mediaType:type||'',previewUrl:`/myai/manager/files/${encodeURIComponent(fileId)}/preview`,downloadUrl:`/myai/apijson/files/${encodeURIComponent(fileId)}/download`};
    const kind=window.ManagerFilePreview.kind(name,type);
    if(!expired&&kind!=='image'&&kind!=='html'){
      window.ManagerFilePreview.open(options);
      void cacheAttachmentLocally(fileId,name,type);return;
    }
    const load=async()=>{
      if(!store)throw new Error(expired?'文件已过期':'附件存储不可用');
      const record=await store.getOrFetch(username,fileId,name,type,expired);
      if(!record.saved)warnAttachmentCacheFailure();
      return record;
    };
    if(kind==='html')return window.ManagerFilePreview.openHtmlTab(load,options.filename).catch(error=>notify(error.message));
    window.ManagerFilePreview.openCached(load,options);
  }
  function closeAttachmentPreview(){window.ManagerFilePreview.close();const modal=$('wichat-file-preview');modal.hidden=true;$('wichat-file-preview-content').replaceChildren();}
  function closeFileMenu(){document.querySelector('.wichat-file-menu')?.remove();}
  let userCardSequence=0;
  function closeUserCard(){const card=$('wichat-user-card');if(card)card.hidden=true;userCardSequence++;}
  async function showUserCard(username,conversationId,anchor){
    const card=$('wichat-user-card'),sequence=++userCardSequence,rect=anchor.getBoundingClientRect();
    card.hidden=false;card.innerHTML='<div class="wichat-user-card-loading">正在加载用户信息…</div>';
    const width=290,left=Math.max(10,Math.min(innerWidth-width-10,rect.left+width>innerWidth?rect.right-width:rect.right+10)),top=Math.max(10,Math.min(innerHeight-250,rect.top));
    card.style.left=`${left}px`;card.style.top=`${top}px`;
    try{
      const result=await api(`/users/${encodeURIComponent(username)}/profile?conversation_id=${encodeURIComponent(conversationId)}`),user=result.user||{};
      if(sequence!==userCardSequence)return;
      const fields=[['用户名',user.username],['单位',user.organization],['申请说明',user.application_reason],['账号状态',user.status==='approved'?'已审批':user.status==='pending'?'待审批':user.status==='disabled'?'已停用':user.status||'未知'],['管理员',user.is_admin?'是':'否']].filter(([,value])=>String(value??'').trim());
      card.innerHTML=`<header>${avatarMarkup(user,'wichat-user-card-avatar')}<div><b>${esc(managerUserDisplayName(user))}</b><small>${user.is_admin?'管理员':'WiChat用户'}</small></div><button type="button" data-user-card-close aria-label="关闭用户信息">×</button></header><dl>${fields.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>`;
      card.querySelector('[data-user-card-close]').onclick=closeUserCard;
    }catch(error){if(sequence===userCardSequence)card.innerHTML=`<p class="wichat-user-card-error">${esc(error.message)}</p>`;}
  }

  let conversationMenuTarget=null;
  function closeConversationMenu(){document.querySelector('.wichat-conversation-menu')?.remove();conversationMenuTarget=null;}
  function showConversationMenu(conversation,x,y){
    closeConversationMenu();
    if(conversation.is_abao)return;
    const menu=document.createElement('div');menu.className='wichat-conversation-menu';menu.setAttribute('role','menu');
    const isPinned=Boolean(conversation.is_pinned);
    menu.innerHTML=`<button type="button" role="menuitem" data-action="pin">${isPinned?'取消置顶':'置顶'}</button><button type="button" role="menuitem" data-action="hide" class="danger">删除</button>`;
    menu.setAttribute('popover','manual');document.body.append(menu);try{menu.showPopover?.();}catch(_){}
    menu.style.left=`${Math.max(8,Math.min(innerWidth-140,x))}px`;
    menu.style.top=`${Math.max(8,Math.min(innerHeight-90,y))}px`;
    conversationMenuTarget=conversation.id;
    menu.onkeydown=event=>{if(event.key==='Escape'){event.preventDefault();closeConversationMenu();}};
    menu.onclick=async event=>{
      const action=event.target.closest('[data-action]')?.dataset.action;
      const id=conversationMenuTarget;
      closeConversationMenu();
      if(!action||!id)return;
      if(action==='pin'){try{await api(`/${encodeURIComponent(id)}/pin`,body({pinned:!isPinned}));await refresh(true);}catch(e){notify(e.message);}}
      else if(action==='hide'){if(conversationDeleteAnimating)return notify('正在删除会话，请稍候');if(String(id)===String(state.current)&&(state.sending||state.llmStreaming))return notify('当前会话正在发送消息，请稍候再删除');if(!await uiConfirm('确认删除该会话？将从你的列表中移除，不会删除对方记录。'))return;try{conversationDeleteAnimating=true;const deleteUser=state.user?.username,deleteGeneration=syncGeneration;await api(`/${encodeURIComponent(id)}/hide`,body({}));if(deleteUser!==state.user?.username||deleteGeneration!==syncGeneration){conversationDeleteAnimating=false;return;}state.conversations=state.conversations.filter(conversation=>String(conversation.id)!==String(id));const list=$('wichat-list');await animateManagerCardDelete([...list.querySelectorAll('[data-conversation]')].find(item=>item.dataset.conversation===String(id)));if(deleteUser!==state.user?.username||deleteGeneration!==syncGeneration){conversationDeleteAnimating=false;return;}if(state.current===id){state.reply=null;$('wichat-replying').hidden=true;state.selected.clear();state.selectionMode=false;activateConversation('');$('wichat-conversation-title').textContent='选择一个会话';renderMessages([]);}state.draftByConversation.delete(id);state.pendingByConversation.delete(id);conversationDeleteAnimating=false;renderConversations();await refresh(true);}catch(e){conversationDeleteAnimating=false;renderConversations();notify(e.message);}}
    };
    menu.querySelector('button')?.focus();
  }
  function showFileMenu(fileId,name,type,messageId,x,y,expired=false){
    const message=state.messages.find(item=>Number(item.id)===Number(messageId));
    closeFileMenu();const menu=document.createElement('div');menu.className='wichat-file-menu';menu.setAttribute('role','menu');const ownMessage=message?.sender===state.user?.username;menu.innerHTML='<button type="button" role="menuitem" data-action="preview">预览</button><button type="button" role="menuitem" data-action="download">下载</button>'+(ownMessage?'<button type="button" role="menuitem" data-action="publish-knowledge">发布到知识库</button>':'')+(canRecallMessage(message)?'<button type="button" role="menuitem" data-action="recall">撤回</button>':'')+'<button type="button" role="menuitem" data-action="hide">隐藏这条消息</button>';
    menu.setAttribute('popover','manual');document.body.append(menu);try{menu.showPopover?.();}catch(_){}menu.style.left=`${Math.max(8,Math.min(innerWidth-160,x))}px`;menu.style.top=`${Math.max(8,Math.min(innerHeight-130,y))}px`;
    menu.onkeydown=event=>{if(event.key==='Escape'){event.preventDefault();closeFileMenu();document.querySelector(`[data-file-menu="${CSS.escape(fileId)}"]`)?.focus();}};
    menu.onclick=async event=>{const action=event.target.closest('[data-action]')?.dataset.action;if(!action)return;closeFileMenu();if(action==='preview')openAttachmentPreview(fileId,name,type,expired);else if(action==='download')downloadAttachment(fileId,name,type,expired);else if(action==='recall')await recallMessage(message);else if(action==='publish-knowledge'){try{await window.publishKnowledgeFromWiChat(state.current,Number(messageId));notify('已发布到知识库，后台正在建立检索内容');}catch(error){notify(error.message||'发布失败');}}else if(action==='hide'){if(!await confirmMessageDeletion(1))return;await hideMessages([Number(messageId)]);}};
    menu.querySelector('button')?.focus();
  }
  async function createGroup(){
    if(state.sending)return notify('消息正在发送，请稍候再创建会话');
    try{
      await ensureContacts();
      const form=await showDialog('创建讨论组',`<div data-create-chat><label class="wichat-dialog-field">讨论组名称<input name="title" maxlength="120" required placeholder="例如：项目协作"></label><h4>选择成员</h4><p>A宝会自动加入讨论组</p>${contactOptions('members',true,['abao'])}</div>`,'创建讨论组');
      if(!form)return;const fd=new FormData(form),title=String(fd.get('title')||'').trim();if(!title)return notify('请填写讨论组名称');if(state.sending)return notify('消息正在发送，请稍候再创建会话');
      const result=await api('/groups',body({title,members:fd.getAll('members')}));if(state.sending){await refresh(false);return notify('消息正在发送，请稍候再切换会话');}state.favorites=false;state.selected.clear();state.selectionMode=false;state.reply=null;$('wichat-replying').hidden=true;activateConversation(result.conversation_id);await refresh(true);await loadMembersForCurrent();
    }catch(e){notify(e.message);}
  }
  function selectedIds(){return [...state.selected];}
  async function startDirectChat(){
    if(state.sending)return notify('消息正在发送，请稍候');
    try{
      await ensureContacts();
      const form=await showDialog('发起单聊',`<div data-create-chat>${contactOptions('user',false)}</div>`,'发起单聊');
      if(!form)return;
      const username=new FormData(form).get('user');
      if(!username)return notify('请选择一位用户');
      if(state.sending)return notify('消息正在发送，请稍候再切换会话');
      const result=await api('/direct',body({username}));
      activateConversation(result.conversation_id);state.favorites=false;state.selected.clear();state.selectionMode=false;state.reply=null;$('wichat-replying').hidden=true;await refresh(true);
    }catch(e){notify(e.message);}
  }
  function closeQuickMenu(){document.querySelector('.wichat-quick-menu')?.remove();}
  function showQuickCreateMenu(anchor){
    closeQuickMenu();
    const menu=document.createElement('div');menu.className='wichat-conversation-menu wichat-quick-menu';
    menu.setAttribute('role','menu');
    menu.innerHTML=`<button type="button" role="menuitem" data-action="direct">发起单聊</button><button type="button" role="menuitem" data-action="group">创建讨论组</button>`;
    menu.setAttribute('popover','manual');document.body.append(menu);try{menu.showPopover?.();}catch(_){}
    const rect=anchor.getBoundingClientRect();
    menu.style.left=`${Math.min(innerWidth-150,Math.max(8,rect.right-150))}px`;
    menu.style.top=`${rect.bottom+6}px`;
    menu.onclick=event=>{const action=event.target.closest('[data-action]')?.dataset.action;closeQuickMenu();if(action==='group')createGroup();else if(action==='direct')startDirectChat();};
    menu.querySelector('button')?.focus();
  }
  let dragId=null;
  function getDragAfterElement(container,id,y){
    const els=[...container.querySelectorAll('[data-conversation]:not(.wichat-dragging):not([data-abao="true"])')];
    let closest={offset:-Infinity,el:null};
    for(const el of els){const box=el.getBoundingClientRect();const offset=y-box.top-box.height/2;if(offset<0&&offset>closest.offset)closest={offset,el};}
    return closest.el;
  }
  function onListDragStart(e){
    const item=e.target.closest('[data-conversation]');if(!item)return;
    if(item.dataset.abao==='true')return;
    dragId=item.dataset.conversation;state.dragging=true;item.classList.add('wichat-dragging');
    e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text/plain',dragId);}catch(_){}
  }
  function onListDragOver(e){if(!dragId)return;e.preventDefault();const list=$('wichat-list');const after=getDragAfterElement(list,dragId,e.clientY);const dragged=list.querySelector(`[data-conversation="${CSS.escape(dragId)}"]`);if(!dragged)return;if(after==null)list.appendChild(dragged);else list.insertBefore(dragged,after);}
  function onListDrop(e){if(!dragId)return;e.preventDefault();}
  function onListDragEnd(){
    const list=$('wichat-list');list.querySelector('.wichat-dragging')?.classList.remove('wichat-dragging');
    if(!dragId)return;
    const ids=[...state.conversations.filter(c=>c.is_abao).map(c=>String(c.id)),...[...list.querySelectorAll('[data-conversation]')].map(el=>el.dataset.conversation).filter(id=>!state.conversations.some(c=>c.is_abao&&String(c.id)===String(id)))];
    const unpin=state.conversations.some(c=>c.id===dragId&&c.is_pinned)?dragId:null;
    if(unpin){const item=state.conversations.find(c=>c.id===dragId);if(item)item.is_pinned=false;}
    state.conversations.sort((a,b)=>Number(Boolean(b.is_abao))-Number(Boolean(a.is_abao))||ids.indexOf(String(a.id))-ids.indexOf(String(b.id)));
    dragId=null;state.dragging=false;renderConversations();
    api('/order',body({ids,unpin_id:unpin})).catch(e=>notify(e.message));
  }
  function initComposeResize(){
    const handle=document.querySelector('[data-compose-resize]');const field=$('wichat-input')?.closest('.wichat-compose-field');
    if(!handle||!field)return;
    let startY=0,startH=0;
    initListener(handle,'pointerdown',e=>{e.preventDefault();startY=e.clientY;startH=field.getBoundingClientRect().height;handle.setPointerCapture(e.pointerId);});
    initListener(handle,'pointermove',e=>{if(e.buttons!==1)return;const dy=startY-e.clientY;const h=Math.max(104,Math.min(window.innerHeight*0.6,startH+dy));field.style.height=h+'px';});
    initListener(handle,'pointerup',()=>{try{handle.releasePointerCapture(handle.pointerId);}catch(_){}});
    initListener(handle,'pointercancel',()=>{try{handle.releasePointerCapture(handle.pointerId);}catch(_){}});
  }
  function pendingMatchesConversation(pending, pendingConversationId, conversationId){return !pending||pendingConversationId===conversationId;}
  function beginScreenshotCapture(){if(state.captureInProgress)return false;state.captureInProgress=true;return true;}
  function finishScreenshotCapture(){state.captureInProgress=false;}
  function screenshotFailureMessage(error){
    if(error?.name==='InvalidStateError')return '无法打开屏幕选择器。请确认浏览器和系统处于解锁的前台状态后重试。';
    return '截图失败，请重试；若问题持续，请联系管理员。';
  }
  function renderPending(files){
    const box=$('wichat-pending');box.replaceChildren();
    $('wichat-input').placeholder=files?'':composeHint;
    for(const url of pendingPreviewUrls.splice(0))URL.revokeObjectURL(url);
    for(const [index,file] of (files||[]).entries()){
      const card=document.createElement('div');card.className='wichat-pending-card';
      const retentionLabel=file.size>=attachmentShortRetentionBytes?'服务器保留 30 天':'服务器保留 180 天';
      if(isImageMedia(file.type)){
        card.classList.add('is-image');
        const pendingPreviewUrl=URL.createObjectURL(file);pendingPreviewUrls.push(pendingPreviewUrl);
        const preview=document.createElement('img');preview.className='wichat-pending-preview';preview.src=pendingPreviewUrl;preview.alt=file.name||'待发送图片';card.append(preview);
        const retention=document.createElement('small');retention.textContent=retentionLabel;card.append(retention);
      }else{
        const icon=document.createElement('span');icon.className='wichat-pending-icon';icon.textContent=fileBadge(file.name,file.type);card.append(icon);
        const details=document.createElement('span');details.className='wichat-pending-details';
        const name=document.createElement('b');name.textContent=file.name;name.title=file.name;
        const meta=document.createElement('small');meta.textContent=retentionLabel;meta.title=`${file.size.toLocaleString('zh-CN')} 字节`;
        details.append(name,meta);card.append(details);
      }
      const remove=document.createElement('button');remove.type='button';remove.className='wichat-pending-remove';remove.setAttribute('aria-label',`移除 ${file.name}`);remove.textContent='×';remove.onclick=()=>removePendingFile(index);card.append(remove);box.append(card);
    }
    box.hidden=!files;
  }
  function swapConversationDraft(drafts,currentId,nextId,currentValue){if(currentId)drafts.set(currentId,currentValue);return currentId===nextId?currentValue:(drafts.get(nextId)||'');}
  function activateConversation(id){
    document.dispatchEvent(new CustomEvent('wichat-conversation-change',{detail:{id}}));
    if(state.current!==id){state.sendingMessageId=null;state.inboxPreview=false;clearConversationLoading();state.messages=[];state.hasOlder=false;state.historyLoaded=false;state.messageRefreshSequence++;}
    closeGroupDrawer();
    const input=$('wichat-input'),draft=swapConversationDraft(state.draftByConversation,state.current,id,input.value);
    if(state.current&&state.pending&&state.pendingConversationId===state.current)state.pendingByConversation.set(state.current,state.pending);
    state.current=id;state.pending=state.pendingByConversation.get(id)||null;state.pendingConversationId=state.pending?id:'';input.value=draft;state.modelMode=false;state.mentionMembers=[];updateModelChip();renderPending(state.pending);
  }
  function renderLlmStreamBubble(aiMsg,text){
    const messageBox=$('wichat-messages'),article=Array.from(messageBox.querySelectorAll('[data-message-id]')).find(node=>node.dataset.messageId===String(aiMsg.id)),bubble=article?.querySelector(aiMsg.mode==='abao'?'.wichat-bubble':'.wichat-ai-content>.chat-bubble');
    if(!bubble)return;
    const follow=messageBox.scrollHeight-messageBox.scrollTop-messageBox.clientHeight<48;
    bubble.classList.remove('wichat-ai-loading');bubble.classList.add('chat-markdown');bubble.innerHTML=renderManagerMarkdown(text);
    if(follow)messageBox.scrollTop=messageBox.scrollHeight;
  }
  function scheduleLlmStreamRender(aiMsg,renderState){
    renderState.text=aiMsg.body||'';
    if(renderState.timer)return;
    renderState.timer=setTimeout(()=>{renderState.timer=0;renderLlmStreamBubble(aiMsg,renderState.text);},50);
  }
  function flushLlmStreamRender(aiMsg,renderState){
    if(!renderState.timer)return;
    clearTimeout(renderState.timer);renderState.timer=0;
    renderLlmStreamBubble(aiMsg,renderState.text);
  }
  async function readSseStream(response,onEvent){
    const reader=response.body.getReader();
    const decoder=new TextDecoder('utf-8');
    let buffer='';
    try{
      while(true){
        const {value,done}=await reader.read();
        if(done)throw new Error('大模型连接中断，请重试');
        buffer+=decoder.decode(value,{stream:true});
        let separator;
        while((separator=buffer.match(/\r\n\r\n|\n\n|\r\r/))){
          const raw=buffer.slice(0,separator.index);buffer=buffer.slice(separator.index+separator[0].length);
          let event='message',data='';
          raw.split(/\r\n|\r|\n/).forEach(line=>{
            if(line.startsWith('event:'))event=line.slice(6).trim();
            else if(line.startsWith('data:'))data+=(data?'\n':'')+line.slice(5).trim();
          });
          if(data){let payload;try{payload=JSON.parse(data);}catch(_){continue;}onEvent(event,payload);if(event==='done')return;}
        }
      }
    }finally{reader.cancel().catch(()=>{});reader.releaseLock();}
  }

  function syncPersistedSendingMessage(tempId,message){const messageBox=$('wichat-messages');if(!messageBox)return;const row=Array.from(messageBox.querySelectorAll('[data-message-id]')).find(item=>String(item.dataset.messageId)===String(tempId));if(!row)return;row.dataset.messageId=String(message.id);if(messageBox.wichatSendingId===String(tempId))messageBox.wichatSendingId=String(message.id);if(message.attachment_id){row.classList.add('has-attachment');row.querySelector('.wichat-message-more')?.remove();const bubble=row.querySelector('.wichat-bubble');if(bubble)bubble.insertAdjacentHTML('beforeend',attachmentMarkup(message));hydrateMessageAttachments(messageBox);}}
  function abaoContextKey(conversationId){
    return `wichat.abao.context.${JSON.stringify([state.user?.username,conversationId])}`;
  }
  function clearAbaoContext(){
    if(!isAbaoConversation()||!state.user?.username)return;
    if(state.sending)return notify('请先结束当前回答，再清空上下文');
    try{localStorage.setItem(abaoContextKey(state.current),'next');}
    catch(_){return notify('无法保存上下文设置，请检查浏览器存储权限');}
    renderMessages(state.messages,true);
    notify('已清空对话上下文，聊天记录仍保留');
  }
  function abaoContextDividerIndex(messages){
    if(!isAbaoConversation()||!state.user?.username)return -1;
    let start;
    try{start=localStorage.getItem(abaoContextKey(state.current));}
    catch(_){return -1;}
    if(start==='next'){
      const firstPending=messages.findIndex(message=>String(message.id).startsWith('local-u-'));
      return firstPending<0?messages.length:firstPending;
    }
    const cutoff=Number(start);
    if(!Number.isSafeInteger(cutoff)||cutoff<=0)return -1;
    const first=messages.findIndex(message=>Number(message.id)>=cutoff);
    if(first<0)return -1;
    if(first===0&&Number(messages[0].id)>cutoff&&state.hasOlder)return -1;
    return first;
  }
  function abaoAnswerPayload(conversationId,messageId){
    const payload={message_id:messageId};
    const key=abaoContextKey(conversationId);
    let start;
    try{start=localStorage.getItem(key);}
    catch(_){return payload;}
    if(start==='next'){
      start=messageId;
      localStorage.setItem(key,String(start));
    }
    const cutoff=Number(start);
    if(Number.isSafeInteger(cutoff)&&cutoff>0&&cutoff<=messageId)payload.context_start_message_id=cutoff;
    return payload;
  }

  function newClientId(){return crypto.randomUUID?.()||`${Date.now()}-${Math.random()}`;}

  async function saveOutgoingMessage(conversationId,text,replyId,file,signal){
    const generation=syncGeneration;
    let attempt=sendAttempts.get(conversationId);
    if(!attempt||attempt.text!==text||attempt.replyId!==replyId||attempt.file!==file){
      attempt={text,replyId,file,clientId:newClientId(),attachmentId:null};
      sendAttempts.set(conversationId,attempt);
    }
    if(file&&!attempt.attachmentId){
      const form=new FormData();form.append('conversation_id',conversationId);form.append('file',file);
      const controller=new AbortController();
      const uploadSignal=signal?AbortSignal.any([signal,controller.signal]):controller.signal;
      const timer=setTimeout(()=>controller.abort(),15*60*1000);
      try{
        const anchor=$('wichat-pending').closest('.wichat-compose-field');
        const uploaded=await fetch('/myai/apijson/manager/wichat/upload',{method:'POST',credentials:'same-origin',body:form,signal:uploadSignal,uploadProgress:{anchor,label:file.name}});
        const result=await uploaded.json().catch(error=>{if(uploadSignal.aborted)throw error;return {};});
        if(uploaded.status===413)throw new Error(result?.error||'文件超过服务器上传大小限制，请选择更小的文件');
        if(!uploaded.ok||!result?.file?.file_id)throw new Error(result?.error||'附件上传失败，请重试');
        attempt.attachmentId=result.file.file_id;
      }catch(error){
        if(controller.signal.aborted)throw new Error('附件上传超时，请重试');
        throw error;
      }finally{clearTimeout(timer);}
      window.notifyManagerFilesChanged?.('microchat');
    }
    if(generation!==syncGeneration)throw new Error('登录会话已变化');
    const saved=await api(`/${encodeURIComponent(conversationId)}/messages`,{
      timeoutMs:30000,signal,...body({body:text,attachment_id:attempt.attachmentId,reply_to_id:replyId,client_id:attempt.clientId}),
    });
    if(!Number.isSafeInteger(saved.message_id)||saved.message_id<=0)throw new Error('未收到消息保存确认，请重试');
    if(sendAttempts.get(conversationId)===attempt)sendAttempts.delete(conversationId);
    return {...saved,attachmentId:attempt.attachmentId};
  }

  function animateSendButton(button){
    if(!button||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
    const plane=button.querySelector('svg'),label=button.querySelector('span');
    for(const part of [plane,label]){
      for(const animation of part.getAnimations())animation.cancel();
    }
    const distance=button.offsetWidth;
    const options={duration:480,fill:'backwards'};
    plane.animate([
      {transform:'translateX(0)',easing:'ease-in'},
      {transform:`translateX(${distance}px)`,opacity:1,offset:.42},
      {transform:`translateX(${distance}px)`,opacity:0,offset:.43},
      {transform:`translateX(-${distance}px)`,opacity:0,offset:.44},
      {transform:`translateX(-${distance}px)`,opacity:1,offset:.45,easing:'ease-out'},
      {transform:'translateX(0)'}
    ],options);
    label.animate([{opacity:0},{opacity:0,offset:.8},{opacity:1}],options);
  }

  async function sendMessage(event){
    if(!state.current)return notify('请先选择或创建会话');
    if(state.sending)return notify(state.llmStreaming?state.replyStatus:'正在等待消息保存确认');
    const conversationId=state.current,abao=isAbaoConversation(conversationId),input=$('wichat-input'),draft=input.value,text=draft.trim(),pending=state.pending,pendingConversationId=state.pendingConversationId,replyId=state.reply?.id||null;
    if(!text&&!pending)return;
    if(!pendingMatchesConversation(pending,pendingConversationId,conversationId))return notify('待发送附件属于其他会话，请返回原会话发送或移除附件');
    if(abao&&pending)return notify('A宝目前暂不支持附件提问');
    if(state.modelMode==='search'&&pending)return notify('查询检索模式暂不支持同时发送附件，请先移除附件');
    if(state.modelMode&&pending?.length>1)return notify('大模型模式只支持一个附件，请移除多余附件');
    if((state.modelMode||abao)&&!text)return notify('请输入要询问大模型的内容');
    if(event?.type==='click')animateSendButton(event.currentTarget);
    if(state.modelMode||abao){
      const question=text;
      input.value='';state.draftByConversation.delete(conversationId);if(input.dispatchEvent)input.dispatchEvent(new Event('input',{bubbles:true}));
      state.sending=true;state.llmStreaming=true;state.messageRefreshSequence++;
      state.replyStatus='正在等待消息保存确认';
      input.placeholder=state.replyStatus;
      const aiClientId=crypto.randomUUID?.()||`${Date.now()}-${Math.random()}`;
      let tempUserId=null,tempAiId=null,aiMsg=null,full='',userPersisted=false;const startedAt=performance.now();let firstTextAt=null,lastTextAt=null;const streamRender={timer:0,text:''};
      const controller=new AbortController(),abortRun=()=>controller.abort();
      state.llmAbort=abortRun;$('wichat-stop').hidden=false;
      let idleTimer=null,totalTimer=null,timedOut=false;
      const touch=()=>{clearTimeout(idleTimer);idleTimer=setTimeout(()=>{timedOut=true;controller.abort();},90000);};
      try{
        const replyMeta=state.reply?{message_id:state.reply.id,sender:state.reply.sender,sender_name:state.reply.sender,body:state.reply.body,attachment_name:''}:null;
        const nowStr=new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
        tempUserId='local-u-'+Date.now()+'-'+Math.random().toString(36).slice(2,7);
        const u=state.user||{};
        const userMsg={id:tempUserId,sender:u.username||'',full_name:u.full_name||'',avatar_mode:u.avatar_mode,avatar_preset:u.avatar_preset,avatar_file_id:u.avatar_file_id,kind:'normal',body:question,mine:true,loading:false,created_at:nowStr,attachment_id:null,forward_meta:null,reply_meta:replyMeta};
        tempAiId='local-ai-'+Date.now()+'-'+Math.random().toString(36).slice(2,7);
        const abaoPeer=abao?(state.conversations.find(item=>item.id===conversationId)?.avatar_users||[]).find(person=>person.username!==state.user?.username):null;
        aiMsg={id:tempAiId,sender:abaoPeer?.username||state.user?.username||'',full_name:abao?(abaoPeer?.full_name||'A宝'):'AI助手',avatar_mode:abaoPeer?.avatar_mode,avatar_preset:abaoPeer?.avatar_preset,avatar_file_id:abaoPeer?.avatar_file_id,kind:abao?'normal':'llm',mode:abao?'abao':state.modelMode==='search'?'search':'llm',body:'',llm_answer:'',mine:false,loading:true,created_at:nowStr,attachment_id:null,forward_meta:null,reply_meta:replyMeta};
        state.sendingMessageId=tempUserId;state.messages=[...state.messages,userMsg,aiMsg];renderMessages(state.messages,true);
        if(typeof requestAnimationFrame==='function')await new Promise(resolve=>requestAnimationFrame(resolve));
        const userSaved=await saveOutgoingMessage(conversationId,question,replyId,pending?.[0],controller.signal);if(state.llmAbort!==abortRun)return;userPersisted=true;
        state.replyStatus=abao?'已发送，A宝正在回复':'已发送，正在等待模型回复';
        input.placeholder=state.replyStatus;
        const attachmentId=userSaved.attachmentId;
        const uIdx=state.messages.findIndex(m=>m.id===tempUserId);
        if(uIdx>=0){state.messages=state.messages.map((m,i)=>i===uIdx?{...m,id:userSaved.message_id??tempUserId,attachment_id:attachmentId}:m);syncPersistedSendingMessage(tempUserId,state.messages[uIdx]);}
        if(pending)replacePendingFiles([],conversationId);
        touch();totalTimer=setTimeout(()=>{timedOut=true;controller.abort();},300000);
        let response=null;
        const mode=abao?'llm':state.modelMode;
        try{
          const url=abao?`/myai/apijson/manager/wichat/${encodeURIComponent(conversationId)}/abao`:mode==='search'?'/myai/apijson/sessions/chat/stream':`/myai/apijson/manager/wichat/${encodeURIComponent(conversationId)}/llm`;
          const wichatQuote=replyId?{conversation_id:conversationId,message_id:replyId}:undefined;
          const payload=abao?abaoAnswerPayload(conversationId,userSaved.message_id):mode==='search'?{session_id:`wichat-${encodeURIComponent(state.user?.username||'')}-${conversationId}`,session_name:state.conversations.find(item=>item.id===conversationId)?.title||'WiChat对话',name_code:state.user?.username,mode:'search',content:question,wichat_quote:wichatQuote}:{prompt:question,context:replyMeta?.body||'',reply_to_id:replyId,attachment_message_id:attachmentId?userSaved.message_id:undefined};
          response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},credentials:'same-origin',body:JSON.stringify(payload),signal:controller.signal});
        }catch(e){throw e;}
        if(response&&!response.ok){const err=await response.json().catch(()=>({error:'大模型调用失败'}));throw new Error(err.error||'大模型调用失败');}
        if(response){
          await readSseStream(response,(event,data)=>{
            if(event==='delta'){if(data.content){touch();const now=performance.now();if(firstTextAt===null)firstTextAt=now;lastTextAt=now;}full+=(data.content||'');aiMsg.body=full;streamRender.text=full;scheduleLlmStreamRender(aiMsg,streamRender);}
            else if(event==='replace'){if(data.content&&data.content!==full){touch();const now=performance.now();if(firstTextAt===null)firstTextAt=now;lastTextAt=now;}full=data.content||full;aiMsg.body=full;streamRender.text=full;scheduleLlmStreamRender(aiMsg,streamRender);}
            else if(event==='usage'){aiMsg.token_usage=data;}
            else if(event==='done'){aiMsg.token_usage=data.token_usage||aiMsg.token_usage;aiMsg.elapsed_seconds=data.elapsed_seconds;aiMsg.generation_seconds=data.generation_seconds;aiMsg.sql_stats=data.sql_stats;aiMsg.rag_stats=data.rag_stats;aiMsg.rag_references=data.rag_references;aiMsg.mode=mode;if(abao&&data.answer_message_id){aiMsg.answerMessageId=data.answer_message_id;if(data.follow_up)aiMsg.kind='abao_follow';else if(data.knowledge_lookup_failed)aiMsg.kind='abao_rag_err';else if(data.general_answer)aiMsg.kind='abao_general';}}
            else if(event==='error'){throw new Error(data.message||'大模型调用失败');}
          });
        }
        clearTimeout(idleTimer);clearTimeout(totalTimer);
        if(aiMsg.elapsed_seconds==null)aiMsg.elapsed_seconds=((performance.now()-startedAt)/1000).toFixed(2);
        if(aiMsg.generation_seconds==null&&firstTextAt!==null)aiMsg.generation_seconds=((lastTextAt-firstTextAt)/1000).toFixed(3);
        if(streamRender.text)flushLlmStreamRender(aiMsg,streamRender);
        aiMsg.loading=false;aiMsg.body=full||'(大模型未返回内容)';
        const aiSaved=abao?null:await api(`/${encodeURIComponent(conversationId)}/messages`,{timeoutMs:30000,...body({body:aiMsg.body,kind:'llm',client_id:aiClientId})});
        if(state.llmAbort!==abortRun)return;
        const aIdx=state.messages.findIndex(m=>m.id===tempAiId);
        if(aIdx>=0)state.messages=state.messages.map((m,i)=>i===aIdx?{...m,id:abao?aiMsg.answerMessageId||tempAiId:aiSaved.message_id??tempAiId,loading:false}:m);
        renderMessages(state.messages,true);
        if(input.value)state.draftByConversation.set(conversationId,input.value);else state.draftByConversation.delete(conversationId);
        updateModelChip();
        if(state.reply?.id===replyId){state.reply=null;$('wichat-replying').hidden=true;}
      }catch(e){
        if(state.llmAbort!==abortRun)return;
        clearTimeout(idleTimer);clearTimeout(totalTimer);controller.abort();
        if(aiMsg){if(aiMsg.elapsed_seconds==null)aiMsg.elapsed_seconds=((performance.now()-startedAt)/1000).toFixed(2);if(aiMsg.generation_seconds==null&&firstTextAt!==null)aiMsg.generation_seconds=((lastTextAt-firstTextAt)/1000).toFixed(3);}
        if(!userPersisted&&!input.value){input.value=draft;if(input.dispatchEvent)input.dispatchEvent(new Event('input',{bubbles:true}));}
        if(userPersisted&&aiMsg&&full&&!abao){aiMsg.body=full;aiMsg.loading=false;
          if(streamRender.text)flushLlmStreamRender(aiMsg,streamRender);
          const aIdx=state.messages.findIndex(m=>m.id===tempAiId);
          if(aIdx>=0&&aiMsg&&aiMsg.body){try{const aiSaved=await api(`/${encodeURIComponent(conversationId)}/messages`,{timeoutMs:30000,...body({body:aiMsg.body,kind:'llm',client_id:aiClientId})});if(state.llmAbort!==abortRun)return;state.messages=state.messages.map((m,i)=>i===aIdx?{...m,id:aiSaved.message_id??tempAiId,loading:false}:m);}catch(_){}}
          else if(aIdx>=0)state.messages=state.messages.filter(m=>m.id!==tempAiId);
          renderMessages(state.messages,true);
        }else{
          if(tempUserId&&!userPersisted)state.messages=state.messages.filter(m=>m.id!==tempUserId);
          if(tempAiId)state.messages=state.messages.filter(m=>m.id!==tempAiId);
          renderMessages(state.messages,true);
        }
        notify(timedOut?'大模型长时间未响应或生成超时，请稍后重试':e.name==='AbortError'?'已停止生成':e.message);
      }finally{clearTimeout(idleTimer);clearTimeout(totalTimer);controller.abort();if(streamRender.timer){clearTimeout(streamRender.timer);streamRender.timer=0;}if(state.llmAbort===abortRun){state.sendingMessageId=null;state.sending=false;state.llmStreaming=false;state.llmAbort=null;state.modelMode=false;$('wichat-stop').hidden=true;updateModelChip();needsReconcile=true;void refresh(true,false,true);}}
      return;
    }
    const generation=syncGeneration;
    state.sending=true;
    let savedAny=false;
    try{
      const files=pending||[null];
      for(let i=0;i<files.length;i++){
        const saved=await saveOutgoingMessage(conversationId,i===0?text:'',i===0?replyId:null,files[i]);
        if(generation!==syncGeneration)return;
        savedAny=true;
        state.sendingMessageId=saved.message_id;
        if(i===0&&state.current===conversationId){
          if(input.value===draft){input.value='';state.draftByConversation.delete(conversationId);}else state.draftByConversation.set(conversationId,input.value);
          if(state.reply?.id===replyId){state.reply=null;$('wichat-replying').hidden=true;}
        }
        if(pending)replacePendingFiles(files.slice(i+1),conversationId);
      }
    }catch(error){
      if(generation===syncGeneration)notify(error.message);
    }finally{
      if(generation===syncGeneration){
        state.sending=false;
        if(savedAny)void refresh(true,true);
      }
    }
  }
  async function loadMembersForCurrent(){
    const conversationId=state.current,c=state.conversations.find(x=>x.id===conversationId);
    if(c&&c.kind==='group'){try{const {members}=await api(`/${encodeURIComponent(conversationId)}/members`);if(state.current!==conversationId)return;state.mentionMembers=members||[];if(!state.mentionMembers.some(member=>member.username==='abao'))state.mentionMembers.unshift({username:'abao',full_name:'A宝'});}catch(_){if(state.current!==conversationId)return;state.mentionMembers=[];}}else state.mentionMembers=[];
  }
  function trimWichatLink(raw){
    let url=String(raw||'');
    const closers={')':'(',']':'[','}':'{'};
    while(url){
      const last=url.slice(-1);
      if(/[.,:!?，。！？、"'”’]/.test(last)){url=url.slice(0,-1);continue;}
      const opener=closers[last];
      if(opener&&url.split(last).length>url.split(opener).length){url=url.slice(0,-1);continue;}
      break;
    }
    return url;
  }
  function wichatLinkMarkup(url){
    return `<a class="wichat-message-link" href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`;
  }
  function hydrateWichatLinks(root){
    if(!root?.querySelectorAll)return;
    root.querySelectorAll('a[href]').forEach(link=>{
      const href=link.getAttribute('href')||'';
      if(!/^https?:\/\//i.test(href))return;
      let parsed=null;
      try{parsed=new URL(href,location.href);}catch(_){return;}
      if(parsed.protocol!=='http:'&&parsed.protocol!=='https:')return;
      link.target='_blank';link.rel='noopener noreferrer';link.classList.add('wichat-message-link');
    });
  }
  function renderBodyHtml(body){
    const text=String(body||'').trim();
    const emojiOnly=text&&/^(?:\p{Extended_Pictographic}(?:[\uFE0E\uFE0F]|\p{Emoji_Modifier})*(?:\u200D\p{Extended_Pictographic}(?:[\uFE0E\uFE0F]|\p{Emoji_Modifier})*)*|\p{Regional_Indicator}{2}|[0-9#*]\uFE0F?\u20E3|\s)+$/u.test(text);
    if(emojiOnly)return `<span class="wichat-message-emoji">${esc(text)}</span>`;
    const mentionize=html=>{
      const members=state.mentionMembers.length?state.mentionMembers:[state.user].filter(Boolean);
      const names=members.flatMap(m=>[m.username,m.full_name].filter(Boolean).map(name=>esc(name)));
      if(names.length){
        const pattern=[...new Set(names)].sort((a,b)=>b.length-a.length).map(n=>n.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|');
        html=html.replace(new RegExp('@('+pattern+')(?![\\p{L}\\p{N}_])','gu'),(match,name)=>{const matches=members.filter(item=>esc(item.username)===name||esc(item.full_name)===name),member=matches[0],self=matches.length===1&&member.username===state.user?.username;return `<span class="wichat-mention${self?' wichat-mention-self':''}">@${esc(member?.full_name||name)}</span>`;});
      }else{
        html=html.replace(/@(?!所有人(?![\p{L}\p{N}_]))([^\s@]{1,64})/gu,'<span class="wichat-mention">@$1</span>');
      }
      html=html.replace(/@所有人(?![\p{L}\p{N}_])/gu,'<span class="wichat-mention wichat-mention-all">@所有人</span>');
      return html;
    };
    const escaped=esc(body||'');
    const pattern=/https?:\/\/[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+/gi;
    let result='',cursor=0;
    for(const match of escaped.matchAll(pattern)){
      const raw=match[0],url=trimWichatLink(raw);
      if(!url)continue;
      result+=mentionize(escaped.slice(cursor,match.index));
      result+=wichatLinkMarkup(url);
      result+=raw.slice(url.length);
      cursor=match.index+raw.length;
    }
    result+=mentionize(escaped.slice(cursor));
    return result;
  }
  function stripRetiredGameLink(body){
    return body.replace(/ 今天的小游戏：\[[^\]\n]+\]\(\/myai\/manager\/abao-games\/[^)\n]+\)$/, '');
  }
  function renderAbaoBodyHtml(body){
    const allowedViews=new Set(['dashboard','chat','agent-studio','workflow','template','knowledge-base','vector','files','data-distribution','common-tools','database-workbench','tools','help','app-config','users']);
    const text=String(body||''),pattern=/\[快速打开：([^\]\n]{1,80})\]\(\/myai\/manager\?view=([a-z-]+)\)/g;
    let markerPrefix='JXAIABAOJUMP';while(text.includes(markerPrefix))markerPrefix+='X';
    const jumps=[];
    const markdown=text.replace(pattern,(match,label,view)=>{if(!allowedViews.has(view))return match;const marker=`${markerPrefix}${jumps.length}TOKEN`;jumps.push(`<button type="button" class="wichat-abao-jump" data-abao-view="${view}">快速打开：${esc(label)}</button>`);return marker;});
    let html=renderManagerMarkdown(markdown);
    jumps.forEach((button,index)=>{html=html.replace(`${markerPrefix}${index}TOKEN`,button);});
    return html;
  }
  function renderLlmAnswer(m){
    if(m.loading&&!(m.llm_answer||m.body))return '<div class="chat-bubble wichat-ai-loading"><span class="wichat-ai-loading-label">思考中</span><span class="wichat-typing-dots"></span></div>';
    const answer=m.llm_answer||m.body||'';
    return renderManagerChatBubble(answer);
  }
  function updateModelChip(){
    const input=$('wichat-input'),chip=$('wichat-model-chip'),memoryOpen=$('abao-memory-open');
    if(!chip||!input)return;
    const abao=isAbaoConversation();
    chip.hidden=abao||!state.modelMode;
    if(memoryOpen)memoryOpen.hidden=!abao;
    const knowledgeOpen=$('abao-knowledge-open');
    if(knowledgeOpen)knowledgeOpen.hidden=!abao;
    const clearContext=$('abao-context-clear');
    if(clearContext)clearContext.hidden=!abao;
    const label=chip.querySelector('.wichat-model-detail');
    if(label)label.textContent=state.modelMode==='search'?'查询检索':'直接回答';
    input.placeholder=state.llmStreaming?state.replyStatus:abao?'向A宝提问，或说“帮我记住……”保存记忆':composeHint;
    const modeMenu=$('wichat-mode-menu');if(abao&&modeMenu)modeMenu.hidden=true;
  }
  async function uploadAbaoKnowledge(event){
    const input=event.currentTarget, file=input.files?.[0], button=$('abao-knowledge-open');
    input.value='';
    if(!file||button.disabled||!isAbaoConversation())return;
    button.disabled=true;
    button.textContent='上传中…';
    try{
      const form=new FormData();
      form.append('file',file);
      const {task_id,file:sourceFile}=await api('/abao/knowledge/upload',{method:'POST',body:form,uploadProgress:{anchor:$('wichat-pending'),label:file.name}});
      if(!task_id)throw new Error('服务端未返回导入任务');
      document.dispatchEvent(new Event('abao-knowledge-changed'));
      button.textContent='知识消化中';
      const targetCollection=sourceFile?.collection_name;
      notify(targetCollection?`知识消化中 · ${targetCollection}`:'知识消化中');
      let task;
      do{
        await new Promise(resolve=>setTimeout(resolve,1500));
        task=await api('/abao/knowledge/status',{...body({task_id}),timeoutMs:15000});
      }while(task.status==='queued'||task.status==='processing');
      if(task.status!=='completed')throw new Error(task.error||'文档入库失败');
      const savedCollection=task.collection_name||targetCollection;
      notify(savedCollection?`知识消化完成，已存入 ${savedCollection}`:'知识消化完成');
    }catch(error){
      notify('投喂知识失败：'+error.message);
    }finally{
      button.disabled=false;
      button.textContent='投喂知识';
      document.dispatchEvent(new Event('abao-knowledge-changed'));
    }
  }
  function onComposeInput(){
    const input=$('wichat-input');
    if(!$('wichat-mode-menu').hidden)closeModelModeMenu();
    if(!isAbaoConversation()&&input.value==='/'&&input.selectionStart===1&&input.selectionEnd===1){input.value='';showModelModeMenu();return;}
    const pos=input.selectionStart,before=input.value.slice(0,pos),at=before.lastIndexOf('@');
    if(at<0){closeAtMenu();updateModelChip();return;}
    const prev=at>0?before[at-1]:' ';
    if(prev&&!/\s/.test(prev)){closeAtMenu();updateModelChip();return;}
    const between=before.slice(at+1);
    if(/\s/.test(between)){closeAtMenu();updateModelChip();return;}
    const query=between.toLowerCase();
    const members=state.mentionMembers.filter(m=>{const n=(m.full_name||m.username).toLowerCase(),u=m.username.toLowerCase();return n.includes(query)||u.includes(query);});
    members.sort((a,b)=>Number(b.username==='abao')-Number(a.username==='abao'));
    const allOption=state.conversations.find(item=>item.id===state.current)?.kind==='group'&&'所有人'.includes(query)?[{username:'__all__',full_name:'所有人'}]:[];
    if(!members.length&&!allOption.length){closeAtMenu();updateModelChip();return;}
    state.atOpen=true;state.atResults=[...allOption,...members].slice(0,8);state.atActive=0;state.atAtPos=at;renderAtMenu();
    updateModelChip();
  }
  function updateModelModeOptionState(){const options=[...$('wichat-mode-menu').querySelectorAll('[data-model-mode]')];options.forEach((option,index)=>{const selected=index===state.modelModeIndex;option.classList.toggle('is-active',selected);option.setAttribute('aria-checked',String(selected));});}
  function showModelModeMenu(){const menu=$('wichat-mode-menu');menu.hidden=false;state.modelModeIndex=0;updateModelModeOptionState();menu.querySelectorAll('[data-model-mode]')[state.modelModeIndex]?.focus();}
  function closeModelModeMenu(returnFocus=false){const menu=$('wichat-mode-menu');menu.hidden=true;if(returnFocus)$('wichat-input').focus();}
  function selectModelMode(mode){state.modelMode=mode;closeModelModeMenu(true);updateModelChip();}
  function onModelModeKeydown(event){
    const menu=$('wichat-mode-menu');if(menu.hidden)return false;
    const options=[...menu.querySelectorAll('[data-model-mode]')];if(!options.length)return false;
    const focused=options.indexOf(document.activeElement),index=focused>=0?focused:state.modelModeIndex;
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      event.preventDefault();state.modelModeIndex=(index+(event.key==='ArrowDown'?1:options.length-1))%options.length;updateModelModeOptionState();options[state.modelModeIndex].focus();return true;
    }
    if(event.key==='Escape'){event.preventDefault();closeModelModeMenu(true);return true;}
    if(event.key==='Enter'||event.key===' '){event.preventDefault();selectModelMode(options[index].dataset.modelMode);return true;}
    return false;
  }
  function onComposeKeydown(e){
    const input=$('wichat-input');
    if(e.key==='Enter'&&(e.isComposing||e.keyCode===229))return;
    if(onModelModeKeydown(e))return;
    if(!isAbaoConversation()&&e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!input.value&&input.selectionStart===0&&input.selectionEnd===0){e.preventDefault();showModelModeMenu();return;}
    if(e.key==='Backspace'&&state.pending&&!input.value&&input.selectionStart===0&&input.selectionEnd===0){e.preventDefault();removePendingFile(state.pending.length-1);return;}
    if(e.key==='Backspace'&&state.modelMode&&input.selectionStart===0&&input.selectionEnd===0){state.modelMode=false;updateModelChip();return;}
    if(e.key==='Escape'&&typeof state.llmAbort==='function'){e.preventDefault();state.llmAbort();return;}
    if(state.atOpen&&state.atResults.length){
      if(e.key==='ArrowDown'){e.preventDefault();state.atActive=(state.atActive+1)%state.atResults.length;renderAtMenu();return;}
      if(e.key==='ArrowUp'){e.preventDefault();state.atActive=(state.atActive-1+state.atResults.length)%state.atResults.length;renderAtMenu();return;}
      if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();const m=state.atResults[state.atActive];if(m)selectAtMember(m.username);return;}
      if(e.key==='Escape'){e.preventDefault();closeAtMenu();return;}
    }
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();sendMessage();}
  }
  function selectAtMember(username){
    const input=$('wichat-input'),pos=input.selectionStart,val=input.value;
    const before=val.slice(0,state.atAtPos),after=val.slice(pos);
    const member=username==='__all__'?null:state.mentionMembers.find(item=>item.username===username),insert=`@${username==='__all__'?'所有人':member?.full_name||username} `;
    input.value=before+insert+after;
    const caret=before.length+insert.length;
    input.setSelectionRange(caret,caret);
    closeAtMenu();input.focus();
  }
  function renderAtMenu(){
    const menu=$('wichat-at-menu');if(!menu)return;
    if(!state.atOpen){menu.hidden=true;return;}
    menu.innerHTML=state.atResults.map((m,i)=>{
      const badge=m.username==='abao'?'<span class="wichat-item-badge">AI智能助手</span>':'';
      return `<button type="button" role="option" class="${i===state.atActive?'active':''}" data-at-username="${esc(m.username)}">${avatarMarkup(m,'wichat-contact-avatar')}<span class="wichat-at-name">${esc(m.full_name||m.username)}</span>${badge}</button>`;
    }).join('');
    menu.hidden=false;
    const input=$('wichat-input'),rect=input.getBoundingClientRect();
    menu.style.left=rect.left+'px';menu.style.top=Math.max(8,rect.top-menu.offsetHeight-6)+'px';menu.style.minWidth=Math.min(280,rect.width)+'px';
  }
  function closeAtMenu(){state.atOpen=false;state.atResults=[];state.atActive=0;const menu=$('wichat-at-menu');if(menu)menu.hidden=true;}
  function replacePendingFiles(files,conversationId=state.current){
    const pending=files.length?files:null;
    if(pending)state.pendingByConversation.set(conversationId,pending);else state.pendingByConversation.delete(conversationId);
    if(state.current!==conversationId)return;
    state.pending=pending;
    state.pendingConversationId=pending?conversationId:'';
    renderPending(state.pending);
  }
  function removePendingFile(index){
    if(state.sending)return notify('消息正在发送，请稍候再更改待发送文件');
    replacePendingFiles(state.pending.filter((_,i)=>i!==index));
    $('wichat-input').focus();
  }
  function addPendingFiles(files){
    if(!files.length)return;
    if(state.sending)return notify('消息正在发送，请稍候再更改待发送文件');
    if(!state.current)return notify('请先选择会话，再添加待发送文件或截图');
    const accepted=files.filter(file=>file.size<=attachmentMaxBytes);
    const pending=state.pending||[];
    const room=10-pending.length;
    if(accepted.length)replacePendingFiles([...pending,...accepted.slice(0,room)]);
    const notices=[];
    if(accepted.length>room)notices.push('一次最多添加10个附件');
    if(notices.length)notify(notices.join('；'));
    $('wichat-input').focus();
    const oversized=files.filter(file=>file.size>attachmentMaxBytes);
    if(oversized.length)void offerDirectTransfer(oversized).catch(error=>notify(error.message));
  }
  async function offerDirectTransfer(files){
    if(transferPromptOpen)return;
    const conversationId=state.current,username=state.user?.username;
    const conversation=state.conversations.find(item=>item.id===conversationId);
    if(conversation?.kind==='group')return notify('群聊不支持发送超过256 MiB的文件，请改用私聊发送');
    if(!conversation||conversation.is_abao||conversation.is_dissolved||conversation.is_retired_direct){
      return notify('该会话不支持超过256 MiB的文件直连');
    }
    if(!transfers?.supported())return notify('当前浏览器不支持大文件直连，请使用支持该功能的Chrome或Edge');
    if(transfers.busy())return notify('请先结束或关闭当前直传');
    const eligible=files.filter(file=>file.size<=WiChatTransferData.MAX_SIZE);
    if(!eligible.length)return notify('单个直连文件不能超过8 GiB');
    const file=eligible[0];
    const extra=files.length>1?'<p>一次只能直连一个文件。其余大文件请稍后重新选择。</p>':'';
    transferPromptOpen=true;
    try{
      const form=await showDialog('文件超过256 MiB，改用直连？',
        '<div class="wichat-transfer-notice"><b>'+esc(file.name)+'</b>'+
        '<ul><li>双方保持管理台在线。接收方校验后自动下载。</li>'+
        '<li>需要「另存为」时，请开启浏览器的下载位置询问。</li>'+
        '<li>文件不经过服务器，断线后需重试。</li></ul>'+extra+'</div>', '直连');
      if(form&&username===state.user?.username&&conversationId===state.current&&!$('wichat-window').hidden){
        transfers.send(conversationId,file);
      }
    }finally{transferPromptOpen=false;}
  }
  const captureShortcutKey=()=>`wichat.capture.shortcut:${state.user?.username||'anonymous'}`;
  function currentCaptureShortcut(){try{return localStorage.getItem(captureShortcutKey())||'Ctrl+Alt+A';}catch(_){return 'Ctrl+Alt+A';}}
  function shortcutFromEvent(event){
    if(!event.key||['Control','Alt','Shift','Meta'].includes(event.key))return '';
    const modifiers=[];if(event.ctrlKey)modifiers.push('Ctrl');if(event.altKey)modifiers.push('Alt');if(event.shiftKey)modifiers.push('Shift');if(event.metaKey)modifiers.push('Meta');
    if(!modifiers.length)return '';
    const key=event.key.length===1?event.key.toUpperCase():event.key===' ' ? 'Space' : event.key;
    return [...modifiers,key].join('+');
  }
  function matchesCaptureShortcut(event,shortcut=currentCaptureShortcut()){
    const parts=shortcut.split('+'),key=parts.pop();
    return event.key?.toLowerCase()===(key==='Space'?' ':key).toLowerCase()&&Boolean(event.ctrlKey)===parts.includes('Ctrl')&&Boolean(event.altKey)===parts.includes('Alt')&&Boolean(event.shiftKey)===parts.includes('Shift')&&Boolean(event.metaKey)===parts.includes('Meta');
  }
  function canDispatchCaptureShortcut(event){
    const target=event.target,editing=target?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="textbox"]');
    const modalOpen=document.querySelector('[aria-labelledby="managerSessionTitle"],#wichat-dialog-backdrop:not([hidden]),#wichat-file-preview:not([hidden]),#managerFilePreview[open],#wichat-capture-settings:not([hidden]),.screen-shot-scroll');
    return !event.isComposing&&event.keyCode!==229&&!editing&&!modalOpen&&matchesCaptureShortcut(event);
  }
  function trapCaptureSettingsFocus(event){
    const panel=$('wichat-capture-settings');
    if(event.key!=='Tab'||!panel||panel.hidden)return false;
    const items=[...panel.querySelectorAll('input:not([disabled]),button:not([disabled])')];
    if(!items.length)return false;
    const first=items[0],last=items[items.length-1],active=document.activeElement;
    if(event.shiftKey&&(active===first||!panel.contains(active))){event.preventDefault();last.focus();return true;}
    if(!event.shiftKey&&(active===last||!panel.contains(active))){event.preventDefault();first.focus();return true;}
    return false;
  }
  function hideCaptureChrome(hideWindow){
    if(!hideWindow)return ()=>{};
    globalThis.WiChatWindowMotion?.settle();
    const nodes=[$('wichat-window'),$('wichat-pet')].filter(Boolean),saved=nodes.map(node=>({node,hidden:node.hidden,style:node.style.cssText})),active=document.activeElement,x=scrollX,y=scrollY;
    nodes.forEach(node=>{node.hidden=true;node.style.cssText+=';display:none!important';});
    return ()=>{saved.forEach(item=>{item.node.style.cssText=item.style;item.node.hidden=item.hidden;});scrollTo(x,y);active?.focus?.({preventScroll:true});};
  }
  function syncCaptureShortcutUi(){
    const shortcut=currentCaptureShortcut(),button=$('wichat-screenshot'),input=$('wichat-capture-shortcut');
    if(button)button.title=`屏幕/窗口截图（${shortcut}）`;if(input&&!input.matches(':focus'))input.value=shortcut;
  }
  function captureSettings(show){
    const panel=$('wichat-capture-settings');if(!panel)return;
    if(show){captureSettingsTrigger=document.activeElement;syncCaptureShortcutUi();panel.hidden=false;$('wichat-capture-shortcut')?.focus();}
    else{panel.hidden=true;const input=$('wichat-capture-shortcut');if(input)input.value=currentCaptureShortcut();syncCaptureShortcutUi();restoreCaptureSettingsFocus(captureSettingsTrigger,$('wichat-screenshot-options'),$('wichat-screenshot-menu'));captureSettingsTrigger=null;}
  }
  let captureSettingsTrigger=null;
  function focusCaptureMenuItem(menu,item){
    const items=[...menu.querySelectorAll('[role="menuitem"]')];
    items.forEach(candidate=>{candidate.tabIndex=candidate===item?0:-1;});
    item?.focus();
  }
  function restoreCaptureSettingsFocus(trigger,menu,button){
    if(!trigger||!menu||!button)return;
    menu.hidden=false;button.setAttribute('aria-expanded','true');focusCaptureMenuItem(menu,trigger);
  }
  function captureMenuFocusIndex(key,currentIndex,itemCount){
    if(itemCount<1)return -1;
    if(key==='Home')return 0;
    if(key==='End')return itemCount-1;
    if(key==='ArrowDown')return (currentIndex+1+itemCount)%itemCount;
    if(key==='ArrowUp')return (currentIndex<=0?itemCount-1:currentIndex-1);
    return -1;
  }
  function closeScreenshotMenu(focus=false){const menu=$('wichat-screenshot-options'),button=$('wichat-screenshot-menu');if(!menu)return;const wasOpen=!menu.hidden;menu.hidden=true;button?.setAttribute('aria-expanded','false');if(focus&&wasOpen)button?.focus();}
  function toggleScreenshotMenu(){const menu=$('wichat-screenshot-options'),button=$('wichat-screenshot-menu');if(!menu||!button)return;const show=menu.hidden;closeScreenshotMenu();if(show){menu.hidden=false;button.setAttribute('aria-expanded','true');focusCaptureMenuItem(menu,menu.querySelector('[role="menuitem"]'));}else button.focus();}
  $('wichat-screenshot-options').addEventListener('keydown',event=>{const items=[...event.currentTarget.querySelectorAll('[role="menuitem"]')],next=captureMenuFocusIndex(event.key,items.indexOf(document.activeElement),items.length);if(next<0)return;event.preventDefault();focusCaptureMenuItem(event.currentTarget,items[next]);});
  function waitForCaptureVideoFrame(video){
    return new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(new Error('等待屏幕画面超时，请重试')),5000);if(video.requestVideoFrameCallback)video.requestVideoFrameCallback(()=>{clearTimeout(timer);resolve();});else requestAnimationFrame(()=>requestAnimationFrame(()=>{clearTimeout(timer);resolve();}));});
  }
  async function capturePageViewport(){
    if(!navigator.mediaDevices?.getDisplayMedia)throw new Error('当前浏览器不支持屏幕/窗口截图');
    let stream=null,video=null;
    try{
      stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false});
      const track=stream.getVideoTracks()[0];if(!track)throw new Error('未选择可用的屏幕或窗口');
      video=document.createElement('video');video.muted=true;video.playsInline=true;
      const metadata=new Promise((resolve,reject)=>{if(video.readyState>=1){resolve();return;}video.addEventListener('loadedmetadata',resolve,{once:true});video.addEventListener('error',reject,{once:true});});
      video.srcObject=stream;await metadata;await video.play();await waitForCaptureVideoFrame(video);
      if(!video.videoWidth||!video.videoHeight)throw new Error('所选窗口没有可用画面');
      const maxPixels=24*1024*1024,ratio=Math.min(1,Math.sqrt(maxPixels/(video.videoWidth*video.videoHeight)));
      const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(video.videoWidth*ratio));canvas.height=Math.max(1,Math.round(video.videoHeight*ratio));
      const context=canvas.getContext('2d',{willReadFrequently:true});if(!context)throw new Error('浏览器无法创建截图画布');
      context.drawImage(video,0,0,canvas.width,canvas.height);context.getImageData(0,0,1,1);
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
      if(!blob)throw new Error('截图图片生成失败');
      return blob;
    }finally{
      video?.pause();if(video)video.srcObject=null;
      stream?.getTracks().forEach(track=>track.stop());
    }
  }
  async function screenshot(options={}){
    if(state.captureInProgress)return notify('截图正在处理，请稍候');
    if(!state.current)return notify('请先选择会话，再截取发送区域');
    if(!beginScreenshotCapture())return notify('截图正在处理，请稍候');
    const conversationId=state.current;
    const screenshotWindow=$('wichat-window');
    const restoreWindowLayer=screenshotWindow?.matches(':popover-open')?()=>{try{if(!screenshotWindow.hidden)screenshotWindow.showPopover?.();}catch(_){}}:()=>{};
    try{screenshotWindow?.hidePopover?.();}catch(_){}
    let restoreChrome=()=>{},sourceImageUrl='',released=false;
    const release=()=>{if(released)return;released=true;restoreChrome();restoreWindowLayer();if(sourceImageUrl)URL.revokeObjectURL(sourceImageUrl);finishScreenshotCapture();};
    try{
      restoreChrome=hideCaptureChrome(Boolean(options.hideWindow));
      const capturedImage=await capturePageViewport();
      restoreChrome();restoreChrome=()=>{};
      if(!window.screenShotPlugin)await window.loadManagerAsset('screenshot');
      sourceImageUrl=URL.createObjectURL(capturedImage);
      new window.screenShotPlugin({
        capture:{source:'image',imageSrc:sourceImageUrl},
        level:1300,
        destroyContainer:true,
        exportOptions:{type:'image/png'},
        completeCallback:async({base64})=>{
          try{
            if(state.current!==conversationId)return notify('当前会话已切换，请重新截图');
            const response=await fetch(base64),blob=await response.blob();
            if(!blob.type.startsWith('image/'))throw new Error('截图格式无效');
            if(blob.size>50*1024*1024)return notify('截图超过50 MiB，请缩小选区后重试');
            const extension=blob.type==='image/jpeg'?'jpg':'png';
            addPendingFiles([new File([blob],`screenshot-${Date.now()}.${extension}`,{type:blob.type})]);$('wichat-input').focus();
          }catch(error){console.error('WiChat screenshot export failed',error);notify('截图生成失败，请重试');}finally{release();}
        },
        closeCallback:release,
        cancelCallback:release,
      });
    }catch(error){
      release();
      if(error?.name==='NotAllowedError'||error?.name==='AbortError')return;
      const name=error?.name||'Error',message=String(error?.message||'').trim();
      console.error('WiChat screenshot capture failed',{name,message,error});
      notify(screenshotFailureMessage(error));
    }
  }
  function closeEmojiPicker(){const picker=$('wichat-emoji-picker');picker.hidden=true;$('wichat-emoji').setAttribute('aria-expanded','false');}
  async function actionMessages(kind){
    const ids=selectedIds();if(!ids.length)return notify("请先勾选消息");
    try{
      if(kind==="favorite"){await setMessageFavorite(ids);state.selected.clear();state.selectionMode=false;renderMessages(state.messages);}
      else if(kind==="hide"){if(!await confirmMessageDeletion(ids.length))return;await hideMessages(ids,{exitSelection:true});}
      else if(kind==="publish"){
        const own=ids.every(id=>state.messages.find(message=>Number(message.id)===Number(id))?.sender===state.user?.username);
        if(!own)return notify('只能发布自己发送的消息');
        if(typeof window.publishKnowledgeFromWiChat!=='function')return notify('知识库发布功能暂不可用');
        const result=await window.publishKnowledgeFromWiChat(state.current,ids);
        const count=Array.isArray(result.items)?result.items.length:ids.length;
        notify(`已发布 ${count} 条消息到知识库，后台正在建立检索内容`);
        state.selected.clear();state.selectionMode=false;renderMessages(state.messages);
      }
      else if(await forwardMessages(ids)){state.selected.clear();state.selectionMode=false;renderMessages(state.messages);}
    }catch(e){notify(e.message);}
  }
  async function submitForward(messageIds,conversationIds,usernames=[]){
    const key=JSON.stringify([messageIds,conversationIds,usernames].map(values=>[...values].sort()));
    const batchId=forwardAttempts.get(key)||newClientId();
    forwardAttempts.set(key,batchId);
    const result=await api('/forward',{timeoutMs:30000,...body({
      message_ids:messageIds,conversation_ids:conversationIds,usernames,batch_id:batchId,
    })});
    if(!Number.isSafeInteger(result.forwarded)||result.forwarded<0)throw new Error('未收到转发确认，请重试');
    if(forwardAttempts.get(key)===batchId)forwardAttempts.delete(key);
    return result.forwarded;
  }
  async function forwardMessages(ids){
    const data=await api('/forward-targets'),contacts=data.contacts||[],groups=data.groups||[];
    const userChoices=contacts.map(contact=>`<label class="wichat-dialog-option" data-target-label="${esc(`${contact.full_name||''} ${contact.username}`.toLowerCase())}"><input type="checkbox" name="target_users" value="${esc(contact.username)}">${avatarMarkup(contact,'wichat-contact-avatar')}<span>${esc(managerUserDisplayName(contact))}</span></label>`).join('');
    const groupChoices=groups.map(group=>`<label class="wichat-dialog-option" data-target-label="${esc((group.title||'讨论组').toLowerCase())}"><input type="checkbox" name="target_groups" value="${esc(group.id)}"><span>讨论组 · ${esc(group.title||'未命名讨论组')}</span></label>`).join('');
    const choices=`${userChoices?'<h4>联系人</h4>'+userChoices:''}${groupChoices?'<h4>我的讨论组</h4>'+groupChoices:''}`;
    const form=await showDialog(ids.length===1?"转发消息":"转发所选消息",`<input class="wichat-dialog-search" type="search" data-target-search placeholder="搜索联系人或讨论组" aria-label="搜索联系人或讨论组"><div class="wichat-dialog-options">${choices||'<div class="wichat-dialog-empty">没有可转发的联系人或讨论组</div>'}</div>`,"转发");
    if(!form)return false;
    const usernames=new FormData(form).getAll('target_users'),conversationIds=new FormData(form).getAll('target_groups');
    if(!usernames.length&&!conversationIds.length){notify("请选择联系人或讨论组");return false;}
    const count=await submitForward(ids,conversationIds,usernames);
    notify(count?`已转发 ${count} 条消息`:'没有转发任何消息');
    return count>0;
  }
  async function showFavorites(){
    if(state.sending)return notify('消息正在发送，请稍候再切换视图');
    try{
      const data=await api('/favorites'),messages=data.messages||[],conversationId=state.current;
      const canSend=Boolean(conversationId)&&!state.conversations.find(conversation=>conversation.id===conversationId)?.is_dissolved;
      const toolbar=messages.length?`<div class="wichat-favorites-toolbar"><label><input type="checkbox" data-favorite-select-all>全选</label><span>已选 <b data-favorite-count>0</b> 条</span></div>`:'';
      const content=messages.length?`<div class="wichat-favorites-list">${toolbar}${messages.map(message=>{
        const sender=message.kind==='llm'?'AI助手':managerUserDisplayName(message.sender,message.full_name);
        const avatar=message.kind==='llm'?avatarMarkup({kind:'llm'}):avatarMarkup(message);
        const bodyHtml=message.kind==='llm'?renderLlmAnswer(message):renderBodyHtml(message.body);
        const attachment=message.attachment_id?`<button type="button" class="wichat-favorite-attachment" data-preview-attachment="${esc(message.attachment_id)}" data-file-name="${esc(message.attachment_name||'聊天附件')}" data-file-type="${esc(message.attachment_type||'')}" data-attachment-expired="${message.attachment_expired?'1':'0'}">${esc(message.attachment_name||'聊天附件')}${message.attachment_expired?' · 文件已过期':''}</button>`:'';
        const unavailable=Boolean(message.attachment_id&&message.attachment_expired);
        return `<article class="wichat-favorite-item"><header><label class="wichat-favorite-select"><input type="checkbox" name="favorite_message" value="${esc(message.id)}" ${unavailable?'disabled title="附件已过期，无法转发"':''}><span>选择</span></label>${avatar}<span>${esc(sender||'未知用户')}</span><time>${esc(message.created_at||'')}</time><button type="button" class="wichat-favorite-remove" data-favorite-remove="${esc(message.id)}">取消收藏</button></header>${bodyHtml?`<div class="wichat-favorite-body">${bodyHtml}</div>`:''}${attachment}</article>`;
      }).join('')}</div>`:'<div class="wichat-dialog-empty">暂无收藏消息</div>';
      const pending=showDialog('我的收藏',content,'发送');
      const dialog=$('wichat-dialog'),submit=dialog.querySelector('.wichat-dialog-submit');
      hydrateWichatLinks(dialog);
      dialog.classList.add('wichat-favorites-dialog');
      const favoriteContent=$('wichat-dialog-content');
      const updateSelection=()=>{if(!dialog.classList.contains('wichat-favorites-dialog'))return;const selected=favoriteContent.querySelectorAll('input[name="favorite_message"]:checked'),count=favoriteContent.querySelector('[data-favorite-count]'),selectAll=favoriteContent.querySelector('[data-favorite-select-all]'),eligible=[...favoriteContent.querySelectorAll('input[name="favorite_message"]:not(:disabled)')];if(count)count.textContent=String(selected.length);submit.disabled=!canSend||!selected.length;submit.textContent=selected.length?`发送 (${selected.length})`:'发送';if(selectAll){selectAll.checked=eligible.length>0&&selected.length===eligible.length;selectAll.indeterminate=selected.length>0&&selected.length<eligible.length;}};
      favoriteContent.onchange=event=>{if(event.target===favoriteContent||event.target.matches('input[name="favorite_message"]'))updateSelection();else if(event.target.matches('[data-favorite-select-all]')){favoriteContent.querySelectorAll('input[name="favorite_message"]:not(:disabled)').forEach(input=>{input.checked=event.target.checked;});updateSelection();}};
      favoriteContent.onclick=async event=>{const remove=event.target.closest('[data-favorite-remove]');if(remove){remove.disabled=true;try{await setMessageFavorite([Number(remove.dataset.favoriteRemove)],true);remove.closest('.wichat-favorite-item').remove();updateSelection();if(!favoriteContent.querySelector('.wichat-favorite-item'))favoriteContent.innerHTML='<div class="wichat-dialog-empty">暂无收藏消息</div>';}catch(error){remove.disabled=false;notify(error.message);}return;}const preview=event.target.closest('[data-preview-attachment]');if(preview)openAttachmentPreview(preview.dataset.previewAttachment,preview.dataset.fileName,preview.dataset.fileType,preview.dataset.attachmentExpired==='1');};
      updateSelection();
      const form=await pending;
      favoriteContent.onclick=null;favoriteContent.onchange=null;dialog.classList.remove('wichat-favorites-dialog');
      if(!form)return;
      const messageIds=new FormData(form).getAll('favorite_message').map(Number);
      if(!messageIds.length||!canSend)return;
      try{const count=await submitForward(messageIds,[conversationId]);if(count&&state.current===conversationId)await refresh(true,true);notify(count?`已发送${count}条收藏消息`:'没有可发送的收藏消息');}catch(error){notify(error.message);}
    }catch(e){notify(e.message);}
  }
  async function editAvatar(username=null){
    if(username&&!state.user?.is_admin)return notify("需要管理员权限");
    const profile=username?state.contacts.find(item=>item.username===username):state.user;
    const currentMode=profile?.avatar_mode||'default';
    const currentPreset=avatarPresets.has(profile?.avatar_preset)?profile.avatar_preset:'';
    const categories=avatarGroups.map(group=>`<section class="wichat-avatar-group"><h4>${esc(group.name)}</h4><div class="wichat-preset-grid">${group.items.map(preset=>`<label class="wichat-preset-card" title="${esc(preset)}"><input type="radio" name="avatar_mode" value="preset:${esc(preset)}" ${currentMode==='preset'&&preset===currentPreset?'checked':''}><img src="${avatarUrl(preset)}" alt="" loading="lazy"><small>${esc(preset.replace('_',' '))}</small></label>`).join('')}</div></section>`).join('');
    const content=`<div class="wichat-avatar-options"><section class="wichat-avatar-group"><h4>默认头像</h4><div class="wichat-preset-grid single"><label class="wichat-preset-card wichat-default-avatar-card" title="恢复默认头像"><input type="radio" name="avatar_mode" value="default" ${currentMode==='default'?'checked':''}>${defaultAvatarMarkup(profile)}<small>默认头像</small></label></div></section>${categories}<section class="wichat-avatar-group"><h4>自定义头像</h4><div class="wichat-avatar-upload-row"><button type="button" class="wichat-avatar-upload-btn" onclick="document.getElementById('wichat-avatar-file').click()">上传头像</button><span id="wichat-avatar-file-name" class="wichat-avatar-file-name"></span><input type="radio" name="avatar_mode" value="custom" id="wichat-avatar-mode-custom" ${currentMode==='custom'?'checked':''}><input type="file" id="wichat-avatar-file" name="file" accept="image/png,image/jpeg,image/webp" hidden onchange="document.getElementById('wichat-avatar-mode-custom').checked=true; const n=this.files[0]?.name||''; document.getElementById('wichat-avatar-file-name').textContent=n;"></div><p class="wichat-avatar-upload-hint">支持PNG / JPEG / WebP，最大2 MiB</p></section></div>`;
    const form=await showDialog(username?`设置${username}的头像`:"设置我的头像",content,"保存");if(!form)return;
    const data=new FormData(form),modeValue=String(data.get("avatar_mode")||'default');
    let mode='default',preset='';
    if(modeValue.startsWith('preset:')){mode='preset';preset=modeValue.slice(7);}
    else if(modeValue==='custom'){mode='custom';}
    const upload=form.querySelector('#wichat-avatar-file');
    if(mode==='custom'&&!upload.files[0])return notify("请选择头像图片");
    const payload=new FormData();payload.append("mode",mode);if(mode==='preset')payload.append("preset",preset);if(mode==='custom')payload.append("file",upload.files[0]);
    await submitAvatar(username,payload);
  }
  async function submitAvatar(username,form){
    try{const suffix=username?`/users/${encodeURIComponent(username)}/avatar`:'/avatar';const response=await fetch(`/myai/apijson/manager/wichat${suffix}`,{method:'POST',credentials:'same-origin',body:form,uploadProgress:form.get('mode')==='custom'?{anchor:$('wichat-pending'),label:'头像图片'}:undefined});const data=await response.json();if(!response.ok)throw new Error(data.error||'头像设置失败');if(!username){state.user={...state.user,...data};state.messages=state.messages.map(message=>message.sender===state.user.username?{...message,avatar_mode:data.avatar_mode,avatar_preset:data.avatar_preset,avatar_file_id:data.avatar_file_id}:message);renderHeaderAvatar();renderMessages(state.messages);}window.renderManagerAccount?.({username:username||state.user.username,...data});notify('头像已更新');state.contacts=[];await ensureContacts();await refresh(true);}catch(e){notify(e.message);}
  }
  function renderHeaderAvatar(){const btn=$('wichat-avatar');if(!btn||!state.user)return;btn.innerHTML=avatarMarkup(state.user,'wichat-avatar');}
  function resetWiChatUserState(){
    void transfers?.close();
    conversationDeleteAnimating=false;
    messageDeleteAnimating=false;
    pendingMessageReflowTops=null;
    stopPolling();listRetryDelay=1500;syncGeneration++;syncCursor=null;needsReconcile=false;syncSupported=true;readPositions.clear();pendingReads.clear();sendAttempts.clear();forwardAttempts.clear();closeGroupDrawer();closeCurrentSearch();state.llmAbort?.();state.contacts=[];state.conversations=[];state.conversationsLoaded=false;state.conversationsLoadError=false;state.sendingMessageId=null;state.current='';state.selected.clear();state.selectionMode=false;state.reply=null;state.pending=null;state.pendingConversationId='';state.pendingByConversation.clear();state.draftByConversation.clear();state.sending=false;state.llmStreaming=false;state.llmAbort=null;state.messageRefreshSequence++;state.favorites=false;state.messages=[];state.hasOlder=false;state.historyLoaded=false;state.loadingOlder=false;state.mentionMembers=[];state.modelMode=false;clearConversationLoading();
    $('wichat-search').value='';$('wichat-input').value='';$('wichat-replying').hidden=true;$('wichat-conversation-title').textContent='选择一个会话';$('wichat-group-manage').hidden=true;
    closeAtMenu();closeUserCard();closeFileMenu();closeConversationMenu();closeQuickMenu();closeEmojiPicker();closeScreenshotMenu();closeAttachmentPreview();$('wichat-stop').hidden=true;renderPending(null);updateModelChip();renderConversations();renderMessages([]);closeWindow(true);
  }
  function stopEvents(){eventSource?.close();eventSource=null;eventReady=false;clearTimeout(eventRetry);eventRetry=0;}
  function startEvents(){
    if(eventSource||!state.user||document.hidden||syncCursor===null||typeof EventSource==='undefined')return;
    const source=new EventSource('/myai/apijson/manager/wichat/events');eventSource=source;
    source.addEventListener('ready',()=>{if(eventSource!==source)return;eventReady=true;needsReconcile=true;refresh(!$('wichat-window').hidden).then(()=>refresh(!$('wichat-window').hidden,false,true));});
    source.addEventListener('changed',()=>{if(eventSource===source)refresh(!$('wichat-window').hidden,false,true);});
    const retry=()=>{if(eventSource!==source)return;stopEvents();startPolling();eventRetry=setTimeout(startEvents,30000);};
    source.onerror=retry;source.addEventListener('unavailable',retry);source.addEventListener('auth-expired',()=>{retry();refresh(false,false,true);});
  }
  function stopPolling(){pollGeneration++;clearTimeout(state.timer);state.timer=null;stopEvents();}
  function startPolling(){
    const generation=++pollGeneration;clearTimeout(state.timer);
    const tick=async()=>{
      if(!state.user||generation!==pollGeneration)return;
      if(!document.hidden)await refresh(!$('wichat-window').hidden,false,true);
      if(state.user&&generation===pollGeneration&&!document.hidden)state.timer=setTimeout(tick,eventReady&&state.conversationsLoaded&&(!state.current||state.historyLoaded||$('wichat-window').hidden)?15000:(!state.conversationsLoaded&&!$('wichat-window').hidden?listRetryDelay:($('wichat-window').hidden?Math.max(15000,pollDelay):pollDelay)));
    };
    state.timer=setTimeout(tick,state.conversationsLoaded?(eventReady?15000:3000):listRetryDelay);
  }
  window.openWiChatInboxMessage = (conversationId, messageId) => {
    if (!state.user || state.sending) return;
    openWindow(false);
    return openSearchMessage(conversationId, messageId);
  };
  window.refreshWiChatInboxUnread = () => { if (state.user) void refreshUnreadOnly().catch(error=>console.warn('WiChat unread refresh failed',error)); };
  window.initWiChat = user => {
    try{window.initAbaoInbox?.(user);}catch(error){diagnoseWiChat('inbox-initialization-failed',{errorType:error?.name||'Error'});}
    const changedUser=state.initialized&&(state.user?.username!==user.username||state.user?.id!==user.id);
    try{
    if(!petLayoutObserver&&typeof MutationObserver==='function'){
      const shell=$('shell');
      if(shell){petLayoutObserver=new MutationObserver(records=>{if(records.some(record=>record.attributeName==='data-layout'))placePet();});petLayoutObserver.observe(shell,{attributes:true,attributeFilter:['data-layout']});}
    }
    }catch(error){petLayoutObserver?.disconnect();petLayoutObserver=null;diagnoseWiChat('layout-observer-failed',{errorType:error?.name||'Error'});}
    if(state.initialized){if(changedUser)resetWiChatUserState();state.user=user;try{transfers?.refresh();}catch(error){diagnoseWiChat('transfer-refresh-failed',{errorType:error?.name||'Error'});}$('wichat-pet').hidden=false;renderHeaderAvatar();placePet();startPolling();refresh(true);return;}
    state.user=user;
    clearTimeout(initializationRetry);initializationRetry=null;
    initializationCleanup=[];
    if($('wichat-pet'))$('wichat-pet').onclick=null;
    if($('wichat-refresh'))$('wichat-refresh').onclick=null;
    diagnoseWiChat('initializing');
    try{
    initWiChatPopoverOverlays();placePet();initDrag();composeHint=$('wichat-input').getAttribute('placeholder')||'';
    $('wichat-pet').hidden=false;syncWiChatPetLayer();
    $('wichat-group').onclick=e=>{e.stopPropagation();showQuickCreateMenu(e.currentTarget);};
    $('wichat-chat-search').onclick=searchCurrentConversation;
    $('wichat-avatar').onclick=()=>editAvatar();
    initListener($('wichat-list'),'dragstart',onListDragStart);
    initListener($('wichat-list'),'dragover',onListDragOver);
    initListener($('wichat-list'),'drop',onListDrop);
    initListener($('wichat-list'),'dragend',onListDragEnd);
    initComposeResize();
    renderHeaderAvatar();
    $('wichat-group-manage').onclick=manageGroup;
    initListener($('wichat-group-drawer'),'input',event=>{if(event.target.id==='wichat-group-member-search')renderGroupMembers(event.target.value);});
    initListener($('wichat-group-drawer'),'dblclick',event=>{if(!event.target.closest('.wichat-group-member-avatar'))return;const member=event.target.closest('[data-group-member-chat]');if(member)openGroupMemberDirectChat(member.dataset.groupMemberChat);});
    initListener($('wichat-group-drawer'),'click',event=>{
      if(event.target.closest('[data-group-drawer-close]'))closeGroupDrawer();
      else if(event.target.closest('[data-group-add]'))addGroupMember();
      else if(event.target.closest('[data-group-remark-save]'))saveGroupRemark();
      else if(event.target.closest('[data-group-leave]'))leaveGroup();
      else{const remove=event.target.closest('[data-group-remove]');if(remove)removeGroupMember(remove.dataset.groupRemove);}
    });
    initListener($('wichat-search-backdrop'),'click',event=>{if(event.target.closest('[data-current-search-close]'))closeCurrentSearch();});
    $('wichat-list').onclick=e=>{const person=e.target.closest('[data-search-user]');if(person){openSearchUser(person.dataset.searchUser);return;}const hit=e.target.closest('[data-search-message]');if(hit){openSearchMessage(hit.dataset.conversationId,hit.dataset.searchMessage);return;}const item=e.target.closest('[data-conversation]');if(item)selectConversation(item.dataset.conversation).catch(error=>notify(error.message));};
    initListener($('wichat-list'),'contextmenu',e=>{e.preventDefault();const item=e.target.closest('[data-conversation]');if(!item)return;const conversation=state.conversations.find(c=>c.id===item.dataset.conversation);if(conversation&&!conversation.is_abao)showConversationMenu(conversation,e.clientX,e.clientY);});
    initListener($('wichat-search'),'input',()=>{clearTimeout(state.searchTimer);const query=$('wichat-search').value;state.searchTimer=setTimeout(()=>searchWiChat(query),220);});
    try{
    const transferPanel=$('wichat-transfer-session'), transferList=$('wichat-transfers');
    if(transferPanel&&transferList&&!transfers)transfers=window.mountWiChatTransfers?.({
      panel:transferPanel,container:transferList,notify,
      inbox:available=>api('/transfer/inbox',{...body({available}),timeoutMs:8000,headers:{'Content-Type':'application/json','X-Manager-Activity':'0'}}),
      onUnread:()=>{renderWiChatUnread();if(!$('wichat-search').value.trim())renderConversations();},
      context:()=>{
        const conversation=state.conversations.find(item=>item.id===state.current);
        const enabled=state.user&&!$('wichat-window').hidden&&conversation?.kind==='direct'&&!conversation.is_abao&&!conversation.is_retired_direct;
        return {conversation:enabled?conversation.id:'',username:state.user?.username};
      },
      exchange:async(conversation,payload)=>{
        const result=await api('/'+encodeURIComponent(conversation)+'/transfer',{...body(payload),headers:{'Content-Type':'application/json','X-Manager-Activity':['poll','list'].includes(payload.action)?'0':'1'},timeoutMs:8000,timeoutMessage:'WiChat 直传信令请求超时'});
        if(result.message_id)void refresh(true,false,true);
        return result;
      },
    });
    transfers?.refresh();
    }catch(error){diagnoseWiChat('transfer-initialization-failed',{errorType:error?.name||'Error'});}
    const composeInput=$('wichat-input');
    initListener(composeInput,'input',onComposeInput);
    initListener($('wichat-stop'),'click',()=>state.llmAbort?.());
    initListener(composeInput,'keydown',onComposeKeydown);
    initListener($('abao-knowledge-open'),'click',()=>$('abao-knowledge-file').click());
    initListener($('abao-knowledge-file'),'change',uploadAbaoKnowledge);
    initListener($('abao-context-clear'),'click',clearAbaoContext);
    initListener($('wichat-send'),'click',sendMessage);
    initListener(composeInput,'blur',()=>setTimeout(closeAtMenu,120));
    const modeMenu=$('wichat-mode-menu');
    initListener(modeMenu,'click',event=>{const option=event.target.closest('[data-model-mode]');if(option)selectModelMode(option.dataset.modelMode);});
    initListener(modeMenu,'keydown',onModelModeKeydown);
    initListener($('wichat-at-menu'),'mousedown',e=>{const b=e.target.closest('[data-at-username]');if(b){e.preventDefault();selectAtMember(b.dataset.atUsername);}});
    bindFilePaste(composeInput,addPendingFiles,initListener,pasteCopiedFile);
    $('wichat-file').onclick=()=>$('wichat-file-input').click();$('wichat-file-input').onchange=e=>{addPendingFiles(Array.from(e.target.files));e.target.value='';};
    $('wichat-emoji').onclick=()=>{const picker=$('wichat-emoji-picker'),show=picker.hidden;if(show)renderEmojiPicker();picker.hidden=!show;$('wichat-emoji').setAttribute('aria-expanded',String(show));if(show)picker.querySelector('input')?.focus();};
    initListener($('wichat-emoji-picker'),'click',event=>{const button=event.target.closest('[data-emoji]');if(button){insertEmoji(button.dataset.emoji);closeEmojiPicker();}});
    $('wichat-screenshot').onclick=()=>screenshot();syncCaptureShortcutUi();
    $('wichat-screenshot-menu').onclick=toggleScreenshotMenu;
    initListener($('wichat-screenshot-options'),'click',event=>{if(event.target.closest('[data-capture-hide]')){closeScreenshotMenu(true);screenshot({hideWindow:true});}else if(event.target.closest('[data-capture-settings]')){closeScreenshotMenu();captureSettings(true);}});
    initListener($('wichat-capture-shortcut'),'keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();event.currentTarget.value=currentCaptureShortcut();return;}const shortcut=shortcutFromEvent(event);if(shortcut){event.preventDefault();event.stopPropagation();event.currentTarget.value=shortcut;}});
    initListener($('wichat-capture-settings'),'click',event=>{if(event.target.closest('[data-shortcut-save]')){const input=$('wichat-capture-shortcut'),value=input?.value.trim()||'';if(!value)return notify('请按下包含修饰键的快捷键');try{localStorage.setItem(captureShortcutKey(),value);}catch(_){return notify('无法保存截图快捷键');}captureSettings(false);syncCaptureShortcutUi();}else if(event.target.closest('[data-shortcut-cancel]')){captureSettings(false);syncCaptureShortcutUi();}});
    $('wichat-favorites').onclick=showFavorites;
    initListener($('wichat-messages'),'click',e=>{const profileButton=e.target.closest('.wichat-profile-trigger');if(profileButton){const article=profileButton.closest('[data-message-id]'),message=state.messages.find(item=>Number(item.id)===Number(article?.dataset.messageId));if(message?.sender&&message.sender!==state.user?.username)showUserCard(message.sender,state.current,profileButton);return;}const messageMenu=e.target.closest('[data-message-menu]');if(messageMenu){const article=messageMenu.closest('[data-message-id]'),message=state.messages.find(item=>Number(item.id)===Number(messageMenu.dataset.messageMenu));if(message)showMessageMenu(message,e.clientX||messageMenu.getBoundingClientRect().right,e.clientY||messageMenu.getBoundingClientRect().bottom,article);return;}const preview=e.target.closest('[data-preview-attachment]');if(preview)openAttachmentPreview(preview.dataset.previewAttachment,preview.dataset.fileName,preview.dataset.fileType,preview.dataset.attachmentExpired==='1');const more=e.target.closest('[data-file-menu]');if(more)showFileMenu(more.dataset.fileMenu,more.dataset.fileName,more.dataset.fileType,more.dataset.messageId,e.clientX||more.getBoundingClientRect().right,e.clientY||more.getBoundingClientRect().bottom,more.dataset.attachmentExpired==='1');});
    initListener($('wichat-messages'),'click',event=>{
      const button=event.target.closest('[data-abao-references]');
      if(!button||typeof showManagerRagReferences!=='function')return;
      const id=button.closest('[data-message-id]')?.dataset.messageId;
      const message=state.messages.find(item=>String(item.id)===id);
      if(message?.rag_references?.length)showManagerRagReferences(message.rag_references);
    });
    initListener($('wichat-messages'),'click',e=>{const button=e.target.closest('[data-abao-view]');if(button&&typeof switchView==='function'&&switchView(button.dataset.abaoView,true,e)!==false)closeWindow(true);});
    initListener($('wichat-window'),'contextmenu',e=>{e.preventDefault();const bubble=e.target.closest('.wichat-bubble,.chat-bubble'),article=bubble?.closest('[data-message-id]');if(!article)return;const message=state.messages.find(item=>Number(item.id)===Number(article.dataset.messageId));if(message)showMessageMenu(message,e.clientX,e.clientY,article);});
    initListener($('wichat-file-preview'),'click',e=>{if(e.target.closest('[data-preview-close]'))closeAttachmentPreview();const link=e.target.closest('#wichat-file-download');if(link){e.preventDefault();downloadAttachment(link.dataset.fileId,link.dataset.fileName,link.dataset.fileType,link.dataset.attachmentExpired==='1');}});
    initListener(document,'click',e=>{if(!e.target.closest('#wichat-mode-menu,#wichat-input'))closeModelModeMenu();if(!e.target.closest('.wichat-file-menu,[data-file-menu],[data-message-menu]'))closeFileMenu();if(!e.target.closest('.wichat-message-menu'))closeMessageMenu();if(!e.target.closest('.wichat-conversation-menu'))closeConversationMenu();if(!e.target.closest('.wichat-quick-menu,#wichat-group'))closeQuickMenu();if(!e.target.closest('#wichat-emoji-picker,#wichat-emoji'))closeEmojiPicker();if(!e.target.closest('#wichat-user-card,.wichat-profile-trigger'))closeUserCard();if(!e.target.closest('.wichat-screenshot-control,#wichat-capture-settings'))closeScreenshotMenu();if(e.target===$('wichat-capture-settings'))captureSettings(false);if(!$('wichat-group-drawer').hidden&&!e.target.closest('#wichat-group-drawer,#wichat-group-manage'))closeGroupDrawer();});
    initListener(document,'pointerdown',event=>{
      if($('wichat-window').hidden||state.captureInProgress||event.target.closest('#wichat-window,#wichat-pet,#wichat-window-close,#wichat-dialog-backdrop,#wichat-search-backdrop,#wichat-file-preview,#managerFilePreview,#wichat-capture-settings,#wichat-user-card,#abao-memory-panel,#modal,.wichat-file-menu,.screen-shot-scroll,.wichat-conversation-menu'))return;
      closeWindow();
    });
    initListener(document,'keydown',e=>{
      if(e.defaultPrevented&&e.target.closest?.('#modal'))return;
      if(e.key==='Tab')trapCaptureSettingsFocus(e);
      if(e.key==='Escape'&&!$('wichat-file-preview').hidden)closeAttachmentPreview();
      if(e.key==='Escape')closeFileMenu();
      if(e.key==='Escape')closeConversationMenu();
      if(e.key==='Escape')closeEmojiPicker();
      if(e.key==='Escape')closeUserCard();
      if(e.key==='Escape'&&!$('wichat-screenshot-options').hidden)closeScreenshotMenu(true);
      if(e.key==='Escape'&&!$('wichat-capture-settings').hidden)captureSettings(false);
      if(e.key==='Escape'&&!$('wichat-search-backdrop').hidden)closeCurrentSearch();
      if(e.key==='Escape'&&!$('wichat-group-drawer').hidden)closeGroupDrawer();
      if(canDispatchCaptureShortcut(e)&&!document.querySelector('.screen-shot-scroll')){e.preventDefault();e.stopPropagation();if($('wichat-window').hidden)openWindow();screenshot();}
    });
    initListener($('wichat-refresh'),'click',manualRefresh);
    $('wichat-favorite-selected').onclick=()=>actionMessages('favorite');$('wichat-hide-selected').onclick=()=>actionMessages('hide');$('wichat-forward').onclick=()=>actionMessages('forward');$('wichat-publish-selected').onclick=()=>actionMessages('publish');$('wichat-selection-done').onclick=()=>setSelectionMode(false);
    $('wichat-replying').querySelector('[data-reply-cancel]').onclick=()=>{state.reply=null;$('wichat-replying').hidden=true;};
    $('wichat-replying').querySelector('[data-reply-locate]').onclick=()=>{if(state.reply)locateMessage(state.reply.id);};
    initListener($('wichat-messages'),'change',e=>{const id=Number(e.target.dataset.selectMessage);if(!id)return;e.target.checked?state.selected.add(id):state.selected.delete(id);e.target.closest('[data-message-id]')?.classList.toggle('is-selected',e.target.checked);updateSelectionTools();});
    initListener($('wichat-messages'),'click',e=>{if(e.target.closest('[data-load-older]'))loadOlderMessages();const quote=e.target.closest('[data-reply-target]');if(quote&&quote.dataset.replyTarget)locateMessage(quote.dataset.replyTarget);});
    initListener($('wichat-messages'),'scroll',()=>{
      if($('wichat-messages').scrollTop<24)loadOlderMessages();
      if(state.historyLoaded)void advanceRead(state.current,Number(state.messages.at(-1)?.id),true).catch(error=>console.warn('WiChat read update failed',error));
    });
    initListener(document,'visibilitychange',()=>{if(document.hidden)stopPolling();else{pollDelay=3000;refresh(!$('wichat-window').hidden).then(()=>refresh(!$('wichat-window').hidden,false,true));startPolling();startEvents();}});
    initListener(window,'error',event=>{if(String(event.filename||'').includes('/manager/wichat/'))diagnoseWiChat('script-error',{line:Number(event.lineno)||0});});
    initListener(window,'resize',placePet);
    placeWindow();
    if(consumeWiChatReopen())openWindow();
    else{startPolling();refresh(true);}
    state.initialized=true;initializationAttempts=0;initializationCleanup=null;
    diagnoseWiChat('initialized');
    }catch(error){
      state.initialized=false;
      for(const cleanup of (initializationCleanup||[]).reverse()){try{cleanup();}catch(_){}}
      initializationCleanup=null;stopPolling();
      diagnoseWiChat('initialization-failed',{errorType:error?.name||'Error'});
      const retry=()=>{if(state.user===user)window.initWiChat(user);};
      const win=$('wichat-window');if(win){win.hidden=false;try{win.showPopover?.();}catch(_){}}
      const button=$('wichat-refresh');if(button)button.onclick=retry;
      const list=$('wichat-list');if(list)list.innerHTML='<div class="wichat-empty" role="status">聊天初始化失败，请点击刷新信息重试</div>';
      const pet=$('wichat-pet');if(pet){pet.hidden=false;pet.onclick=retry;}
      if(++initializationAttempts<=2)initializationRetry=setTimeout(retry,1500*initializationAttempts);
    }
  };
  window.editUserAvatar = username => editAvatar(username);
  window.pauseWiChatPolling = () => { window.stopAbaoInbox?.(); stopPolling(); };
  window.WiChatAuthExpired = () => { void transfers?.close(); window.stopAbaoInbox?.(); conversationDeleteAnimating=false;messageDeleteAnimating=false;pendingMessageReflowTops=null;state.llmAbort?.();state.llmAbort=null;state.sending=false;state.llmStreaming=false;$('wichat-stop').hidden=true;stopPolling();syncGeneration++;syncCursor=null;needsReconcile=false;syncSupported=true;readPositions.clear();pendingReads.clear();sendAttempts.clear();forwardAttempts.clear();state.user=null;closeWindow(true);const pet=$('wichat-pet');try{pet.hidePopover?.();}catch(_){}pet.hidden=true;closeUserCard();closeGroupDrawer();closeScreenshotMenu();captureSettings(false);closeAttachmentPreview();$('wichat-dialog-backdrop').hidden=true;$('wichat-search-backdrop').hidden=true; };
})();
