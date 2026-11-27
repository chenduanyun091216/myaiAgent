const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const script = fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const source = script.slice(script.indexOf('  function renderWorkMessages('),script.indexOf('  async function loadWorkConversation('));
function element(tagName){return {tagName,children:[],attributes:{},className:'',append(...items){this.children.push(...items);},replaceChildren(){this.children=[];},setAttribute(name,value){this.attributes[name]=value;},get childElementCount(){return this.children.length;}};}

const root=element('div');
const context=vm.createContext({
  document:{createElement:element},window:{},requestAnimationFrame(callback){callback();},
  el:id=>id==='agentStudioWorkMessages'?root:element('div'),
});
vm.runInContext(source,context);
context.renderWorkMessages([{
  role:'assistant',content:'已处理项目文件。',
  trace:[
    {tool:'read_file',status:'completed'},
    {tool:'write_file',status:'completed'},
    {tool:'move_files',status:'completed'},
    {tool:'replace_text',status:'completed'},
    {tool:'generate_document',status:'completed',output:'{"error":"生成失败"}'},
    {tool:'list_directory',status:'completed'},
  ],
  metrics:{
    elapsed_seconds:2.8,generation_seconds:2.74,retry_count:1,
    queue_wait_seconds:0,context_seconds:0,validation_seconds:0,
    file_operation_seconds:0.01,
    token_usage:{input_tokens:1361,output_tokens:387,total_tokens:1748},
  },
}]);

const content=root.children[0].children[1];
const metrics=content.children.find(item=>item.className==='chat-message-metrics');
assert(metrics,'assistant metrics should render');
assert.deepStrictEqual(metrics.children.map(item=>item.textContent),[
  '耗时2.80秒','Token1,748','请求速率141.2tokens/s','文件操作3次',
]);
console.log('PASS work message metrics: duration, tokens, speed, and successful file operations only');
