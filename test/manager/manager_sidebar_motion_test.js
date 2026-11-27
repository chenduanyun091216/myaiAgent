const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/manager/navigation-layout.js','utf8');
const motion=source.slice(source.indexOf('let managerNavMotionTarget='),source.indexOf("$('navCollapseBtn')?.addEventListener"));
function setup({reduced=false,nav='expanded',width=270,floating=false}={}){
 const calls=[],animations=[],classes=new Set(),timers=[];
 if(floating)classes.add('floating-sidebar');
 let currentWidth=width;
 const make=(owner)=>(frames,options)=>{let finish;const finished=new Promise(resolve=>finish=resolve);const a={owner,frames,options,finished,cancelled:false,finish(){finish();},cancel(){this.cancelled=true;finish();}};animations.push(a);return a;};
 const contents=Array.from({length:4},()=>({animate:make('item')}));
 const content={animate:make('content')};
 const sidebar={style:{width:''},getBoundingClientRect:()=>({width:currentWidth}),animate:make('sidebar')};
 const shell={dataset:{nav,layout:'rail'},style:{gridTemplateColumns:''},offsetWidth:1440,
  classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name),toggle:(name,force)=>{if(force===undefined){if(classes.has(name))classes.delete(name);else classes.add(name);}else if(force)classes.add(name);else classes.delete(name);}},
  querySelector:selector=>selector===':scope > .sidebar'?sidebar:selector===':scope > .content'?content:null,
  querySelectorAll:()=>contents};
 const context={Array,Promise,$:()=>shell,
  getComputedStyle:el=>el===shell?{getPropertyValue:name=>name==='--manager-nav-expanded-width'?'270px':name==='--manager-nav-collapsed-width'?'80px':'',gridTemplateColumns:shell.dataset.nav==='collapsed'?'80px 1360px':'270px 1170px'}:el===content?{opacity:'1',backgroundColor:'rgb(242, 250, 248)',backgroundImage:'url(test-bg.png)',backgroundSize:'cover',backgroundPosition:'center',backgroundRepeat:'no-repeat',backgroundAttachment:'scroll'}:{opacity:'1'},
  window:{innerWidth:1440,matchMedia:()=>({matches:reduced})},
  setTimeout:(callback,delay)=>{const id=timers.length+1;timers.push({id,callback,delay});return id;},
  clearTimeout:id=>{const index=timers.findIndex(timer=>timer.id===id);if(index>=0)timers.splice(index,1);},
  applyManagerNavCollapsed(value){calls.push(value);shell.dataset.nav=value?'collapsed':'expanded';}};
 vm.createContext(context);vm.runInContext(motion,context);
 return {calls,animations,classes,shell,sidebar,content,timers,
  setWidth:value=>{currentWidth=value;},
  runTimers:()=>{const pending=timers.splice(0);pending.forEach(timer=>timer.callback());},
  toggle:()=>context.toggleManagerNavCollapsed()};
}
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
const finishFrame=async s=>{s.animations.slice().forEach(a=>a.finish());await flush();};
const widthAnimation=s=>s.animations.filter(a=>a.owner==='sidebar'&&a.frames[0]?.width).at(-1);
(async()=>{
 // Collapse: fade labels first, then overlay + 460ms sidebar width animation.
 const collapse=setup();
 const first=collapse.toggle();
 assert.equal(collapse.calls.length,0,'labels stay unchanged during fade out');
 assert.ok(collapse.animations.every(a=>a.owner!=='sidebar'),'width animation waits for the fade out');
 await finishFrame(collapse);
 assert.deepEqual(collapse.calls,[true]);
 assert.ok(collapse.classes.has('nav-reveal'),'sidebar becomes an overlay while the width animates');
 assert.equal(collapse.shell.style.backgroundImage,'url(test-bg.png)','the freed rail copies the content background image');
 assert.equal(collapse.shell.style.backgroundColor,'rgb(242, 250, 248)','the freed rail copies the content background tint');
 const out=widthAnimation(collapse);
 assert.equal(out.options.duration,460,'keeps the existing 460ms duration');
 assert.equal(out.options.easing,'cubic-bezier(.4, 0, .2, 1)','keeps the existing easing');
 assert.deepEqual(Array.from(out.frames,f=>f.width),['270px','80px']);
 assert.equal(collapse.shell.style.gridTemplateColumns,'','collapse lets the content move immediately');
 assert.ok(collapse.classes.has('nav-reveal-grid'),'the content transition is armed while the sidebar retracts');
 assert.ok(collapse.classes.has('nav-reveal-collapse'),'collapse uses the longer content settle');
 assert.equal(collapse.timers.length,0,'collapse needs no delayed content release');
 await finishFrame(collapse);
 await first;
 assert.ok(!collapse.classes.has('nav-reveal'));
 assert.ok(!collapse.classes.has('nav-reveal-grid'));
 assert.ok(!collapse.classes.has('nav-reveal-collapse'));
 assert.equal(collapse.sidebar.style.width,'');
 assert.equal(collapse.shell.style.gridTemplateColumns,'');
 assert.equal(collapse.shell.style.backgroundImage,'','the temporary shell background is cleared');

 // Expand: content stays wide until the growing panel covers it, then releases.
 const expand=setup({nav:'collapsed',width:80});
 const second=expand.toggle();
 await finishFrame(expand);
 assert.deepEqual(expand.calls,[false]);
 const back=widthAnimation(expand);
 assert.deepEqual(Array.from(back.frames,f=>f.width),['80px','270px']);
 assert.equal(expand.shell.style.gridTemplateColumns,'80px minmax(0,1fr)','expand locks the wide content column during the curtain');
 assert.ok(expand.classes.has('nav-reveal-grid'),'expand pre-arms the content transition');
 assert.ok(!expand.classes.has('nav-reveal-collapse'),'expand keeps the shorter content settle');
 assert.equal(expand.timers[0]?.delay,220,'expand releases the content column before the curtain ends');
 expand.runTimers();
 assert.ok(expand.classes.has('nav-reveal-grid'),'expand settles the content width instead of snapping');
 assert.equal(expand.shell.style.gridTemplateColumns,'','the grid lock is released when the content settles');
 await finishFrame(expand);await second;
 assert.ok(!expand.classes.has('nav-reveal'));
 assert.equal(expand.shell.style.gridTemplateColumns,'','expand releases the content column after the curtain closes');
 assert.equal(expand.sidebar.style.width,'');

 for(const nav of ['expanded','collapsed']){
  const floating=setup({nav,width:nav==='expanded'?270:80,floating:true});
  const toggle=floating.toggle();
  await finishFrame(floating);
  assert.ok(floating.classes.has('nav-reveal'));
  assert.equal(floating.shell.style.backgroundImage,'','the floating layout keeps its theme background during motion');
  assert.equal(floating.shell.style.backgroundColor,'','the floating layout keeps its theme tint during motion');
  floating.runTimers();
  await finishFrame(floating);await toggle;
 }

 // Interrupted animation continues from the rendered width.
 const interrupted=setup();
 const a=interrupted.toggle();await finishFrame(interrupted);
 assert.deepEqual(interrupted.calls,[true]);
 interrupted.setWidth(150);
 const b=interrupted.toggle();await finishFrame(interrupted);
 assert.deepEqual(interrupted.calls,[true,false]);
 const resumed=widthAnimation(interrupted);
 assert.deepEqual(Array.from(resumed.frames,f=>f.width),['150px','270px'],'reversal starts from the rendered width');
 interrupted.runTimers();
 assert.ok(interrupted.classes.has('nav-reveal-grid'));
 await finishFrame(interrupted);await Promise.all([a,b]);
 assert.ok(!interrupted.classes.has('nav-reveal'));
 assert.equal(interrupted.shell.style.gridTemplateColumns,'');

 // Rapid clicks: only the last state is applied.
 const rapid=setup();
 const fastA=rapid.toggle();const fastB=rapid.toggle();
 await finishFrame(rapid);
 assert.deepEqual(rapid.calls,[false],'last click wins without stale layout changes');
 rapid.runTimers();
 await finishFrame(rapid);await Promise.all([fastA,fastB]);
 assert.ok(!rapid.classes.has('nav-reveal'));

 // Reduced motion keeps the instant toggle.
 const reduced=setup({reduced:true});
 await reduced.toggle();
 assert.deepEqual(reduced.calls,[true]);
 assert.equal(reduced.animations.length,0);
 assert.ok(!reduced.classes.has('nav-reveal'));

 const css=fs.readFileSync('static/manager/shared/manager-motion.css','utf8');
 assert.match(css,/#shell\.nav-reveal:not\(\[data-layout="topbar"\]\)\s*\{[\s\S]*?transition: none !important/,'reveal mode disables the grid transition');
 assert.match(css,/#shell\.nav-reveal\.nav-reveal-grid:not\(\[data-layout="topbar"\]\)\s*\{[\s\S]*?grid-template-columns 220ms/,'content settles over a short window');
 assert.match(css,/#shell\.nav-reveal\.nav-reveal-grid\.nav-reveal-collapse[\s\S]*?transition-duration: 460ms/,'collapse uses the longer content settle');
 assert.match(css,/#shell\.nav-reveal:not\(\.floating-sidebar, \[data-layout="topbar"\], \[data-theme="midnight"\]\)\s*\{[\s\S]*?var\(--system-bg\)/,'the flat rail uses the content system background');
 assert.match(css,/#shell\.nav-reveal\[data-theme="midnight"\]:not\(\.floating-sidebar, \[data-layout="topbar"\]\)\s*\{\s*background:/,'the dark rail background override only applies to the flat layout');
 assert.match(css,/#shell\.nav-reveal:not\(\[data-layout="topbar"\]\) > \.sidebar\s*\{[\s\S]*?position: (absolute|fixed)/,'reveal mode takes the sidebar out of the grid');
 assert.match(css,/#shell\.nav-reveal:not\(\[data-layout="topbar"\]\) > \.content\s*\{[\s\S]*?grid-column: 2/,'reveal mode pins content to the second column');
 assert.match(css,/--manager-nav-expanded-width: 270px;[\s\S]*?--manager-nav-collapsed-width: 80px;/,'reveal widths stay in sync with the layout');
 console.log('PASS sidebar curtain sequencing, 460ms easing, expand lock/release, interruption, rapid clicks, reduced motion');
})().catch(error=>{console.error(error);process.exitCode=1;});
