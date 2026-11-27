const managerChatModeStorage='myai_manager_chat_mode';
const managerChatEmbedded=Boolean(document.body?.dataset?.chatAppId);
const managerChat={embedded:managerChatEmbedded,userCode:'',sessions:[],currentId:'',mode:!managerChatEmbedded&&localStorage.getItem(managerChatModeStorage)==='search'?'search':'llm',sqlMode:managerChatSqlMode,activeRuns:new Map(),selectedIds:[],batchMode:false};let managerCurrentUser=null;
if (!managerChatEmbedded) {
    initManagerUpload();
    initManagerAttachments();
    prepareViewScroll();
}
const renderManagerMarkdownBase=renderManagerMarkdown;
renderManagerMarkdown=function(content){const wrapper=document.createElement('div');wrapper.innerHTML=renderManagerMarkdownBase(content);const used=new Set();wrapper.querySelectorAll('h1,h2,h3,h4,h5,h6').forEach(heading=>{let id=managerMarkdownSlug(heading.textContent);const base=id;let index=2;while(used.has(id))id=`${base}-${index++}`;used.add(id);heading.id=id;});return wrapper.innerHTML;};
if (!managerChatEmbedded) initApiWorkbench();
const markdownWithLineNumbers=renderManagerMarkdownWithLineNumbers;
renderManagerMarkdown=markdownWithLineNumbers;initChatAlignment();
initManagerVisualEffects();
initManagerPageStyles();
