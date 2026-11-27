const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/shared/card-delete-motion.js', 'utf8');
async function check({reduce=false, broken=false, reject=false, collapse=true, particleDuration, collapseGap, expectedEnd}={}) {
  const animations=[], overlays=[], sizes=[];
  const animate=(frames,options)=>{if(broken)throw Error('interrupted');const animation={frames,options,finished:reject?Promise.reject(Error('cancelled')):Promise.resolve(),cancelled:false,cancel(){this.cancelled=true;}};animations.push(animation);return animation;};
  const context={window:{matchMedia:()=>({matches:reduce})}, document:{body:{append:overlay=>overlays.push(overlay)},createElement:()=>({style:{},setAttribute(){},append(particle){sizes.push(Number(particle.style.cssText.match(/width:([\d.]+)px/)[1]));},animate,remove(){this.removed=true;}})}};
  vm.runInNewContext(source,context);
  await context.animateManagerCardDelete(null);
  const options={collapse};
  if(particleDuration!==undefined)options.particleDuration=particleDuration;
  if(collapseGap!==undefined)options.collapseGap=collapseGap;
  await context.animateManagerCardDelete({animate,getBoundingClientRect:()=>({left:0,top:0,width:220,height:70})}, options);
  if(reduce){assert.equal(overlays.length,0);return;}
  assert.equal(overlays[0].removed,true);
  assert.ok(animations.every(item=>item.cancelled));
  if(!broken){
    assert.equal(animations.length,collapse?170:169);
    assert.equal(Math.max(...animations.map(item=>item.options.duration+(item.options.delay||0))),expectedEnd||1000);
    assert.equal(animations[0].options.duration,particleDuration||662.5);
    assert.equal(animations[168].options.duration,475);
    const frames = animations[168].frames;
    assert.equal(frames[0].maskImage, 'linear-gradient(to right, transparent 40%, black 60%)');
    assert.equal(frames[1].maskImage, frames[0].maskImage);
    assert.equal(frames[0].maskSize, '250% 100%');
    assert.equal(frames[0].maskPosition, '100% 0');
    assert.equal(frames[1].maskPosition, '0% 0');
    assert.ok(sizes.every(size => size >= 2.5 && size <= 11));
    assert.ok(sizes.some(size => size >= 8.5) && sizes.filter(size => size <= 5).length > 140);
    if(collapse){assert.equal(animations[169].options.delay,475);assert.equal(animations[169].frames[1].marginBottom,`${-(collapseGap||0)}px`);}
    for(const animation of animations.slice(0,168)){
      const offsets=animation.frames[2].transform.match(/translate\(([-.\d]+)px,([-.\d]+)px\)/);
      assert.ok(offsets, 'particle uses an outward translation');
      assert.ok(Number(offsets[1])>=40&&Number(offsets[1])<=140);
      assert.ok(Number(offsets[2])>=-60&&Number(offsets[2])<=35);
    }
  }
}
(async()=>{await check();await check({collapse:false});await check({particleDuration:487.5,expectedEnd:825});await check({particleDuration:487.5,collapseGap:5,expectedEnd:825});await check({reduce:true});await check({broken:true});await check({reject:true});
const dialogOverlays=[];
const dialogRoot={append:overlay=>dialogOverlays.push(overlay)};
const dialogAnimation={finished:Promise.resolve(),cancel(){}};
const dialogContext={window:{matchMedia:()=>({matches:false})},document:{body:{append:()=>{}},createElement:()=>({style:{},setAttribute(){},append(){},animate:()=>dialogAnimation,remove(){}})}};
vm.runInNewContext(source,dialogContext);
await dialogContext.animateManagerCardDelete({closest:()=>dialogRoot,animate:()=>dialogAnimation,getBoundingClientRect:()=>({left:0,top:0,width:220,height:70})},{collapse:false});
assert.equal(dialogOverlays.length,1,'particles render inside an open dialog instead of behind its top layer');
const dialogParticles=[];
const offsetRoot={append(){},getBoundingClientRect:()=>({left:100,top:40})};
const offsetContext={window:{matchMedia:()=>({matches:false})},document:{body:{append:()=>{}},createElement:()=>{const item={style:{},setAttribute(){},append(){},animate:()=>({finished:Promise.resolve(),cancel(){}}),remove(){}};dialogParticles.push(item);return item;}}};
vm.runInNewContext(source,offsetContext);
await offsetContext.animateManagerCardDelete({closest:()=>offsetRoot,animate:()=>({finished:Promise.resolve(),cancel(){}}),getBoundingClientRect:()=>({left:120,top:60,width:210,height:60})},{collapse:false});
const particle=dialogParticles.find(item=>/border-radius:50%/.test(item.style.cssText||''));
const left=Number((particle?.style.cssText.match(/left:([\d.]+)px/)||[])[1]);
const top=Number((particle?.style.cssText.match(/top:([\d.]+)px/)||[])[1]);
assert.ok(left>=20&&left<30,'dialog particles are positioned relative to the dialog origin');
assert.ok(top>=20&&top<30,'dialog particle vertical coordinates account for the dialog offset');
const popoverOverlays=[];
const popoverRoot={append:overlay=>popoverOverlays.push(overlay)};
const popoverContext={window:{matchMedia:()=>({matches:false})},document:{body:{append:()=>{}},createElement:()=>({style:{},setAttribute(){},append(){},animate:()=>({finished:Promise.resolve(),cancel(){}}),remove(){}})}};
vm.runInNewContext(source,popoverContext);
await popoverContext.animateManagerCardDelete({
  closest:selector=>{assert.ok(selector.includes('[popover]:popover-open'),'particle host lookup includes open popovers');return popoverRoot;},
  animate:()=>({finished:Promise.resolve(),cancel(){}}),
  getBoundingClientRect:()=>({left:120,top:60,width:210,height:60}),
},{collapse:false});
assert.equal(popoverOverlays.length,1,'particles render inside a top-layer WiChat popover instead of behind it');
assert.equal(popoverOverlays[0].style.position,'absolute','popover particles use the popover as their containing box');
const index=fs.readFileSync('templates/manager/index.html','utf8');
assert.ok(index.indexOf('shared/card-delete-motion.js')<index.indexOf('wichat/wichat.js'));
assert.match(index,/shared\/card-delete-motion\.js\?v=[^"\s]*20261104-chat-reflow-sync-01/,'shared delete motion uses the refreshed cache key');
assert.match(index,/shared\/card-delete-motion\.js\?v=[^"\s]*20261104-grid-gap-settle-01/,'shared delete motion refreshes after grid-gap compensation');
assert.match(fs.readFileSync('templates/manager/scripts.html','utf8'),/chat\/sessions\.js\?v=[^"\s]*20261104-reflow-sync-01/,'chat sessions use the refreshed cache key');
for(const path of ['static/manager/agent-studio/agent-studio.js','static/manager/wichat/wichat.js','static/manager/chat/sessions.js'])assert.match(fs.readFileSync(path,'utf8'),/animateManagerCardDelete\(/);
assert.match(fs.readFileSync('static/manager/chat/sessions.js','utf8'),/animateManagerCardDelete\(row,\{particleDuration:487\.5,collapseGap\}\)/,'chat deletion finishes with the 825ms row collapse');
console.log('PASS shared card particles, reduced motion, cancellation, cleanup and loading order');})().catch(error=>{console.error(error);process.exitCode=1;});

(async()=>{
const targetParticles=[];
const targetRoot={append(){},getBoundingClientRect:()=>({left:100,top:40})};
const targetContext={window:{matchMedia:()=>({matches:false})},document:{body:{append:()=>{}},createElement:()=>{const item={style:{},setAttribute(){},append(){},animate:()=>({finished:Promise.resolve(),cancel(){}}),remove(){}};targetParticles.push(item);return item;}}};
vm.runInNewContext(source,targetContext);
await targetContext.animateManagerCardDelete(
  {closest:()=>targetRoot,animate:()=>({finished:Promise.resolve(),cancel(){}}),getBoundingClientRect:()=>({left:0,top:0,width:500,height:80})},
  {collapse:false,particleTarget:{getBoundingClientRect:()=>({left:300,top:50,width:100,height:40})}},
);
const targetParticle=targetParticles.find(item=>/border-radius:50%/.test(item.style.cssText||''));
const targetLeft=Number((targetParticle?.style.cssText.match(/left:([\d.]+)px/)||[])[1]);
const targetTop=Number((targetParticle?.style.cssText.match(/top:([\d.]+)px/)||[])[1]);
assert.ok(targetLeft>=200&&targetLeft<204,'particles start at the target element, not the full row');
assert.ok(targetTop>=10&&targetTop<17,'particles use the target element vertical range');
console.log('PASS card particles can be constrained to the chat bubble instead of the full row');
})().catch(error=>{console.error(error);process.exitCode=1;});
