const assert=require('assert');
const {trigger,choices,insert,attach}=require('../../static/manager/agent-studio/work-composer.js');
assert.equal(trigger('a@b.com',7),null);
assert.equal(trigger('hello',5),null);
assert.equal(trigger('看看@',3).kind,'@');
const current=trigger('请看 @src',7);
assert.equal(current.kind,'@');
const files=[{path:'src/a b.md'},{path:'src2/a.md'}];
const refs=choices(trigger('@',1),files,[{path:'empty'}],[]);
assert(refs.some(item=>item.value==='empty/'));
assert(refs.some(item=>item.value==='src/'));
const selected=insert('请看 @src 后文',current,refs.find(item=>item.value==='src/a b.md'));
assert.equal(selected.value,'请看 @"src/a b.md"  后文');
assert.deepEqual(choices(trigger('/read',5),[],[],[{id:'read_file',name:'读取文件'},{id:'write_file',name:'写入文件'}]).map(item=>item.value),['read_file']);

class Element {
  constructor(){this.listeners={};this.attrs={};this.children=[];this.value='';this.id='completion';this.maxLength=8000;this.selectionStart=this.selectionEnd=0;}
  addEventListener(type,fn){(this.listeners[type]??=[]).push(fn);}
  setAttribute(key,value){this.attrs[key]=value;}
  removeAttribute(key){delete this.attrs[key];}
  replaceChildren(){this.children=[];}
  append(...nodes){this.children.push(...nodes);}
  querySelector(){return null;}
  focus(){}
  setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;}
  dispatchEvent(event){for(const fn of this.listeners[event.type]||[])fn(event);}
}
global.document={createElement:()=>new Element()};
const input=new Element(),menu=new Element();
attach(input,menu,()=>({files,directories:[],tools:[{id:'read_file',name:'读取文件'}]}));
function inputText(value){input.value=value;input.setSelectionRange(value.length,value.length);input.dispatchEvent({type:'input'});}
function key(key,extra={}){let prevented=false;input.dispatchEvent({type:'keydown',key,preventDefault(){prevented=true;},stopImmediatePropagation(){},...extra});return prevented;}
inputText('@');assert.equal(menu.hidden,false);
assert.equal(key('Enter',{isComposing:true}),false);
assert.equal(key('ArrowDown'),true);
assert.equal(key('Enter'),true);assert(input.value.startsWith('@"'));assert.equal(menu.hidden,true);
inputText('/read');assert.equal(key('Tab'),true);assert.equal(input.value,'/read_file ');
inputText('@missing');assert.equal(menu.children.length,1);assert.equal(key('Escape'),true);assert.equal(menu.hidden,true);
inputText('@');input.dispatchEvent({type:'blur'});assert.equal(menu.hidden,true);
console.log('PASS work completion matching, quoting, keyboard, IME and dismissal');
