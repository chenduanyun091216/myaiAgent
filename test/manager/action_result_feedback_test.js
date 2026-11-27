const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
async function main(){
 const alerts=[];let refreshed=0;
 const source=fs.readFileSync('static/manager/data-management/strategies.js','utf8');
 const context={dataActionSuccessMessage:()=>"成功",stopDataActionProgress(){},uiAlert:async message=>alerts.push(message)};
 vm.createContext(context);
 vm.runInContext(source.split('\n').find(line=>line.startsWith('async function finishDataAction(')),context);
 await context.finishDataAction(()=>{},{success:true},async()=>refreshed++,'dataDistribution');
 assert.deepEqual(alerts,[],'successful confirmed action must not open a dialog');
 assert.equal(refreshed,1);
 await context.finishDataAction(()=>{},{success:false,message:'写入失败'},async()=>refreshed++,'dataDistribution');
 assert.deepEqual(alerts,['写入失败']);
 assert.equal(refreshed,1);
 const importSource=fs.readFileSync('static/manager/data-management/import.js','utf8');
 const line=importSource.split('\n').find(line=>line.startsWith("document.querySelector('#runDataImport')"));
 let handler,result={type:'complete',success:true,message:'成功'},importAlerts=[];
 const sandbox={document:{querySelector:()=>({addEventListener:(_,fn)=>handler=fn})},$:()=>({classList:{add(){}}}),dataImportValidationMessage:()=>'',uiConfirm:async()=>true,uiAlert:async value=>importAlerts.push(value),updateDataImportProgress(){},dataImportPreview:{total_rows:2},setDataImportResult(){},runDataImportStream:async()=>result};
 vm.createContext(sandbox);vm.runInContext(line,sandbox);
 await handler();assert.deepEqual(importAlerts,[]);
 result={type:'complete',success:false,message:'部分导入失败'};
 await handler();assert.deepEqual(importAlerts,['部分导入失败']);
 sandbox.runDataImportStream=async()=>{throw new Error('网络失败');};
 await handler();assert.deepEqual(importAlerts,['部分导入失败','网络失败']);
 console.log('PASS confirmed actions suppress success dialogs and retain failure feedback');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
