const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const script = fs.readFileSync(path.join(__dirname, '../../static/manager/agent-studio/agent-studio.js'), 'utf8');
const source = script.slice(script.indexOf('  async function sendWorkMessage('), script.indexOf('  function renderCollectionSummary('));
const progressFormatter=script.slice(script.indexOf('  function workProgressText('),script.indexOf('  async function sendWorkMessage('));
function node() {
  const classes=new Set(),attributes={};
  return {value:'测试问题',disabled:false,isConnected:true,children:[],attributes,classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name)},append(...items){this.children.push(...items);},setAttribute(name,value){attributes[name]=value;},querySelectorAll(){return [];},querySelector(){return {};},remove(){this.isConnected=false;}};
}
(async()=>{
  for(const mode of ['success','runtime_error','sync_error','cancel','saving','attachments']) {
    const nodes={},rendered=[],alerts=[];
    const progressContent={children:[],append(...items){this.children.push(...items);}};
    const assistantArticle={dataset:{workMessageId:'message-1'},querySelector:selector=>selector==='.chat-message-content'?progressContent:null};
    const messageRoot=node();
    let messagesLoaded=false;
    messageRoot.querySelectorAll=selector=>selector==='.chat-message:not(.user)'&&messagesLoaded?[assistantArticle]:[];
    nodes.agentStudioWorkMessages=messageRoot;
    let markFetchStarted,markProgressStarted;
    const fetchStarted=mode==='sync_error'?Promise.resolve():new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(new Error(`fetch not reached: ${mode}`)),1500);markFetchStarted=()=>{clearTimeout(timeout);resolve();};});
    const progressStarted=new Promise(resolve=>{markProgressStarted=resolve;});
    const response = {};
    const context=vm.createContext({
      el:id=>nodes[id]||(nodes[id]=node()),workAgent:{id:1},activeWorkConversationId:'2',workIsSending:false,workIsStopping:false,workCanStop:false,workStopRequested:false,workRunController:null,workServerRevision:'rev-1',workClosing:false,workHistoryBusy:false,workManualUploadPromise:null,workDownloadAllPromise:null,workComposerCompletion:{close(){}},workServerOnly:false,workFiles:[],base:'/api',syncWorkProject:async()=>{if(mode==='sync_error')throw new Error('同步冲突');},renderWorkConversations(){},
      document:{createElement:node},Date,AbortController,setInterval:()=>1,clearInterval(){},setTimeout, setWorkspaceStatus(){},toolNames:{},
      workPendingFiles:mode==='attachments'?[{name:'notes.txt'}]:[],
      renderWorkPendingFiles(){},
      uploadChatAttachmentFiles:async(files,_anchor,signal)=>{
        assert.equal(files[0].name,'notes.txt');
        assert.ok(signal);
        return [{file_id:'notes-1'}];
      },
      renderWorkMessages:(messages,append)=>{assert.equal(append,true);rendered.push(...messages);},
      api:async url=>{assert.match(url,/workspace\/wait-idle$/);return {idle:true,revision:'rev-1'};},
      fetch:async(url,options)=>{
        const body=JSON.parse(options.body);
        assert.equal(body.content,'测试问题');
        assert.deepEqual(body.attachments,mode==='attachments'?[{file_id:'notes-1'}]:undefined);
        assert.ok(options.signal);markFetchStarted();return response;
      },
      readWorkProgress:async(_response,onProgress)=>{onProgress({stage:'queue',status:'completed'});onProgress({stage:'model',status:'completed',call:1,response_chars:2});markProgressStarted();if(mode==='runtime_error')throw new Error('请求失败');if(mode==='cancel')return new Promise((resolve,reject)=>_responseSignal.addEventListener('abort',()=>reject(Object.assign(new Error('aborted'),{name:'AbortError'})),{once:true}));if(mode==='saving'){onProgress({stage:'saving',status:'running'});assert.equal(nodes.agentStudioWorkSend.textContent,'保存中…');assert.equal(nodes.agentStudioWorkSend.disabled,true);assert.equal(nodes.agentStudioWorkSend.classList.contains('stop'),false);}return {files:[]};},
      loadWorkConversations:async()=>{messagesLoaded=true;},loadWorkConversation:async()=>{messagesLoaded=true;},renderWorkspaceFiles(){},uiAlert:async message=>alerts.push(message),
    });
    let _responseSignal;
    const originalFetch=context.fetch;
    context.fetch=async(url,options)=>{_responseSignal=options.signal;return originalFetch(url,options);};
    vm.runInContext(progressFormatter+source,context);
    const sending=context.sendWorkMessage({preventDefault(){}});
    if(mode!=='sync_error'){await fetchStarted;await progressStarted;}
    assert.equal(nodes.agentStudioWorkInput.value,'','input must clear before the response');
    assert.equal(rendered.length,1,'user message must appear before the response');
    assert.equal(rendered[0].role,'user');
    assert.equal(rendered[0].content,'测试问题');
    if(mode==='saving'){
      assert.equal(nodes.agentStudioWorkSend.textContent,'保存中…');
      assert.equal(nodes.agentStudioWorkSend.disabled,true);
      assert.equal(nodes.agentStudioWorkSend.classList.contains('stop'),false);
    }else{
      assert.equal(nodes.agentStudioWorkSend.textContent,'停止');
      assert.equal(nodes.agentStudioWorkSend.disabled,false);
      assert.equal(nodes.agentStudioWorkSend.classList.contains('stop'),true);
    }
    if(mode==='cancel'){
      await context.sendWorkMessage({preventDefault(){}});
      assert.equal(nodes.agentStudioWorkSend.textContent,'正在停止…');
      assert.equal(nodes.agentStudioWorkSend.disabled,true);
      assert.equal(rendered.length,1,'stopping must not submit a duplicate message');
    }
    await sending;
    assert.equal(nodes.agentStudioWorkInput.disabled,false);
    assert.equal(nodes.agentStudioWorkSend.disabled,false);
    assert.equal(context.workIsSending,false);
    assert.equal(alerts.length,['success','cancel','saving','attachments'].includes(mode)?0:1);
    assert.equal(context.workPendingFiles.length,0);
    assert.equal(nodes.agentStudioWorkInput.value,mode==='sync_error'?'测试问题':'');
    if(mode==='success'){
      assert.equal(progressContent.children.length,1,'completed assistant answer should retain its process');
      assert.equal(progressContent.children[0].open,false,'retained process should start collapsed');
      assert.match(progressContent.children[0].children[0].textContent,/查看执行过程/);
    }
  }
  console.log('PASS work send: stop state, cooperative cancel, duplicate prevention, and success/error cleanup');
})().catch(error=>{console.error(error);process.exitCode=1;});
