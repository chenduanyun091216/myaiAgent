const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/app-config/query-prompts.js', 'utf8');
const start = source.indexOf('const loadQueryPromptsLogSetting=');
const end = source.indexOf('loadQueryPromptsLogSetting();', start);
assert.ok(start >= 0 && end > start, 'the query prompt setting loader exists');

let requests = 0;
const context = {
  managerCurrentUser: {is_admin: false},
  managerCanAccessPermission: () => false,
  queryPromptsLogToggle: {checked: false, disabled: true},
  queryPromptsLogStatus: {textContent: ''},
  api: async () => {
    requests += 1;
    return {config: {query_retrieval_log_prompts: true}};
  },
};
vm.createContext(context);
vm.runInContext(`${source.slice(start, end)}\nglobalThis.testLoad=loadQueryPromptsLogSetting;`, context);

async function main() {
  await context.testLoad();
  assert.equal(requests, 0, 'a role without application-config permission does not preload the config');

  context.managerCanAccessPermission = () => true;
  await context.testLoad();
  assert.equal(requests, 1, 'the setting loads after application-config access is available');
  assert.equal(context.queryPromptsLogToggle.checked, true);
  assert.equal(context.queryPromptsLogToggle.disabled, false);
  await context.testLoad({});
  assert.equal(context.queryPromptsLogToggle.checked, false, 'missing legacy configuration defaults prompt logging to off');
  await context.testLoad({query_retrieval_log_prompts: false});
  assert.equal(context.queryPromptsLogToggle.checked, false, 'explicit false keeps prompt logging off');
  console.log('PASS application config permission is not probed during unauthorized startup');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
