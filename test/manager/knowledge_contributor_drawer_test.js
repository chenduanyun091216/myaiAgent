const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js','utf8');
const pending=[], rendered=[], titles=[];
const context={sizeScopeCards(){},
  $:()=>({dataset:{}}), showDialog:title=>titles.push(title), renderItems:(node,items,empty)=>rendered.push({items,empty}),
  request:(url,payload)=>new Promise((resolve,reject)=>pending.push({url,payload,resolve,reject})),
  showError:message=>rendered.push({error:message}),
};
vm.createContext(context);vm.runInContext('let currentScope, knowledgeScopeRequest=0;',context);
const start=source.indexOf('  async function openScope(');
vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),context);
(async()=>{
  const first=context.openScope('contributor','alice','Alice');
  assert.equal(titles[0],'Alice贡献的知识');
  assert.equal(JSON.stringify(pending[0].payload),JSON.stringify({scope:'contributor',author:'alice'}));
  const second=context.openScope('contributor','bob','Bob');
  pending[1].resolve({items:[{id:'bob-knowledge'}]});await second;
  pending[0].resolve({items:[{id:'alice-knowledge'}]});await first;
  assert.equal(rendered.length,1,'earlier user response cannot overwrite the current user');
  assert.equal(rendered[0].items[0].id,'bob-knowledge');
  const empty=context.openScope('contributor','empty','Empty');
  pending[2].resolve({items:[]});await empty;
  assert.equal(rendered[1].empty,'该用户还没有贡献知识');
  const closed=context.openScope('contributor','alice');
  vm.runInContext('++knowledgeScopeRequest;',context);
  pending[3].reject(Error('late failure'));await closed;
  assert.equal(rendered.length,2,'closed drawer ignores late errors');
  const failed=context.openScope('contributor','alice');
  pending[4].reject(Error('读取失败'));await failed;
  assert.equal(rendered[2].empty,'读取失败');
  console.log('PASS contributor drawer filtering, loading, empty, error, and stale response handling');
})().catch(error=>{console.error(error);process.exitCode=1;});
