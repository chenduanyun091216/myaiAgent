const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const theme=fs.readFileSync('static/manager/auth/auth-theme.js','utf8');
const bootstrap=fs.readFileSync('static/manager/session-bootstrap.js','utf8');
const check=bootstrap.slice(bootstrap.indexOf('async function checkLogin()'),bootstrap.indexOf("$('loginForm').addEventListener"));
async function main(){
 for(const result of ['success','missing','expired','error']){
  const document={documentElement:{dataset:{}}};
  const form={inert:false};
  const context=vm.createContext({document,$:id=>id==='loginForm'?form:{},location:{search:'?view=runtime-logs&runtime_logs_auto=1'},URLSearchParams,localStorage:{getItem:()=>null}});
  vm.runInContext(theme,context);
  assert.equal(document.documentElement.dataset.runtimeLogsPending,'true');
  let resolveKey,shown='';
  context.window={JxaiResponseCrypto:{loadSessionKey:()=>new Promise(resolve=>{resolveKey=resolve;}),clearKey(){}}};
  context.api=async()=>{if(result==='error')throw Error('offline');return {user:{password_expired:result==='expired'}};};
  context.managerAuthExpired=false;
  context.showLogin=()=>{shown='login';};
  context.showShell=async()=>{assert.equal(document.documentElement.dataset.runtimeLogsPending,'true');shown='logs';};
  context.showRequiredPasswordChange=()=>{shown='password';};
  vm.runInContext(check,context);
  const pending=context.checkLogin();
  assert.equal(shown,'');
  assert.equal(form.inert,false,'the separate log window keeps its own loading surface');
  assert.equal(document.documentElement.dataset.runtimeLogsPending,'true');
  resolveKey(result!=='missing');
  await pending;
  assert.equal(shown,result==='success'?'logs':result==='expired'?'password':'login');
  assert.equal(document.documentElement.dataset.runtimeLogsPending,undefined);
 }
 const document={documentElement:{dataset:{}}};
 vm.runInNewContext(theme,{document,location:{search:'?view=runtime-logs'},URLSearchParams,localStorage:{getItem:()=>null}});
 assert.equal(document.documentElement.dataset.runtimeLogsPending,undefined);
 console.log('PASS log window startup: pending, authenticated, missing session, password expiry and request failure');
}
main().catch(error=>{console.error(error);process.exit(1);});
