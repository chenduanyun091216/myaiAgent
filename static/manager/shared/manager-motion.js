(function(){
 'use strict';
 const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
 document.querySelectorAll('#settingsBtn, #logoutBtn').forEach(button => {
  let pressAnimation;
  const stopPressAnimation = () => {
   pressAnimation?.cancel();
   pressAnimation = null;
  };
  reduced.addEventListener('change', stopPressAnimation);
  button.addEventListener('click', () => {
   if (reduced.matches || !button.animate) return;
   stopPressAnimation();
   pressAnimation = button.animate([
    {scale: '1', easing: 'ease-out'},
    {scale: '.96', offset: .28, easing: 'cubic-bezier(.2, .75, .35, 1)'},
    {scale: '1.02', offset: .69, easing: 'ease-out'},
    {scale: '1'},
   ], {duration: 260});
  });
 });
 document.querySelectorAll('#managerChatMode, #managerChatSessions, #agentStudioConversationList, #wichat-list').forEach(group=>{
  const list=group.id==='managerChatSessions'||group.id==='agentStudioConversationList'||group.id==='wichat-list';
  const chatMode=group.id==='managerChatMode';
  const active=()=>group.querySelector('button.is-active, button.active');
  const key=button=>list?(button?.dataset.session||button?.dataset.conversation||button?.dataset.workConversation||null):button;
  let selected=active(),selectedKey=key(selected),motion=null,lastBox=null;
  group.classList.add('manager-motion-segment');
  // Conversation renders replace buttons; retain content coordinates before removal.
  function remember(){
   const rect=(motion?.marker||selected)?.getBoundingClientRect();
   if(!rect?.height)return;
   const origin=group.getBoundingClientRect();
   lastBox={left:rect.left-origin.left+group.scrollLeft-group.clientLeft,top:rect.top-origin.top+group.scrollTop-group.clientTop,width:rect.width,height:rect.height};
  }
  function previousRect(){
   const rect=(motion?.marker||selected)?.getBoundingClientRect();
   if(rect?.height)return rect;
   if(!lastBox)return null;
   const origin=group.getBoundingClientRect(),top=lastBox.top+origin.top-group.scrollTop+group.clientTop;
   return {...lastBox,left:lastBox.left+origin.left-group.scrollLeft+group.clientLeft,top,bottom:top+lastBox.height};
  }
  if(list){remember();group.addEventListener('click',remember,true);}
  function clear(){
   if(!motion)return;
   motion.animation.cancel();
   motion.marker.remove();
   motion.selected.classList.remove('manager-selection-in-motion');
   motion=null;
  }
  function update(){
   const next=active();
   if(key(next)===selectedKey){
    selected=next;
    if(motion&&next){
     if(motion.selected!==next){motion.selected.classList.remove('manager-selection-in-motion');motion.selected=next;next.classList.add('manager-selection-in-motion');}
     if(!motion.marker.isConnected)group.append(motion.marker);
    }else if(list)remember();
    return;
   }
   const from=previousRect();
   clear();
   selected=next;
   selectedKey=key(next);
   lastBox=null;
   if(list)remember();
   if(!next||!from?.height||!from.width||reduced.matches)return;
   const to=next.getBoundingClientRect();
   if(!to.width||!to.height)return;
   const origin=group.getBoundingClientRect(),style=getComputedStyle(next),marker=document.createElement('span');
   const {left,top,width,height}=to;
   marker.className='manager-selection-motion';
   marker.setAttribute('aria-hidden','true');
   Object.assign(marker.style,{left:`${left-origin.left+group.scrollLeft-group.clientLeft}px`,top:`${top-origin.top+group.scrollTop-group.clientTop}px`,width:`${width}px`,height:`${height}px`,background:style.background,border:style.border,borderRadius:style.borderRadius,boxShadow:style.boxShadow});
   group.append(marker);
   next.classList.add('manager-selection-in-motion');
   const x=from.left-left,y=from.top-top;
   const start={transform:`translate(${x}px, ${y}px) scale(${from.width/width}, ${from.height/height})`};
   let animation;
   if(chatMode){
    const travel=x+(from.width-width)/2;
    const overshoot=Math.sign(-travel)*Math.min(width*.11,Math.abs(travel)*.16);
    const frame=(offset,center,scaleX,scaleY,easing)=>({
     offset,easing,
     transform:`translate(${center+(1-scaleX)*width/2}px, ${(1-scaleY)*height/2}px) scale(${scaleX}, ${scaleY})`
    });
    animation=marker.animate([
     {...start,offset:0,easing:'ease-out'},
     frame(.28,travel*.65,1.32,.78,'ease-out'),
     frame(.59,overshoot,.88,1.1,'ease-in-out'),
     frame(.79,-overshoot*.36,1.07,.94,'ease-out'),
     frame(1,0,1,1,'linear')
    ],{duration:500});
   }else if(group.id==='wichat-list'||group.id==='managerChatSessions'){
    const travel=y+(from.height-height)/2;
    const recoil=-Math.sign(travel)*Math.min(5,Math.abs(travel)*.08);
    const frame=(offset,remaining,center,scaleY,easing)=>({
     offset,easing,
     transform:`translate(${x*remaining}px, ${center+(1-scaleY)*height/2}px) scale(1, ${scaleY})`
    });
    animation=marker.animate([
     {...start,offset:0,easing:'ease-out'},
     frame(.32,.52,travel*.52,1.08,'ease-out'),
     frame(.74,.10,recoil,.98,'ease-out'),
     frame(1,0,0,1,'linear')
    ],{duration:450,fill:'both'});
   }else{
    animation=marker.animate([start,{transform:'translate(0, 0) scale(1, 1)'}],
     {duration:450,easing:'cubic-bezier(.22, 1, .36, 1)'});
   }
   motion={marker,animation,selected:next};
   animation.onfinish=clear;
  }
  new MutationObserver(update).observe(group,{subtree:true,childList:true,attributes:true,attributeFilter:['class','aria-selected','hidden']});
  window.addEventListener('resize',clear,{passive:true});
  reduced.addEventListener('change',clear);
 });
})();

