const assert=require('assert');
const fs=require('fs');
const path=require('path');
const vm=require('vm');

const script=fs.readFileSync(path.join(__dirname,'../../static/manager/agent-studio/agent-studio.js'),'utf8');
const source=script.slice(script.indexOf('  function renderWorkspaceFiles() {'),script.indexOf('  function updateDownloadAllButton() {'));

class Element {
  constructor(tagName='div'){
    this.tagName=tagName.toUpperCase();
    this.children=[];
    this.dataset={};
    this.classList={add(){}};
    this.scrollTop=0;
    this.value='';
  }
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=[...items];}
  setAttribute(){}
  querySelectorAll(){
    const found=[];
    const visit=node=>{
      for(const child of node.children||[]){
        if(child.tagName==='DETAILS'&&child.dataset.workspaceDirectory)found.push(child);
        visit(child);
      }
    };
    visit(this);
    return found;
  }
}

function createTree(){
  const root=new Element('div');
  const search=new Element('input');
  const nodes={agentStudioWorkspaceFiles:root,agentStudioWorkspaceSearch:search};
  const context=vm.createContext({
    document:{createElement:tag=>new Element(tag)},
    el:id=>nodes[id],
    setText(){},updateDownloadAllButton(){},workspaceFileWasDownloaded:()=>false,
    workFiles:[],workDirectoryState:{directories:[{path:'source'},{path:'source/nested'},{path:'docs'}]},
    workSyncConflicts:new Map(),workAgent:{id:1},workUploadDirectory:'',
  });
  vm.runInContext(`${source}\nglobalThis.render=renderWorkspaceFiles;`,context);
  return {root,search,context};
}

function foldersDefaultCollapsedAndManualStatePersists(){
  const {root,context}=createTree();
  context.render();
  const folders=()=>new Map(root.querySelectorAll().map(folder=>[folder.dataset.workspaceDirectory,folder]));
  assert.equal(folders().get('source/nested').children[0].children.length,2,'folder row has no inline action');
  assert.deepEqual([...folders()].map(([path,folder])=>[path,folder.open]),[
    ['source',false],['source/nested',false],['docs',false],
  ]);

  folders().get('source').open=true;
  context.render();
  assert.equal(folders().get('source').open,true,'manually expanded folder should stay expanded after rerender');
  assert.equal(folders().get('docs').open,false,'collapsed folder should stay collapsed after rerender');
}

function searchExpandsFoldersContainingMatches(){
  const {root,search,context}=createTree();
  context.render();
  search.value='needle';
  context.workFiles=[{path:'source/nested/needle.txt',status:'synced',content_sha256:'hash'}];
  context.render();
  const folders=new Map(root.querySelectorAll().map(folder=>[folder.dataset.workspaceDirectory,folder]));
  assert.equal(folders.get('source').open,true);
  assert.equal(folders.get('source/nested').open,true);
}

function folderMenuCreatesInRightClickedDirectory(){
  const menu=new Element();
  Object.assign(menu,{
    matches:()=>false,hidePopover(){},showPopover(){},style:{},
    getBoundingClientRect:()=>({width:120,height:140}),querySelector:()=>null,
  });
  const edits=[];
  const previews=[];
  const context=vm.createContext({
    el:()=>menu,window:{innerWidth:800,innerHeight:600},
    document:{createElement:()=>Object.assign(new Element('button'),{
      addEventListener(type,handler){this[type]=handler;},
    })},
    editWorkspaceTree:(...args)=>edits.push(args),
    openWorkspaceFilePreview:path=>previews.push(path),
    workUploadDirectory:'docs',workspaceDrag:null,workspaceFolder:()=>undefined,
    renderWorkspaceFiles(){},
    workDirectoryState:{directories:[{path:'source/nested'}]},
  });
  const menuSource=script.slice(script.indexOf('  function showWorkspaceMenu('),
    script.indexOf('  async function handleManualProjectUpload('));
  vm.runInContext(menuSource,context);
  const event={clientX:10,clientY:10};
  context.showWorkspaceMenu(event,null,'source/nested');
  assert.deepEqual(menu.children.map(button=>button.textContent),
    ['新建文件','新建文件夹','下载文件夹','删除文件夹']);
  menu.children[0].click();
  menu.children[1].click();
  context.showWorkspaceMenu(event,null,'');
  menu.children[0].click();
  const selectSource=script.slice(script.indexOf('  function selectWorkspaceDirectory('),
    script.indexOf('  async function editWorkspaceTree('));
  const clickStart=script.indexOf("  workspaceTree.addEventListener('click',");
  const clickSource=script.slice(clickStart,script.indexOf("  el('agentStudioWorkspaceSearch').addEventListener",clickStart));
  context.workspaceTree={addEventListener(type,handler){this[type]=handler;}};
  vm.runInContext(selectSource+clickSource,context);
  const file={dataset:{workspaceRead:'docs/notes.md'}};
  const fileTarget={closest:selector=>selector==='[data-workspace-read]'?file:null};
  context.workspaceTree.click({target:fileTarget,detail:1});
  assert.deepEqual(previews,[],'a single mouse click does not open the file');
  context.workspaceTree.click({target:fileTarget,detail:2});
  context.workspaceTree.click({target:fileTarget,detail:0});
  file.disabled=true;
  context.workspaceTree.click({target:fileTarget,detail:2});
  assert.deepEqual(previews,['docs/notes.md','docs/notes.md']);

  context.workspaceTree.click({target:{closest:selector=>selector==='.agent-studio-work-file'?{}:null}});
  assert.equal(context.workUploadDirectory,'docs','file row status is not blank space');
  context.workspaceTree.click({target:{closest:()=>null}});
  assert.equal(context.workUploadDirectory,'');
  context.showWorkspaceMenu(event,null,'');
  menu.children[0].click();
  menu.children[1].click();
  assert.deepEqual(edits,[
    ['create_file','','source/nested'],
    ['create_directory','','source/nested'],
    ['create_file','','docs'],
    ['create_file','',''],
    ['create_directory','',''],
  ]);
}

foldersDefaultCollapsedAndManualStatePersists();
searchExpandsFoldersContainingMatches();
folderMenuCreatesInRightClickedDirectory();
console.log('PASS Agent Studio workspace folder tree and folder context menu');
