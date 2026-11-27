const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  async function loadTableDdl(');
const end = source.indexOf('  function showObject(', start);
assert.notEqual(start, -1, 'table DDL must have a lazy loader');
assert.notEqual(end, -1, 'table DDL loader must be scoped before object rendering');

const object = {detail: {name: 'STAFF', object_type: 'TABLE', ddl: '', ddl_loaded: false}};
const ddlCode = {textContent: ''};
const requests = [];
const context = {
  state: {database: 'oracle', object},
  $: selector => selector === '#dbwDdlCode' ? ddlCode : null,
  postApi: async (url, payload) => {
    requests.push({url, payload});
    return {ddl: 'CREATE TABLE STAFF (ID NUMBER)'};
  },
  renderObjectDdl: detail => { ddlCode.textContent = detail.ddl; },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

context.loadTableDdl().then(() => {
  assert.equal(JSON.stringify(requests), JSON.stringify([{
    url: '/jxai/apijson/manager/r/13',
    payload: {database: 'oracle', name: 'STAFF', object_type: 'TABLE'},
  }]));
  assert.equal(object.detail.ddl, 'CREATE TABLE STAFF (ID NUMBER)');
  assert.equal(object.detail.ddl_loaded, true);
  assert.equal(ddlCode.textContent, 'CREATE TABLE STAFF (ID NUMBER)');
  console.log('PASS Oracle table DDL loads on demand');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
