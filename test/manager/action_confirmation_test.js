const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

// Run each real handler up to its first side effect; confirmation must block it.
const cases=[
 ['users/roles.js',"roleForm.addEventListener('submit'",'const menus='],
 ['templates/actions.js',"$('syncTemplates').onclick=async()=>{",'try{'],
 ['templates/actions.js',"if(duplicate)return uiAlert('模板标识符不能重复');",'let result;'],
 ['vector/documents-ui.js',"$('syncVectorDocuments').onclick=async()=>{",'try{'],
 ['data-management/import.js',"document.querySelector('#runDataImport')",'button.disabled=true;'],
 ...['Distribution','Integration'].flatMap(kind=>[
  ['data-management/strategies.js',`const button=$('runData${kind}')`,'button.disabled=true;'],
  ['data-management/strategies.js',`const button=$('saveData${kind}')`,'button.disabled=true;'],
  ['data-management/strategies.js',`const strategyId=run.dataset.${kind==='Distribution'?'dataRun':'integrationRun'};`, 'const item='],
 ]),
];
async function checkEmbedDelete() {
  const source=fs.readFileSync('static/manager/app-config/embed-apps.js','utf8');
  const start=source.indexOf('remove.onclick = async () => {');
  const end=source.indexOf('    actions.append(',start);
  let resolveConfirm, deletes=0;
  const context=vm.createContext({
    remove:{},save:{},app:{app_id:'demo'},dialog:{open:true},confirmLayer:{},endpoint:'/demo',
    uiConfirm:()=>new Promise(resolve=>{resolveConfirm=resolve;}),
    showManagerModalInLayer:(_,show,...args)=>show(...args),
    post:async(_,options)=>{assert.equal(options.method,'DELETE');deletes++;},
    editor:{querySelectorAll:()=>[],remove(){}},renderEmptyList(){},
  });
  vm.runInContext(source.slice(start,end),context);
  const cancelled=context.remove.onclick();
  assert.equal(deletes,0);
  assert.equal(typeof resolveConfirm,'function','embedded application deletion must use the shared confirmation');
  resolveConfirm(false);
  await cancelled;
  assert.equal(deletes,0);
  const accepted=context.remove.onclick();
  resolveConfirm(true);
  await accepted;
  assert.equal(deletes,1);
}

async function checkAbaoMemoryDialogs() {
  const source=fs.readFileSync('static/manager/wichat/abao-memory.js','utf8');
  const saveStart=source.indexOf("  $('wichat-save-abao-memory')?.addEventListener(");
  const saveEnd=source.indexOf("  document.addEventListener('keydown'",saveStart);
  const edit=source.match(/else if\(button\.dataset\.edit\)\{([^\n]+)\}/)[1];
  let save, resolveConfirm, response=false;
  const posts=[];
  const context=vm.createContext({
    $:()=>({addEventListener:(_,callback)=>{save=callback;}}),
    document:{querySelectorAll:()=>[{dataset:{selectMessage:'7'}}]},
    conversationId:'chat-1', uiConfirm:()=>new Promise(resolve=>{resolveConfirm=resolve;}),
    button:{dataset:{edit:'memory-1',version:'2'},closest:()=>({querySelector:()=>({textContent:'原记忆'})})},
    uiPrompt:async(_,initial)=>{assert.equal(initial,'原记忆');return response;},
    post:async(action,payload)=>posts.push([action,JSON.parse(JSON.stringify(payload))]),
    flash(){},load:async()=>{},
  });
  vm.runInContext(source.slice(saveStart,saveEnd),context);
  const cancelled=save();
  resolveConfirm(false);
  await cancelled;
  assert.equal(posts.length,0);
  const accepted=save();
  context.conversationId='chat-2';
  resolveConfirm(true);
  await accepted;
  assert.deepEqual(posts,[['from-wichat',{conversation_id:'chat-1',message_id:7}]]);
  const editMemory=()=>vm.runInContext(`(async()=>{${edit}})()`,context);
  await editMemory();
  assert.equal(posts.length,1);
  response='更新后的记忆';
  await editMemory();
  assert.deepEqual(posts[1],['update',{id:'memory-1',version:2,content:'更新后的记忆'}]);
}

async function main(){
 await checkEmbedDelete();
 await checkAbaoMemoryDialogs();
 for(const [file,anchor,boundary] of cases){
  const source=fs.readFileSync('static/manager/'+file,'utf8');
  const start=source.indexOf(anchor);
  assert.ok(start>=0,anchor);
  const bodyStart=anchor.startsWith('const ')?start:anchor.startsWith('if(duplicate)')?start+anchor.length:source.indexOf('{',source.indexOf('async',start)>=0&&!anchor.startsWith('if(run)')?source.indexOf('async',start):start)+1;
  const end=source.indexOf(boundary,bodyStart);
  assert.ok(end>=bodyStart,anchor);
  const prefix=source.slice(bodyStart,end);
  let resolveConfirm,reached=0;
  const role={id:3,name:'测试角色',kind:'regular'};
  const context={run:{dataset:{}},dataDistributionSubmitting:new Set(),dataIntegrationSubmitting:new Set(),event:{preventDefault(){}},managerCurrentUser:{is_admin:true},managerRoles:[role],roleForm:{dataset:{roleId:'3'}},$:()=>({}),collection:()=> 'test',uiAlert:()=>{},dataImportValidationMessage:()=>'',uiConfirm:()=>new Promise(resolve=>{resolveConfirm=resolve;}),reached:()=>reached++};
  vm.createContext(context);
  const run=()=>vm.runInContext(`(async()=>{${prefix}\nreached();})()`,context);
  const pending=run();
  assert.equal(reached,0,`${anchor}: no side effect while waiting`);
  assert.equal(typeof resolveConfirm,'function',`${anchor}: confirmation required`);
  resolveConfirm(false);await pending;assert.equal(reached,0,`${anchor}: cancel must not execute`);
  const accepted=run();resolveConfirm(true);await accepted;assert.equal(reached,1,`${anchor}: accept executes once`);
 }
 console.log(`PASS ${cases.length + 2} action confirmation gates and memory edit: pending, cancel, accept`);
}
main().catch(error=>{console.error(error);process.exitCode=1;});
