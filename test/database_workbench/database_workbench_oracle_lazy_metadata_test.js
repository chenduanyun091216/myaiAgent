const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  async function loadOracleTableProperties(');
const end = source.indexOf('  function renderTableData(', start);
assert.notEqual(start, -1);
assert.notEqual(end, -1);

const object = {detail: {database: 'oracle', name: 'STAFF', object_type: 'TABLE', properties_loaded: false}};
const requests = [];
const renders = [];
const context = {
  state: {object},
  renderObjectMetadata: detail => renders.push({...detail}),
  postApi: async (url, payload) => {
    requests.push({url, payload});
    return {properties_loaded: true, indexes: [{name: 'PK_STAFF'}], constraints: [], foreign_keys: [], partitions: {items: []}};
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

(async () => {
  await context.loadOracleTableProperties();
  assert.equal(JSON.stringify(requests), JSON.stringify([{
    url: '/jxai/apijson/manager/r/14',
    payload: {database: 'oracle', name: 'STAFF'},
  }]));
  assert.equal(object.detail.properties_loaded, true);
  assert.equal(object.detail.indexes[0].name, 'PK_STAFF');
  assert.equal(renders.length, 2, 'loading and loaded states are both rendered');
  assert.match(source, /include_properties: refresh \|\| !\(state\.database === 'oracle'/);
  assert.match(source, /if \(refresh && state\.database === 'oracle' && detail\.object_type === 'TABLE'\)/);
  assert.match(source, /object_type: detail\.object_type, refresh: true/);
  assert.ok(
    source.indexOf("renderResult();\n        if (columns.length)") < source.indexOf("postApi('/jxai/apijson/manager/r/03'"),
    'SQL results render before the optional editability lookup starts',
  );
  console.log('Oracle lazy metadata tests passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
