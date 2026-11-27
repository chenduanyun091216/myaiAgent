const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync(path.resolve(__dirname, '../../static/manager/agent-studio/agent-studio.js'), 'utf8');
const handler = source.slice(
  source.indexOf("  el('agentStudioRun').addEventListener('click',async()=>{"),
  source.indexOf("  el('agentStudioAnswer').addEventListener('click'"),
);

(async () => {
  let click;
  let opened = 0;
  const agent = {id: 7, agent_type: 'work'};
  const button = {disabled: false, addEventListener: (event, callback) => { click = callback; }};
  vm.runInNewContext(handler, {
    activeAgentId: '7',
    activeAgentDirty: true,
    getStudioAgent: () => agent,
    el: id => {
      assert.equal(id, 'agentStudioRun', 'work entry must not read a question or submit a message');
      return button;
    },
    setText: () => {},
    openWorkAgent: async selected => { assert.equal(selected, agent); opened++; },
    api: () => { throw new Error('work entry must not call the dialogue API'); },
  });
  await click();
  assert.equal(opened, 1);
  assert.equal(button.disabled, false);
  console.log('PASS agent_studio_work_entry_test');
})().catch(error => { console.error(error); process.exitCode = 1; });