// Removed-on-close editors need to finish their exit before detaching the backdrop.
window.closeManagerOverlay=function(backdrop,finish){
 if(backdrop.classList.contains('manager-overlay-closing'))return;
 if(window.matchMedia('(prefers-reduced-motion: reduce)').matches){finish();return;}
 backdrop.classList.add('manager-overlay-closing');
 const card=backdrop.querySelector('[role="dialog"]')||backdrop;
 backdrop.animate([{opacity:1},{opacity:0}],{duration:300,easing:'linear',fill:'forwards'});
 const animation=card.animate([{transform:'translateY(0) scale(1)'},{transform:'translateY(8px) scale(.985)'}],{duration:300,easing:'cubic-bezier(.4, 0, .2, 1)',fill:'forwards'});
 animation.onfinish=finish;
};

const managerDropdownCloseTimers=new WeakMap();
window.closeManagerDropdown=function(menu,finish){
 if(!menu||typeof finish!=='function'||managerDropdownCloseTimers.has(menu))return;
 if(!menu.isConnected||window.matchMedia('(prefers-reduced-motion: reduce)').matches){finish();return;}
 menu.classList.add('manager-dropdown-closing');
 menu.setAttribute('aria-hidden','true');
 menu.inert=true;
 const timer=window.setTimeout(()=>{
  if(managerDropdownCloseTimers.get(menu)!==timer)return;
  managerDropdownCloseTimers.delete(menu);
  menu.classList.remove('manager-dropdown-closing');
  menu.inert=false;
  finish();
 },160);
 managerDropdownCloseTimers.set(menu,timer);
};
window.cancelManagerDropdownClose=function(menu){
 if(!menu)return;
 const timer=managerDropdownCloseTimers.get(menu);
 if(timer){window.clearTimeout(timer);managerDropdownCloseTimers.delete(menu);}
 menu.classList.remove('manager-dropdown-closing');
 menu.inert=false;
 menu.removeAttribute('aria-hidden');
};

