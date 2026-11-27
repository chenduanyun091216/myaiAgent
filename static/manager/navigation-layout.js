const managerNavGroupCollapseOrder=['management','development-operations','knowledge-assets','ai-workspace'];
const managerNavGroupManualState=new Set(),managerNavGroupAutoState=new Set();
let managerNavGroupAutoInitialized=false,managerNavGroupAutoFrame=0;
const managerNavTooltip=document.createElement('div');
managerNavTooltip.id='managerNavTooltip';
managerNavTooltip.setAttribute('role','tooltip');
managerNavTooltip.hidden=true;
document.body.append(managerNavTooltip);
let managerNavTooltipTarget=null;
function hideManagerNavTooltip(){managerNavTooltip.hidden=true;managerNavTooltipTarget?.removeAttribute('aria-describedby');managerNavTooltipTarget=null;}
function showManagerNavTooltip(button){
 if($('shell')?.dataset.nav!=='collapsed'||$('shell')?.dataset.layout==='topbar'||!button.dataset.navTooltip)return;
 managerNavTooltipTarget=button;
 managerNavTooltip.textContent=button.dataset.navTooltip;
 managerNavTooltip.hidden=false;
 button.setAttribute('aria-describedby','managerNavTooltip');
 const rect=button.getBoundingClientRect(),width=managerNavTooltip.offsetWidth,height=managerNavTooltip.offsetHeight;
 managerNavTooltip.style.left=`${Math.max(8,Math.min(rect.right+8,window.innerWidth-width-8))}px`;
 managerNavTooltip.style.top=`${Math.max(8,Math.min(rect.top+(rect.height-height)/2,window.innerHeight-height-8))}px`;
}
function setManagerNavGroupCollapsed(group,collapsed){
 group.classList.toggle('is-collapsed',collapsed);
 group.querySelector('.nav-group-toggle')?.setAttribute('aria-expanded',String(!collapsed));
}
function managerNavCanAutoCollapse(){const shell=$('shell');return shell?.dataset.layout!=='topbar'&&shell?.dataset.nav!=='collapsed'&&window.innerWidth>760;}
function managerNavHasScrollbar(){const nav=$('managerNav');return !!nav&&nav.scrollHeight>nav.clientHeight+1;}
function autoCollapseManagerNavGroups(){
 managerNavGroupAutoFrame=0;
 const groups=Array.from(document.querySelectorAll('#managerNav .nav-group[data-nav-group]')),groupsByName=new Map(groups.map(group=>[group.dataset.navGroup,group]));
 if(!groups.length)return;
 if(!managerNavCanAutoCollapse()){managerNavGroupAutoState.forEach(name=>{const group=groupsByName.get(name);if(group&&!managerNavGroupManualState.has(name))setManagerNavGroupCollapsed(group,false);});managerNavGroupAutoState.clear();return;}
 if(!managerNavGroupAutoInitialized){groups.forEach(group=>setManagerNavGroupCollapsed(group,false));managerNavGroupAutoInitialized=true;managerNavGroupAutoState.clear();}
 managerNavGroupAutoState.forEach(name=>{const group=groupsByName.get(name);if(group&&!managerNavGroupManualState.has(name)){setManagerNavGroupCollapsed(group,false);managerNavGroupAutoState.delete(name);}});
 for(const name of managerNavGroupCollapseOrder){if(managerCurrentUser&&!managerHasFullMenuAccess()&&name==='management')continue;if(!managerNavHasScrollbar())break;const group=groupsByName.get(name);if(!group||managerNavGroupManualState.has(name)||group.classList.contains('is-collapsed'))continue;setManagerNavGroupCollapsed(group,true);managerNavGroupAutoState.add(name);}
}
function scheduleManagerNavGroupAutoCollapse(){if(managerNavGroupAutoFrame)cancelAnimationFrame(managerNavGroupAutoFrame);managerNavGroupAutoFrame=requestAnimationFrame(()=>requestAnimationFrame(autoCollapseManagerNavGroups));}
function resetManagerNavGroupState(){managerNavGroupManualState.clear();managerNavGroupAutoState.clear();managerNavGroupAutoInitialized=false;document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(group=>setManagerNavGroupCollapsed(group,false));}
function applyManagerNavCollapsed(collapsed){
 const shell=$('shell'),button=$('navCollapseBtn'),account=$('account');
 shell.dataset.nav=collapsed?'collapsed':'expanded';
 localStorage.setItem(managerNavCollapsedStorage,collapsed?'1':'0');
 if(button){const label=collapsed?'展开菜单栏':'收起菜单栏';button.setAttribute('aria-expanded',String(!collapsed));button.setAttribute('aria-label',label);button.title=label;}
 document.querySelectorAll('.nav button').forEach(item=>{const clone=item.cloneNode(true);clone.querySelector('.nav-icon')?.remove();const label=clone.textContent.trim();if(!label)return;const denied=item.dataset.managerPermissionDenied==='true';if(collapsed){item.dataset.navTooltip=label;item.removeAttribute('title');}else{delete item.dataset.navTooltip;if(denied)item.title='当前角色无权访问此功能，可联系管理员申请权限';else item.removeAttribute('title');}});
 document.querySelectorAll('#settingsBtn, #logoutBtn').forEach(item=>{if(collapsed){item.dataset.navTooltip=item.getAttribute('aria-label')||item.textContent.trim();item.removeAttribute('title');}else{delete item.dataset.navTooltip;}});
 if(account){account.dataset.initial=(managerCurrentUser?.username||'?').slice(0,1).toUpperCase();if(collapsed)account.title=account.textContent;else account.removeAttribute('title');}
 scheduleManagerNavGroupAutoCollapse();
}
let managerNavMotionTarget=null,managerNavMotionSequence=0,managerNavContentAnimations=[],managerNavWidthAnimation=null,managerNavGridTimer=null;
const managerNavBackgroundProperties=['backgroundColor','backgroundImage','backgroundSize','backgroundPosition','backgroundRepeat','backgroundAttachment'];
function clearManagerNavBackground(shell){managerNavBackgroundProperties.forEach(property=>{shell.style[property]='';});}
function clearManagerNavGridWait(){if(managerNavGridTimer){clearTimeout(managerNavGridTimer);managerNavGridTimer=null;}}
async function toggleManagerNavCollapsed(){
 const shell=$('shell'),collapsed=!(managerNavMotionTarget??(shell.dataset.nav==='collapsed')),sequence=++managerNavMotionSequence;
 managerNavMotionTarget=collapsed;
 const sidebar=shell.querySelector(':scope > .sidebar');
 const content=shell.querySelector(':scope > .content');
 const contents=Array.from(shell.querySelectorAll('.sidebar > .brand, .sidebar > .nav, .sidebar > .account, .sidebar > .sidebar-actions'));
 const opacities=contents.map(item=>getComputedStyle(item).opacity);
 const currentWidth=sidebar?sidebar.getBoundingClientRect().width:0;
 clearManagerNavGridWait();
 clearManagerNavBackground(shell);
 managerNavWidthAnimation?.cancel();managerNavWidthAnimation=null;
 managerNavContentAnimations.forEach(animation=>animation.cancel());
 managerNavContentAnimations=[];
 if(sidebar&&currentWidth)sidebar.style.width=`${currentWidth}px`;
 if(window.matchMedia('(prefers-reduced-motion: reduce)').matches||window.innerWidth<=760||shell.dataset.layout==='topbar'){
  shell.classList.remove('nav-reveal');shell.classList.remove('nav-reveal-grid');shell.classList.remove('nav-reveal-collapse');shell.style.gridTemplateColumns='';
  clearManagerNavBackground(shell);
  if(sidebar)sidebar.style.width='';
  applyManagerNavCollapsed(collapsed);managerNavMotionTarget=null;return;
 }
 // Hide the discrete label/group changes before applying the new sidebar state.
 const fadeOut=contents.map((item,index)=>item.animate([{opacity:opacities[index]},{opacity:0}],{duration:100,easing:'ease-out',fill:'forwards'}));
 managerNavContentAnimations=fadeOut;
 await Promise.all(fadeOut.map(animation=>animation.finished.catch(()=>{})));
 if(sequence!==managerNavMotionSequence)return;
 if(!sidebar){
  fadeOut.forEach(animation=>animation.cancel());
  applyManagerNavCollapsed(collapsed);managerNavMotionTarget=null;return;
 }
 const shellStyle=getComputedStyle(shell);
 const expandedWidth=Number.parseFloat(shellStyle.getPropertyValue('--manager-nav-expanded-width'))||270;
 const collapsedWidth=Number.parseFloat(shellStyle.getPropertyValue('--manager-nav-collapsed-width'))||80;
 const endWidth=collapsed?collapsedWidth:expandedWidth;
 // Floating panels already share the shell's theme background throughout the motion.
 // In the flat layout, fill the freed rail with the content background.
 if(content&&!shell.classList.contains('floating-sidebar')){
  const contentStyle=getComputedStyle(content);
  if(contentStyle.backgroundImage!=='none'||contentStyle.backgroundColor!=='rgba(0, 0, 0, 0)'){
   managerNavBackgroundProperties.forEach(property=>{shell.style[property]=contentStyle[property];});
  }
 }
 // The sidebar becomes an overlay; the content settles into its final grid column
 // over a short window while the 460ms curtain animation continues.
 shell.classList.add('nav-reveal');
 shell.classList.add('nav-reveal-grid');
 shell.classList.toggle('nav-reveal-collapse',collapsed);
 sidebar.style.width=`${currentWidth}px`;
 // Collapsing: the content pushes left immediately and outruns the sidebar, so its
 // left edge always stays under the sidebar and no background gap is exposed.
 // Expanding: keep the content wide until the growing sidebar covers it, then release.
 if(!collapsed&&!shell.style.gridTemplateColumns)shell.style.gridTemplateColumns=`${collapsedWidth}px minmax(0,1fr)`;
 applyManagerNavCollapsed(collapsed);
 if(!collapsed){
  const releaseSequence=sequence;
  managerNavGridTimer=setTimeout(()=>{
   managerNavGridTimer=null;
   if(releaseSequence!==managerNavMotionSequence)return;
   shell.style.gridTemplateColumns='';
  },220);
 }
 fadeOut.forEach(animation=>animation.cancel());
 managerNavContentAnimations=contents.map(item=>item.animate([{opacity:0},{opacity:1}],{delay:220,duration:200,easing:'ease-out',fill:'both'}));
 managerNavWidthAnimation=sidebar.animate([{width:`${currentWidth}px`},{width:`${endWidth}px`}],{duration:460,easing:'cubic-bezier(.4, 0, .2, 1)',fill:'both'});
 await Promise.all([...managerNavContentAnimations,managerNavWidthAnimation].filter(Boolean).map(animation=>animation.finished.catch(()=>{})));
 if(sequence!==managerNavMotionSequence)return;
 clearManagerNavGridWait();
 shell.style.gridTemplateColumns='';
 shell.classList.remove('nav-reveal');
 shell.classList.remove('nav-reveal-grid');
 shell.classList.remove('nav-reveal-collapse');
 clearManagerNavBackground(shell);
 sidebar.style.width='';
 managerNavWidthAnimation?.cancel();managerNavWidthAnimation=null;
 managerNavContentAnimations.forEach(animation=>animation.cancel());
 managerNavContentAnimations=[];managerNavMotionTarget=null;
}
$('navCollapseBtn')?.addEventListener('click',toggleManagerNavCollapsed);
document.addEventListener('pointerover',event=>{const button=event.target.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]');if(!button||button===event.relatedTarget?.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]'))return;showManagerNavTooltip(button);});
document.addEventListener('pointerout',event=>{const button=event.target.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]');if(button&&button!==event.relatedTarget?.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]'))hideManagerNavTooltip();});
document.addEventListener('focusin',event=>{const button=event.target.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]');if(button)showManagerNavTooltip(button);});
document.addEventListener('focusout',event=>{if(event.target.closest?.('#managerNav button[data-view], #settingsBtn[data-nav-tooltip], #logoutBtn[data-nav-tooltip]'))hideManagerNavTooltip();});
document.querySelectorAll('#managerNav .nav-group-toggle').forEach(button=>button.addEventListener('click',()=>{const group=button.closest('.nav-group'),name=group?.dataset.navGroup;if(!group||!name)return;const collapsed=!group.classList.contains('is-collapsed');if($('shell').dataset.layout==='topbar'&&!collapsed)document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(other=>{if(other!==group)setManagerNavGroupCollapsed(other,true);});managerNavGroupManualState.add(name);managerNavGroupAutoState.delete(name);setManagerNavGroupCollapsed(group,collapsed);}));
document.querySelector('#managerNav')?.addEventListener('click',event=>{if($('shell').dataset.layout!=='topbar'||!event.target.closest('.nav-group-items > button[data-view]'))return;document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(group=>setManagerNavGroupCollapsed(group,true));});
document.addEventListener('click',event=>{if($('shell').dataset.layout!=='topbar'||event.target.closest('#managerNav'))return;document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(group=>setManagerNavGroupCollapsed(group,true));});
document.addEventListener('keydown',event=>{if(event.key!=='Escape'||$('shell').dataset.layout!=='topbar')return;const openGroup=document.querySelector('#managerNav .nav-group:not(.is-collapsed) .nav-group-toggle');if(!openGroup)return;document.querySelectorAll('#managerNav .nav-group[data-nav-group]').forEach(group=>setManagerNavGroupCollapsed(group,true));openGroup.focus();});
window.addEventListener('resize',scheduleManagerNavGroupAutoCollapse,{passive:true});
document.querySelectorAll('[data-layout-choice]').forEach(button=>button.addEventListener('click',scheduleManagerNavGroupAutoCollapse));
applyManagerNavCollapsed(localStorage.getItem(managerNavCollapsedStorage)==='1');
// Topbar labels may be ellipsized, so mirror each full label into `title` for the native
// tooltip. Only titles written here are removed when the layout leaves topbar.
function syncTopbarNavTitles(){
 const shell=document.getElementById('shell');
 if(!shell)return;
 const topbar=shell.dataset.layout==='topbar';
 document.querySelectorAll('#settingsBtn, #logoutBtn').forEach(item=>{
  if(topbar)item.title=item.getAttribute('aria-label')||item.textContent.trim();
  else item.removeAttribute('title');
 });
 document.querySelectorAll('#managerNav .nav-group-toggle, #managerNav button[data-view]').forEach(item=>{
  if(topbar){
   const label=item.textContent.trim();
   if(!label)return;
   item.dataset.navTopbarTitle=label;
   if(item.getAttribute('title')!==label)item.title=label;
  }else if(item.dataset.navTopbarTitle){
   if(item.getAttribute('title')===item.dataset.navTopbarTitle)item.removeAttribute('title');
   delete item.dataset.navTopbarTitle;
  }
 });
}
{
 const observedShell=document.getElementById('shell');
 if(observedShell)new MutationObserver(syncTopbarNavTitles).observe(observedShell,{attributes:true,attributeFilter:['data-layout']});
 syncTopbarNavTitles();
}
