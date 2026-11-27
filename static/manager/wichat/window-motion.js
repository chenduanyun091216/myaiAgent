(() => {
  let animation=null,finishMotion=null,closing=false,launcherOrigin=null;
  let launcherBounce=null,motionTimer=null;
  const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
  const element=id=>document.getElementById(id);
  function bounceLauncher(duration=600){
    const image=element('wichat-pet').querySelector('.wichat-bubble-icon img');
    if(reduced.matches||!image?.animate)return;
    launcherBounce?.cancel();
    launcherBounce=image.animate([
      {scale:1,easing:'ease-out'},
      {scale:1.25,offset:84/duration,easing:'ease-in-out'},
      {scale:.97,offset:1-81/duration,easing:'ease-out'},
      {scale:1}
    ],{duration});
  }
  const frame=(rect,base)=>({transformOrigin:'0 0',transform:`translate(${rect.left-base.left}px, ${rect.top-base.top}px) scale(${rect.width/base.width}, ${rect.height/base.height})`,opacity:rect.opacity??1});
  const launcherFrame=rect=>({left:rect.left,top:rect.top,width:rect.width,height:rect.height,opacity:0});
  function cancel(){
    clearTimeout(motionTimer);motionTimer=null;
    const previous=animation;animation=null;finishMotion=null;closing=false;previous?.cancel();
    element('wichat-window').classList.remove('is-window-flying');
  }
  function play(from,to,finish,isClosing,duration=isClosing?450:550){
    cancel();
    const win=element('wichat-window'),base=win.getBoundingClientRect();
    if(reduced.matches||!base.width||!base.height){finish();return;}
    closing=isClosing;
    win.classList.add('is-window-flying');
    element('wichat-window-close').hidden=true;
    let flight;
    try{flight=win.animate([frame(from,base),frame(to,base)],{duration,easing:'cubic-bezier(.25, .65, .3, 1)',fill:'both'});}
    catch(_){cancel();finish();return;}
    animation=flight;
    const complete=(landed=false)=>{if(animation!==flight)return;cancel();finish();if(landed&&isClosing)bounceLauncher(300);};
    finishMotion=complete;
    flight.onfinish=()=>complete(true);
    flight.oncancel=()=>complete();
    motionTimer=setTimeout(()=>complete(),duration+300);
  }
  function snapshot(){
    if(!animation)return null;
    const win=element('wichat-window'),rect=win.getBoundingClientRect(),style=getComputedStyle(win);
    return {left:rect.left,top:rect.top,width:rect.width,height:rect.height,opacity:style.opacity};
  }
  function open(origin,from,finish){
    cancel();
    if(!from)launcherOrigin=origin;
    const target=element('wichat-window').getBoundingClientRect();
    play(from||launcherFrame(origin),target,finish,false);
  }
  function close(finish){
    if(closing)return;
    const win=element('wichat-window'),pet=element('wichat-pet');
    if(win.hidden){cancel();finish();return;}
    const from=snapshot()||win.getBoundingClientRect(),target=pet.classList.contains('is-docked')&&launcherOrigin?launcherOrigin:pet.getBoundingClientRect();
    play(from,launcherFrame(target),finish,true);
  }
  function settle(){finishMotion?.();}
  function resize(from,finish){cancel();play(from,element('wichat-window').getBoundingClientRect(),finish,false,560);}
  window.addEventListener('resize',settle,{passive:true});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)settle();});
  reduced.addEventListener('change',()=>{settle();launcherBounce?.cancel();});
  window.WiChatWindowMotion={open,close,resize,snapshot,cancel,settle,bounceLauncher,get closing(){return closing;}};
})();