// Keep page state and loading intact; only animate the newly visible surface.
(function(){
 let pageAnimation=null,themeTransition=null;
 window.fadeManagerView=function(view){
  pageAnimation?.cancel();pageAnimation=null;
  if(!view?.animate)return;
  pageAnimation=view.animate([
   {scale:.99,opacity:.78},
   {scale:1,opacity:1}
  ],{duration:750,easing:'cubic-bezier(.4, 0, .2, 1)'});
 };
 window.transitionManagerTheme=function(update){
  themeTransition?.skipTransition();
  if(!document.startViewTransition||window.matchMedia('(prefers-reduced-motion: reduce)').matches){update();return;}
  themeTransition=document.startViewTransition(update);
 };
})();
// Action menus and dropdown options share one sliding mouse highlight.
(() => {
 const actionMenu = '[role="menu"]';
 const options = [
  ['.manager-select-option', '.manager-select-options'],
  ['.workflow-multi-option', '.workflow-multi-list'],
  ['.rag-collection-option', '.rag-collection-menu'],
  ['.agent-studio-collection-option', '.agent-studio-collection-options'],
  ['.dbw-structure-multi-option', '.dbw-structure-multi-options'],
  ['.data-time-option', '.data-time-options'],
  ['button[role="option"]', '[role="listbox"]'],
 ];
 const tracking = 'manager-action-menu-tracking';
 const hovered = 'manager-action-menu-hover-row';
 const motion = window.matchMedia('(hover: hover) and (prefers-reduced-motion: no-preference)');
 let activeMenu, activeRow;
 function clear() {
  activeMenu?.classList.remove(tracking);
  activeRow?.classList.remove(hovered);
  activeMenu = activeRow = null;
 }
 document.addEventListener('pointerover', event => {
  if (event.pointerType !== 'mouse' || !motion.matches) return;
  let row, menu;
  for (const [rowSelector, listSelector] of options) {
   row = event.target.closest?.(rowSelector);
   menu = row?.closest(listSelector);
   if (menu) break;
  }
  const selection = !!menu;
  if (!selection) {
   row = event.target.closest?.('button');
   menu = row?.parentElement;
   if (!menu?.matches(actionMenu)) return clear();
  }
  if (row === activeRow) return;
  if (row.matches(':disabled, [aria-disabled="true"], .data-time-option.is-selected')
      || row.querySelector('input:disabled')) return clear();
  const style = getComputedStyle(row);
  const rect = row.getBoundingClientRect();
  const bounds = menu.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return clear();
  if (menu !== activeMenu) clear();
  activeRow?.classList.remove(hovered);
  // Measure in scroll content coordinates, including during the opening transform.
  const x = (rect.left - bounds.left) * menu.offsetWidth / bounds.width - menu.clientLeft + menu.scrollLeft;
  const y = (rect.top - bounds.top) * menu.offsetHeight / bounds.height - menu.clientTop + menu.scrollTop;
  menu.style.setProperty('--action-hover-x', `${x}px`);
  menu.style.setProperty('--action-hover-y', `${y}px`);
  menu.style.setProperty('--action-hover-width', `${row.offsetWidth}px`);
  menu.style.setProperty('--action-hover-height', `${row.offsetHeight}px`);
  menu.style.setProperty('--action-hover-radius', style.borderRadius);
  const color = name => style.getPropertyValue(name).trim();
  menu.style.setProperty('--action-hover-color', selection
   ? color('--manager-dropdown-hover') || 'color-mix(in srgb, var(--manager-dropdown-accent, #0b7273) 16%, transparent)'
   : color('--action-menu-item-hover') || color('--action-menu-accent') || color('--manager-dropdown-accent') || '#0b7273');
  row.classList.add(hovered);
  menu.classList.add(tracking);
  activeMenu = menu;
  activeRow = row;
 });
 document.addEventListener('pointerout', event => {
  if (activeMenu && !activeMenu.contains(event.relatedTarget)) clear();
 });
 document.addEventListener('keydown', clear, true);
 motion.addEventListener?.('change', clear);
})();

(function () {
 'use strict';
 const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
 const feedback = new WeakMap();
 const fades = new WeakMap();

 window.ManagerActionFeedback = {
  success(button, message) {
   if (!button?.isConnected) return;
   feedback.get(button)?.();
   const icon = button.querySelector('svg');
   const label = button.getAttribute('aria-label');
   const title = button.getAttribute('title');
   const content = icon ? [...icon.childNodes] : button.textContent;
   let animation;
   if (icon) {
    const box = icon.viewBox.baseVal;
    const check = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    const point = (x, y) => `${box.x + box.width * x} ${box.y + box.height * y}`;
    check.setAttribute('d', `M${point(.2, .51)} L${point(.42, .72)} L${point(.8, .3)}`);
    check.setAttribute('fill', 'none');
    check.setAttribute('stroke', 'currentColor');
    check.setAttribute('stroke-width', String(box.width * .1));
    check.setAttribute('stroke-linecap', 'round');
    check.setAttribute('stroke-linejoin', 'round');
    icon.replaceChildren(check);
    if (!reduced.matches) animation = check.animate?.([{opacity: .35}, {opacity: 1}], {duration: 140, easing: 'ease-out'});
   } else {
    button.textContent = message;
   }
   button.setAttribute('aria-label', message);
   button.title = message;

   const restore = () => {
    clearTimeout(timer);
    animation?.cancel();
    if (icon) icon.replaceChildren(...content);
    else button.textContent = content;
    if (label === null) button.removeAttribute('aria-label');
    else button.setAttribute('aria-label', label);
    if (title === null) button.removeAttribute('title');
    else button.setAttribute('title', title);
    feedback.delete(button);
   };
   const timer = setTimeout(restore, 1200);
   feedback.set(button, restore);
  },

  results(element) {
   if (!element?.animate || reduced.matches) return;
   fades.get(element)?.cancel();
   fades.set(element, element.animate([{opacity: .68}, {opacity: 1}], {duration: 180, easing: 'ease-out'}));
  },

  updatedRow(row) {
   if (!row || reduced.matches) return;
   for (const cell of row.children) {
    cell.animate?.([{offset: 0, backgroundColor: 'color-mix(in srgb, var(--brand) 19%, var(--panel))'}],
     {duration: 760, easing: 'cubic-bezier(.4, 0, .8, 1)'});
   }
  },
 };
})();
