const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
let rendered=null,animation,reduced=false,opened=0,closed=0;
const target={left:200,top:80,width:800,height:600};
const launcher={left:30,top:260,width:50,height:50};
const win={hidden:false,classList:{add(){},remove(){}},getBoundingClientRect:()=>rendered||target,
 animate(frames,options){animation={frames,options,cancel(){rendered=null;}};return animation;}};
let pulse;
const image={animate(frames,options){pulse={frames,options,cancel(){this.cancelled=true;}};return pulse;}};
const pet={querySelector:selector=>selector==='.wichat-bubble-icon img'?image:null,classList:{contains:()=>false},getBoundingClientRect:()=>launcher};
let appearance={opacity:'1'};
const timers=new Map();let timerId=0;
const context={setTimeout(fn){timers.set(++timerId,fn);return timerId;},clearTimeout(id){timers.delete(id);},getComputedStyle:()=>appearance,document:{addEventListener(){},getElementById:id=>id==='wichat-window'?win:id==='wichat-pet'?pet:{}},window:{addEventListener(){},matchMedia:()=>({get matches(){return reduced;},addEventListener(){}})}};
vm.runInNewContext(fs.readFileSync('static/manager/wichat/window-motion.js','utf8'),context);
const motion=context.window.WiChatWindowMotion;
motion.bounceLauncher();
assert.deepEqual(Array.from(pulse.frames,frame=>frame.scale),[1,1.25,.97,1]);
assert.equal(pulse.options.duration,600,'opening settles over 600 ms');
assert.equal(Math.round(pulse.frames[1].offset*pulse.options.duration),84,'the icon still reaches peak scale quickly');
const firstPulse=pulse;
motion.bounceLauncher();
assert.equal(firstPulse.cancelled,true,'rapid clicks replace the previous icon animation');
motion.open(launcher,null,()=>opened++);
assert.equal(animation.options.duration,550);
assert.equal(animation.frames.length,2,'flight must have one continuous segment');
for(const keyframe of animation.frames)assert.deepEqual(Object.keys(keyframe).sort(),['opacity','transform','transformOrigin'],'flight must animate only compositor properties');
assert.equal(animation.options.easing,'cubic-bezier(.25, .65, .3, 1)');
assert.equal(animation.frames[0].transform,'translate(-170px, 180px) scale(0.0625, 0.08333333333333333)');
assert.equal(animation.frames.at(-1).transform,'translate(0px, 0px) scale(1, 1)');
assert.equal(animation.frames[0].opacity,0,'the window must not paint a white square over the launcher');
assert.equal(animation.frames.at(-1).opacity,1);
animation.onfinish();assert.equal(opened,1);
motion.close(()=>closed++);
assert.equal(motion.closing,true);assert.equal(animation.options.duration,450);
assert.equal(animation.frames.length,2);
for(const keyframe of animation.frames)assert.ok(!('borderRadius' in keyframe),'closing must not repaint the window outline');
assert.equal(animation.frames.at(-1).transform,'translate(-170px, 180px) scale(0.0625, 0.08333333333333333)');
assert.equal(animation.frames.at(-1).opacity,0,'closing must fade out before returning to the launcher');
rendered={left:100,top:160,width:400,height:300};
appearance={opacity:'0.45'};
const interrupted=animation;
const halfway=motion.snapshot();motion.cancel();motion.open(launcher,halfway,()=>opened++);
assert.equal(animation.frames[0].opacity,'0.45','reversing must preserve the current opacity');
assert.equal(motion.closing,false);
assert.equal(animation.frames[0].transform,'translate(-100px, 80px) scale(0.5, 0.5)');
interrupted.onfinish();assert.equal(opened,1,'an old finish event must not finish the new opening animation');
animation.onfinish();assert.equal(closed,0,'reopening must cancel the pending close callback');
appearance={opacity:'1'};
motion.close(()=>closed++);motion.settle();assert.equal(closed,1,'capture and resize can finish the transition immediately');
const beforeReturn=pulse;
motion.close(()=>closed++);
assert.equal(pulse,beforeReturn,'the icon waits for the window to return');
animation.onfinish();
assert.equal(closed,2);
assert.notEqual(pulse,beforeReturn,'the icon rebounds after the window returns');
assert.equal(pulse.options.duration,300,'the return bounce keeps its shorter timing');
let resized=0;const beforeResize={...target};target.width=1000;target.height=700;motion.resize(beforeResize,()=>resized++);assert.equal(animation.options.duration,560);assert.ok(animation.frames[0].transform.includes('scale(0.8,'));animation.onfinish();assert.equal(resized,1);
assert.equal(animation.frames[0].opacity,1,'maximizing must not fade out the window');
assert.equal(animation.frames.at(-1).opacity,1);
reduced=true;const lastPulse=pulse;motion.bounceLauncher();assert.equal(pulse,lastPulse);motion.open(launcher,null,()=>opened++);assert.equal(opened,3);
reduced=false;
let recovered=0;motion.open(launcher,null,()=>recovered++);
[...timers.values()].forEach(fn=>fn());
assert.equal(recovered,1,'a missing animation finish event cannot strand the window');
motion.open(launcher,null,()=>recovered++);animation.oncancel();
assert.equal(recovered,2,'external animation cancellation completes recovery');
const animate=win.animate;win.animate=()=>{throw new Error('animation unavailable');};
motion.open(launcher,null,()=>recovered++);win.animate=animate;
assert.equal(recovered,3,'animation failure falls back to a visible static window');
const source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
assert.match(source,/pointerdown',event=>\{\s*if\([^\n]+state.captureInProgress/,'blank-area dismissal excludes capture and controls');
assert.match(source,/globalThis.WiChatWindowMotion\?\.settle\(\)/,'hidden-window captures settle the animation');
const popovers = new Map();
const element = id => {
 if (!popovers.has(id)) popovers.set(id, {hidden:false,open:true,hidePopover(){this.open=false;},setAttribute(){}});
 return popovers.get(id);
};
const noOp = () => {};
const authContext = {
 transfers:null,
 $:element, window:{WiChatWindowMotion:{cancel:noOp,close(){throw new Error('auth expiry must close immediately');}}},
 state:{user:{username:'fixture'}}, syncGeneration:0, conversationDeleteAnimating:true, messageDeleteAnimating:true,
 pendingMessageReflowTops:[], syncCursor:1, needsReconcile:true, syncSupported:false,
 readPositions:new Map(), pendingReads:new Map(), sendAttempts:new Map(), forwardAttempts:new Map(),
 stopPolling:noOp, syncPetVisibility:noOp, closeUserCard:noOp, closeGroupDrawer:noOp, closeScreenshotMenu:noOp,
 captureSettings:noOp, closeAttachmentPreview:noOp,
};
vm.runInNewContext(source.split('\n').filter(line=>/^  (?:function closeWindow\(|window\.WiChatAuthExpired =)/.test(line)).join('\n')
 + '\nwindow.WiChatAuthExpired();',authContext);
for (const id of ['wichat-window','wichat-window-close','wichat-pet']) {
 assert.equal(element(id).hidden,true,`${id} is hidden immediately after expiry`);
 assert.equal(element(id).open,false,`${id} leaves the top layer after expiry`);
}
assert.equal(authContext.conversationDeleteAnimating,false);
assert.equal(authContext.messageDeleteAnimating,false);
assert.match(source,/function saveWindowGeometry[\s\S]*?is-window-flying[\s\S]*?return;/,'flight frames must not overwrite saved window geometry');
const index=fs.readFileSync('templates/manager/index.html','utf8');
assert.ok(index.indexOf('wichat/window-motion.js')<index.indexOf('wichat/wichat.js'),'flight helper loads before WiChat');
console.log('PASS WiChat flight geometry, reverse, capture settle, reduced motion and dismiss bindings');

const css=fs.readFileSync('static/manager/wichat/wichat.css','utf8');
assert.match(css,/\.wichat-window\.is-window-flying\s*\{[^}]*will-change:\s*transform,\s*opacity/,'promote only the moving window during flight');

const placeWindow = source.slice(source.indexOf('  function placeWindow()'), source.indexOf('  function saveWindowGeometry'));
function openedWindow(innerWidth, innerHeight, position) {
 const win={style:{}};
 vm.runInNewContext(placeWindow+'\nplaceWindow();', {innerWidth, innerHeight, $:()=>win, savedWindowPosition:()=>position});
 return win.style;
}
assert.equal(openedWindow(1400,900,null).left,'210px','center the larger default width');
assert.equal(openedWindow(1400,900,null).top,'120px','center the larger default height');
assert.equal(openedWindow(1400,900,{width:920,height:620}).left,'210px','upgrade the previous saved default');
assert.equal(openedWindow(1400,900,{width:920,height:620,manualSize:true}).width,'920px','honor an explicitly chosen size');
assert.equal(openedWindow(850,600,{width:1100,height:700}).width,'834px','clamp a restored size to the viewport');
assert.equal(openedWindow(390,700,{width:1100,height:700}).left,'6px','keep the mobile inset');
