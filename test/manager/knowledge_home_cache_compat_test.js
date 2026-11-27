const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js','utf8');
function extract(start, end) { return source.slice(source.indexOf(start),source.indexOf(end,source.indexOf(start))); }
async function run(cache) {
  const nodes = new Map(); let requests=0, renders=0;
  const context = {
    window:cache ? {ManagerReadCache:cache} : {},
    $:id=>{if(!nodes.has(id))nodes.set(id,{value:'all',hidden:true,innerHTML:''});return nodes.get(id);},
    request:async()=>{requests++;return {categories:[],statistics:{},hot:[{id:'one'}],leaders:[],questions:[],history:[]};},
    renderStatistics(){},renderSearchCategories(){},renderItems(){renders++;},renderLeaders(){},renderHistory(){},openUpload(){},esc:String,
  };
  vm.createContext(context);vm.runInContext('let categories=[],loaded=false;',context);
  vm.runInContext(extract('  async function loadHome(', '\n  function showDialog('),context);
  await context.loadHome(false);
  assert.equal(requests,1);assert.equal(renders,1,'home renders even with old or missing cache helpers');
}
(async()=>{
  await run();
  await run({load:async(key,ttl,loader,render)=>render(await loader())});
  await run({clearError(){},load:async(key,ttl,loader,render)=>render(await loader())});
  const nodes={knowledgeHotList:{},'view-knowledge-base':{}};
  const context={window:{},$:id=>nodes[id],loadHome:async()=>{throw Error('读取失败');},renderItems:(node,items,error)=>{node.error=error;}};
  vm.createContext(context);vm.runInContext('let loaded=false;',context);
  vm.runInContext(source.split('\n').find(line=>line.includes('window.loadKnowledgeBase =')),context);
  await context.window.loadKnowledgeBase();
  assert.equal(nodes.knowledgeHotList.error,'读取失败','load failure stays visible without cache notice helper');
  console.log('PASS knowledge home with missing, older, and current cache helpers');
})().catch(error=>{console.error(error);process.exitCode=1;});
