const $ = (id) => document.getElementById(id);
function managerReportValidity(form) { form.querySelectorAll('input,textarea,select').forEach(field => { field.setCustomValidity(''); const label=field.labels?.[0]?.textContent?.trim()||'此字段',validity=field.validity||{}; if(validity.valueMissing)field.setCustomValidity(`请填写${label}`); else if(validity.tooShort)field.setCustomValidity(`${label}至少需要${field.minLength}个字符`); else if(validity.tooLong)field.setCustomValidity(`${label}不能超过${field.maxLength}个字符`); else if(validity.patternMismatch)field.setCustomValidity(field.title||`${label}格式不正确`); else if(validity.typeMismatch)field.setCustomValidity(`请输入有效的${label}`); else if(validity.badInput)field.setCustomValidity(`${label}格式不正确`); }); return form.reportValidity(); }
function prepareViewScroll(){document.querySelectorAll('.view:not(.chat-view):not(.vector-view):not(.file-manager-view)').forEach(view=>{if(view.querySelector(':scope > .view-scroll'))return;const scroll=document.createElement('div');scroll.className='view-scroll';Array.from(view.children).forEach(child=>{if(!child.classList.contains('view-title'))scroll.appendChild(child);});view.appendChild(scroll);});}
function extractManagerCodeText(codeNode){const lines=codeNode?.querySelectorAll?.('.manager-code-line');return lines?.length?Array.from(lines).map(line=>line.querySelector('.manager-code-text')?.textContent??'').join('\n'):codeNode?.textContent||'';}
async function copyManagerText(text){if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(String(text??''));return;}catch(_){}}const textarea=document.createElement('textarea');textarea.value=String(text??'');textarea.setAttribute('readonly','');textarea.style.position='fixed';textarea.style.left='-9999px';textarea.style.top='0';document.body.appendChild(textarea);try{textarea.focus();textarea.select();textarea.setSelectionRange(0,textarea.value.length);if(!document.execCommand('copy'))throw new Error('当前浏览器不支持复制，请手动选择代码复制');}finally{textarea.remove();}}
let managerDisplayUsers=[];
function managerUserDisplayName(username,fullName){if(username&&typeof username==='object'){fullName=username.full_name;username=username.username||username.sender;}const login=String(username||'').trim(),name=String(String(fullName||'').trim()||managerDisplayUsers.find(user=>user.username===login)?.full_name||(managerCurrentUser?.username===login?managerCurrentUser.full_name:'')||'').trim();return login&&name&&name!==login?login+'-'+name:login||name;}
window.managerUserDisplayName=managerUserDisplayName;
function managerCanManageResource(resource){return Boolean(managerCurrentUser&&(managerCurrentUser.is_admin||resource?.created_by===managerCurrentUser.username));}
let managerAuthExpired=false;
const managerReadPostPathMap = new Map([
  ['/myai/apijson/manager/data-integration/strategies', '/myai/apijson/manager/data-integration/strategies/query'],
  ['/myai/apijson/manager/users', '/myai/apijson/manager/users/query'],
  ['/myai/apijson/manager/templates', '/myai/apijson/manager/templates/query'],
  ['/myai/apijson/manager/files', '/myai/apijson/manager/files/query'],
  ['/myai/apijson/manager/files/groups', '/myai/apijson/manager/files/groups/query'],
  ['/myai/apijson/manager/agent-studio/agents', '/myai/apijson/manager/agent-studio/agents/query'],
  ['/myai/apijson/manager/personal-favorites', '/myai/apijson/manager/personal-favorites/query'],
  ['/myai/apijson/manager/workflows', '/myai/apijson/manager/workflows/query'],
  ['/myai/apijson/manager/scheduler/tasks', '/myai/apijson/manager/scheduler/tasks/query'],
]);
const managerReadPostPatterns = [
  /^\/myai\/apijson\/manager\/(?:dashboard|readme\/documents|vector-collections|data-integration\/(?:tables|connection)|user-display-names|me|session-status|llm-usage|app-config|files\/stats|scheduler\/options)$/,
  /^\/myai\/apijson\/manager\/files\/[^/]+\/text$/,
  /^\/myai\/apijson\/manager\/agent-studio\/(?:tools|collections|agents\/[^/]+\/runs)$/,
  /^\/myai\/apijson\/manager\/scheduler\/(?:tasks\/[^/]+(?:\/runs)?|runs\/[^/]+)$/,
  /^\/myai\/apijson\/manager\/workflows\/(?:published|node-types|[^/]+(?:\/runs(?:\/[^/]+)?)?)$/,
  /^\/myai\/apijson\/chromadb\/import\/status$/,
  /^\/myai\/apijson\/workflows\/[^/]+\/runs\/[^/]+$/,
];
function prepareManagerReadPost(url, options) {
  const parsed = new URL(url, location.href);
  if (String(options.method || 'GET').toUpperCase() !== 'GET' || parsed.origin !== location.origin) return {url, options};
  const targetPath = managerReadPostPathMap.get(parsed.pathname)
    || (managerReadPostPatterns.some(pattern => pattern.test(parsed.pathname)) ? parsed.pathname : '');
  if (!targetPath) return {url, options};
  const payload = {};
  for (const [key, value] of parsed.searchParams) {
    if (Object.hasOwn(payload, key)) payload[key] = [].concat(payload[key], value);
    else payload[key] = value;
  }
  return {url: `${targetPath}${parsed.hash}`, options: {...options, method: 'POST', body: JSON.stringify(payload)}};
}
const api = async (url, options = {}) => { const prepared = prepareManagerReadPost(url, options); const isFormData = prepared.options.body instanceof FormData; const headers=isFormData ? {...(prepared.options.headers || {})} : {'Content-Type':'application/json', ...(prepared.options.headers || {})}; const isLoginRequest=new URL(prepared.url,location.href).pathname==='/myai/apijson/manager/login'; let response; try { response = await fetch(prepared.url, {credentials:'same-origin', ...prepared.options, headers}); } catch(error) { if(error.name==='AbortError') throw error; throw new Error('无法连接服务器，请检查网络、服务状态后重试。'); } const data = await response.json().catch(() => ({})); if (!response.ok) { const message=data.error || data.message || data.detail || (isLoginRequest?'登录失败，请重试。':'请求失败'); if(isLoginRequest) throw new Error(message); if(data.error_code==='PASSWORD_EXPIRED'&&managerCurrentUser){window.showRequiredPasswordChange?.(managerCurrentUser);throw new Error(message);} if(response.status===403) { showManagerPermissionToast(message); throw new Error(/无权|权限|仅.*(?:管理员|创建者|创建人)|只能.*(?:自己|本人)/.test(String(message))?message:'无权操作：'+message); } throw new Error(message); } if(data.success!==false)window.ManagerReadCache?.invalidateForRequest(prepared.url,prepared.options); return data; };
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const showResult = (id, value) => { const target=$(id)||document.querySelector('.'+id);if(target)target.textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2); };
function modal(title, message, {input=false, textarea=false, confirm=false, value='', toggle=false, toggleLabel='', toggleValue=false, okLabel='', danger=false}={}) { return new Promise(resolve => { const previousFocus=globalThis.document?.activeElement??null, backdrop=$('modal'), inputEl=$('modalInput'), textareaEl=$('modalTextarea'), toggleRow=$('modalToggleRow'), toggleEl=$('modalToggle'), animatedConfirm=confirm&&!input&&!textarea&&!toggle; $('modalTitle').textContent=title; $('modalMessage').textContent=message; inputEl.classList.toggle('hidden',!input); inputEl.value=value; textareaEl?.classList.toggle('hidden',!textarea); if(textareaEl) textareaEl.value=value; toggleRow.classList.toggle('hidden',!toggle); $('modalToggleLabel').textContent=toggleLabel; toggleEl.checked=toggleValue; $('modalCancel').classList.toggle('hidden',!confirm); $('modalCancel').textContent='取消'; $('modalOk').textContent=okLabel||(confirm?'确定':'关闭');$('modalOk').classList.toggle('danger',Boolean(danger)&&Boolean(confirm)); backdrop.classList.toggle('modal-textarea-open',textarea); backdrop.classList.toggle('modal-confirm-dialog',animatedConfirm); backdrop.classList.remove('modal-confirm-closing'); backdrop.classList.remove('hidden'); if(backdrop.showPopover&&backdrop.hasAttribute('popover')&&!backdrop.matches(':popover-open'))backdrop.showPopover(); let closing=false; const modalFocusables=()=>[...backdrop.querySelectorAll('button,input,textarea,select,[tabindex]')].filter(el=>!el.classList.contains('hidden')&&el.offsetParent!==null); backdrop.onkeydown=event=>{ if(event.key==='Escape'){event.preventDefault();finish(confirm?false:null);return;} if(event.key!=='Tab')return; const items=modalFocusables(); if(!items.length)return; const first=items[0], last=items[items.length-1]; if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();} else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();} }; const complete=result=>{backdrop.classList.add('hidden');backdrop.classList.remove('modal-textarea-open');backdrop.classList.remove('modal-confirm-closing');backdrop.classList.remove('modal-confirm-dialog');$('modalOk').onclick=null;$('modalCancel').onclick=null;backdrop.onkeydown=null;previousFocus?.focus?.();resolve(result);}; const finish=result=>{if(closing)return;if(animatedConfirm&&!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches){closing=true;backdrop.classList.add('modal-confirm-closing');window.setTimeout(()=>complete(result),220);return;}complete(result);}; $('modalOk').onclick=()=>finish(input?inputEl.value:textarea?textareaEl.value:toggle?{confirmed:true,toggle:toggleEl.checked}:true); $('modalCancel').onclick=()=>finish(confirm?false:null); if(input) inputEl.focus(); else if(textarea) textareaEl.focus(); else if(toggle) toggleEl.focus(); else if(danger) $('modalCancel').focus(); else $('modalOk').focus(); }); }
const uiAlert = message => /无权|权限|仅.*(?:管理员|创建者|创建人)|只能.*(?:自己|本人)/.test(String(message)) && !managerAuthExpired ? (showManagerPermissionToast(message), Promise.resolve()) : managerAuthExpired || (String(message).includes('仅管理员') && !managerCurrentUser) ? Promise.resolve() : modal('提示', message);
async function showManagerModalInLayer(layer, show, ...args) {
    const backdrop=$('modal'), parent=backdrop.parentNode, next=backdrop.nextSibling;
    const previousFocus=document.activeElement;
    // Keep the shared modal interactive above an already-open native dialog.
    layer.append(backdrop);
    try {
        layer.showModal();
        return await show(...args);
    } finally {
        layer.close();
        parent.insertBefore(backdrop,next?.parentNode===parent?next:null);
        previousFocus?.focus?.();
    }
}
function showDuplicateUsernameAlert() {
    return new Promise(resolve => {
        const previous = document.activeElement;
        const dialog = document.createElement('dialog');
        dialog.className = 'modal-card duplicate-username-alert';
        dialog.setAttribute('role', 'alertdialog');
        dialog.setAttribute('aria-labelledby', 'duplicateUsernameTitle');
        dialog.setAttribute('aria-describedby', 'duplicateUsernameMessage');
        dialog.innerHTML = '<h3 id="duplicateUsernameTitle">提示</h3><p id="duplicateUsernameMessage" class="modal-message">当前用户名已存在</p><div class="modal-actions"><button type="button" class="small-btn" autofocus>关闭</button></div>';
        dialog.querySelector('button').onclick = () => dialog.close();
        dialog.addEventListener('close', () => {
            dialog.remove();
            previous?.focus();
            resolve();
        }, {once:true});
        document.body.appendChild(dialog);
        dialog.showModal();
    });
}
const managerConfirmIntent = message => { const text=String(message||''); if(/删除|清空|DROP|TRUNCATE|不可恢复|无法恢复|彻底/.test(text)) return '删除'; if(/发布/.test(text)) return '发布'; if(/执行|运行|重跑/.test(text)) return '执行'; return ''; };
const uiConfirm = (message, options={}) => { const intent=options.intent||managerConfirmIntent(message); const danger=options.danger!==undefined?options.danger:intent==='删除'; const okLabel=options.okLabel||(intent==='删除'?'确认':intent==='发布'?'确认发布':intent==='执行'?'确认执行':'确定'); return modal(danger?'危险操作':'请确认', message, {confirm:true, okLabel, danger, ...options}); };
const uiConfirmWithToggle = (message, toggleLabel, toggleValue=false) => modal('请确认', message, {confirm:true, toggle:true, toggleLabel, toggleValue});
const uiPrompt = (message, value='') => modal('请输入', message, {input:true, confirm:true, value});
function showLogin() { window.ManagerReadCache?.reset(true); applyManagerAuthTheme(); window.resetSql2ApiWorkspace?.(); window.resetPersonalFavorites?.(); randomizeLoginBackground(); $('loginBgSwitcher').classList.remove('hidden'); $('passwordChangeView')?.classList.add('hidden'); $('loginView').style.display='grid'; $('registerView').classList.add('hidden'); $('shell').style.display='none'; history.replaceState({managerView:'dashboard'},'', '/myai/manager'); }
let managerAuthDialog=null;
function handleManagerAuthExpired(code) { if (managerAuthExpired) return managerAuthDialog; managerAuthExpired=true; managerChat.activeRuns?.forEach(run=>run.controller.abort()); managerChat.activeRuns?.clear(); window.pauseWiChatPolling?.(); const needsConfirmation=managerCurrentUser&&!['MANAGER_SESSION_EXPIRED','MANAGER_SESSION_REQUIRED'].includes(code); managerAuthDialog=(needsConfirmation?window.showManagerSessionDialog(code):Promise.resolve()).then(()=>{managerChat.userCode='';managerChat.sessions=[];managerChat.currentId='';window.WiChatAuthExpired?.();$('modal').classList.add('hidden');managerCurrentUser=null;showLogin();});return managerAuthDialog; }
function showRegister() { $('loginView').style.display='none'; $('registerView').classList.remove('hidden'); }
const loginBgPools={aurora:['login-bg01.png','login-bg02.png'],midnight:['login-bg01.png','login-bg02.png'],ocean:['login-bg03.png','login-bg04.png'],white:['login-bg03.png','login-bg04.png']};
let loginBgIndex=0;
function bytesToBase64(bytes) { let binary=''; bytes.forEach(byte=>binary+=String.fromCharCode(byte)); return btoa(binary); }
function encryptManagerCredentials(username,password,passwordConfirm) { if(!window.crypto?.getRandomValues)throw new Error('当前浏览器不支持安全随机数，无法加密登录凭据');if(typeof JSEncrypt!=='function'||!managerLoginPublicKey)throw new Error('登录加密组件初始化失败，请刷新页面');const keyMaterial=new Uint8Array(64),ivBytes=new Uint8Array(16);window.crypto.getRandomValues(keyMaterial);window.crypto.getRandomValues(ivBytes);const hex=bytes=>Array.from(bytes,byte=>byte.toString(16).padStart(2,'0')).join(''),iv=CryptoJS.enc.Hex.parse(hex(ivBytes)),aesKey=CryptoJS.enc.Hex.parse(hex(keyMaterial.subarray(0,32))),macKey=CryptoJS.enc.Hex.parse(hex(keyMaterial.subarray(32)));const payload={username,password};if(passwordConfirm!==undefined)payload.password_confirm=passwordConfirm;const encrypted=CryptoJS.AES.encrypt(CryptoJS.enc.Utf8.parse(JSON.stringify(payload)),aesKey,{iv,mode:CryptoJS.mode.CBC,padding:CryptoJS.pad.Pkcs7}),ivText=bytesToBase64(ivBytes),data=encrypted.ciphertext.toString(CryptoJS.enc.Base64),mac=CryptoJS.HmacSHA256(`myai-manager-credentials-v2:${ivText}:${data}`,macKey).toString(CryptoJS.enc.Base64),rsa=new JSEncrypt();rsa.setPublicKey(managerLoginPublicKey);const wrappedKey=rsa.encryptOAEP(bytesToBase64(keyMaterial));if(!wrappedKey)throw new Error('登录凭据加密失败，请刷新页面后重试');return {version:2,key:wrappedKey,iv:ivText,data,mac}; }
function loginBackgroundPool(theme=localStorage.getItem('myai_manager_theme')||'ocean'){return loginBgPools[theme]||loginBgPools.ocean;}
function applyLoginBackground(theme){const pool=loginBackgroundPool(theme);loginBgIndex=Math.min(loginBgIndex,pool.length-1);const image=`url('/myai/manager/assets/manager/auth/${pool[loginBgIndex]}')`;document.querySelectorAll('.login-wrap').forEach(view=>view.style.setProperty('--login-bg',image));$('shell')?.style.setProperty('--system-bg',image);}
function changeLoginBackground(step){const pool=loginBackgroundPool();loginBgIndex=(loginBgIndex+step+pool.length)%pool.length;applyLoginBackground();}
function randomizeLoginBackground(){const pool=loginBackgroundPool();loginBgIndex=Math.floor(Math.random()*pool.length);applyLoginBackground();}
if ($('loginBgPrev') && $('loginBgNext')) {
    applyLoginBackground();
    $('loginBgPrev').onclick=()=>changeLoginBackground(-1);
    $('loginBgNext').onclick=()=>changeLoginBackground(1);
}
