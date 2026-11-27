(function(root){
  'use strict';
  function trigger(value,caret){
    const prefix=value.slice(0,caret);
    const match=prefix.match(/(?:^|[^A-Za-z0-9_@"/])(@)([^\s]*)$/)||prefix.match(/(?:^|\s)(\/)([^\s]*)$/);
    return match?{kind:match[1],query:match[2],start:caret-match[2].length-1,end:caret}:null;
  }
  function choices(current,files,directories,tools){
    if(!current)return [];
    let items;
    if(current.kind==='/')items=tools.map(item=>({value:item.id,label:item.name,detail:`/${item.id}`,kind:'tool'}));
    else {
      const dirs=new Set(directories.map(item=>typeof item==='string'?item:item.path).filter(Boolean));
      files.forEach(file=>{const parts=file.path.split('/');for(let i=1;i<parts.length;i++)dirs.add(parts.slice(0,i).join('/'));});
      items=[...Array.from(dirs,path=>({value:path+'/',label:path+'/',detail:'文件夹',kind:'directory'})),...files.map(file=>({value:file.path,label:file.path,detail:'文件',kind:'file'}))];
    }
    const query=current.query.toLocaleLowerCase();
    return items.filter(item=>(item.label+' '+item.value).toLocaleLowerCase().includes(query)).sort((a,b)=>Number(b.value.toLocaleLowerCase().startsWith(query))-Number(a.value.toLocaleLowerCase().startsWith(query))||a.value.localeCompare(b.value)).slice(0,40);
  }
  function insert(value,current,item){
    const token=current.kind==='@'?'@'+JSON.stringify(item.value):'/'+item.value;
    return {value:value.slice(0,current.start)+token+' '+value.slice(current.end),caret:current.start+token.length+1};
  }
  function attach(input,menu,getData){
    let current=null,items=[],active=0,composing=false;
    input.setAttribute('role','combobox');input.setAttribute('aria-autocomplete','list');
    input.setAttribute('aria-controls',menu.id);input.setAttribute('aria-expanded','false');
    function close(){menu.hidden=true;input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');current=null;}
    function select(index){
      if(!current||!items[index])return;
      const next=insert(input.value,current,items[index]);
      if(next.value.length>input.maxLength)return;
      input.value=next.value;input.focus();input.setSelectionRange(next.caret,next.caret);close();
      input.dispatchEvent(new Event('input',{bubbles:true}));
    }
    function paint(){
      menu.replaceChildren();
      if(!items.length){const empty=document.createElement('div');empty.className='agent-work-completion-empty';empty.textContent=current.kind==='@'?'没有匹配的文件或目录':'没有匹配的工具';menu.append(empty);input.removeAttribute('aria-activedescendant');}
      items.forEach((item,index)=>{
        const option=document.createElement('button');option.type='button';option.className='agent-work-completion-option';option.id=menu.id+'-'+index;
        option.setAttribute('role','option');option.setAttribute('aria-selected',String(index===active));option.tabIndex=-1;
        const label=document.createElement('span');label.textContent=item.label;const detail=document.createElement('small');detail.textContent=item.detail;
        option.append(label,detail);option.addEventListener('click',()=>select(index));menu.append(option);
        if(index===active)input.setAttribute('aria-activedescendant',option.id);
      });
      menu.querySelector('[aria-selected="true"]')?.scrollIntoView({block:'nearest'});
    }
    function update(){
      if(composing||input.disabled||input.selectionStart!==input.selectionEnd){close();return;}
      current=trigger(input.value,input.selectionStart);
      if(!current){close();return;}
      const data=getData();items=choices(current,data.files,data.directories,data.tools);active=0;
      menu.hidden=false;input.setAttribute('aria-expanded','true');paint();
    }
    input.addEventListener('input',update);input.addEventListener('click',update);
    input.addEventListener('compositionstart',()=>{composing=true;close();});
    input.addEventListener('compositionend',()=>{composing=false;update();});
    input.addEventListener('blur',close);
    menu.addEventListener('mousedown',event=>event.preventDefault());
    input.addEventListener('keydown',event=>{
      if(composing||event.isComposing||event.keyCode===229||menu.hidden)return;
      if(event.key==='Tab'&&!items.length){close();return;}
      if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();return;}
      if(['ArrowDown','ArrowUp','Tab'].includes(event.key)||(event.key==='Enter'&&!event.shiftKey)){
        event.preventDefault();event.stopImmediatePropagation();
        if(event.key==='Enter'||event.key==='Tab'){select(active);return;}
        if(items.length){active=(active+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;paint();}
      }else if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key))close();
    });
    close();return {close};
  }
  const api={trigger,choices,insert,attach};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.AgentWorkComposer=api;
})(typeof window==='undefined'?globalThis:window);
