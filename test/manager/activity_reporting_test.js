const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/shared/activity-reporting.js', 'utf8');
(async () => {
  const timers = new Map(); let id = 0, calls = 0, fail = true;
  const context = {window: {}, managerCurrentUser: {username:'alice'}, console,
    AbortController, setTimeout(fn, delay){timers.set(++id, {fn, delay});return id;}, clearTimeout(key){timers.delete(key);},
    fetch: async () => {calls++;if(fail)throw Error('offline');return {ok:true,json:async()=>({success:true})};},
    document:{querySelector:()=>({dataset:{dataManagementTab:'query'}})}};
  vm.createContext(context);vm.runInContext(source, context);
  const tick = async () => {const [key, task] = [...timers].find(([,t])=>t.delay!==10000);timers.delete(key);task.fn();for(let i=0;i<10;i++)await Promise.resolve();};
  context.window.recordManagerActivity('wichat');assert.equal(calls,0,'does not block opening');
  await tick();assert.equal(calls,1);assert.ok([...timers.values()].some(t=>t.delay===1000));
  fail=false;await tick();assert.equal(calls,2);assert.equal(timers.size,0);
  context.window.recordManagerActivity('wichat');context.managerCurrentUser={username:'bob'};await tick();assert.equal(calls,2,'never replay for another account');
  context.window.recordManagerActivity('wichat');fail=true;
  for(let i=0;i<4;i++)await tick();assert.equal(calls,6);assert.equal(timers.size,0,'bounded retries');
  fail=false;
  context.window.recordManagerActivityView('data-distribution');
  context.window.recordManagerActivityView('data-distribution');
  assert.equal(timers.size,1,'navigation and initialization coalesce');
  await tick();await tick();assert.equal(calls,7);
  context.fetch=async()=>{calls++;return {ok:false,status:401};};
  context.window.recordManagerActivity('wichat');await tick();
  assert.equal(timers.size,0,'authentication errors do not retry');
  console.log('activity reporting tests passed');
})();
