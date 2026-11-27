const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/manager/knowledge-base/knowledge-base.js','utf8');
let handler,closed=0;
const preview={hidden:false};
const context={
  $:()=>preview,closePreview:()=>{closed++;preview.hidden=true;},
  document:{addEventListener:(name,callback)=>{if(name==='pointerdown')handler=callback;}},
};
vm.createContext(context);
const start=source.indexOf("  document.addEventListener('pointerdown', event => {\n    if (!$('knowledgePreview').hidden");
assert.ok(start>=0,'outside pointer handler exists');
const end=source.indexOf('  });',start)+5;
vm.runInContext(source.slice(start,end),context);
handler({target:{closest:selector=>selector==='#knowledgePreview .knowledge-dialog-panel'?{}:null}});
assert.equal(closed,0,'clicking the preview panel keeps it open');
handler({target:{closest:selector=>selector==='[data-knowledge-item]'?{}:null}});
assert.equal(closed,0,'clicking a knowledge card keeps the preview open for direct switching');
handler({target:{closest:()=>null}});
assert.equal(closed,1,'clicking blank page closes the preview');
handler({target:{closest:()=>null}});
assert.equal(closed,1,'clicks do nothing once the preview is hidden');
assert.match(source,/const button = event\.target\.closest\('\[data-knowledge-item\]'\);\s*if \(button\) void openItem\(button\.dataset\.knowledgeItem\)/,'clicking another knowledge card continues to switch the preview');
console.log('PASS outside click retracts preview while card clicks can switch knowledge');
