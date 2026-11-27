const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  async function formatViewDdl(');
const end = source.indexOf('  function showObject(', start);
const requests = [];
const context = {
  state: {database: 'mysql'},
  postApi: async (path, payload) => {
    requests.push({path, payload});
    return {sql: 'SELECT\n  `id`\nFROM `items`'};
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

(async () => {
  const raw = 'CREATE ALGORITHM=UNDEFINED DEFINER=`root`@`localhost` SQL SECURITY DEFINER VIEW `v` AS select `id` from `items`';
  const formatted = await context.formatViewDdl(raw);
  assert.equal(formatted, 'CREATE ALGORITHM=UNDEFINED DEFINER=`root`@`localhost` SQL SECURITY DEFINER VIEW `v` AS SELECT\n  `id`\nFROM `items`');
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, '/jxai/apijson/manager/common-tools/database/format');
  assert.equal(requests[0].payload.sql, 'select `id` from `items`');

  const nonSelect = 'CREATE VIEW `v` AS VALUES ROW(1)';
  assert.equal(await context.formatViewDdl(nonSelect), nonSelect, 'unsupported view bodies remain unchanged');
  context.postApi = async () => { throw new Error('formatter unavailable'); };
  assert.equal(await context.formatViewDdl(raw), raw, 'formatting failures retain the database DDL');
  console.log('PASS view DDL formatting preserves the original CREATE VIEW header and safely falls back');
})().catch(error => { console.error(error); process.exitCode = 1; });
