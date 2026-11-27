const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let now = 0, nextTimer = 1;
const timers = new Map();
const context = {window: {}, TextEncoder,
  setTimeout(callback, delay) { const id = nextTimer++; timers.set(id, {callback, due: now + delay}); return id; },
  clearTimeout(id) { timers.delete(id); },
};
async function advance(ms) {
  const end = now + ms;
  while (true) {
    const next = [...timers.entries()].filter(([, timer]) => timer.due <= end).sort((a, b) => a[1].due - b[1].due)[0];
    if (!next) break;
    const [id, timer] = next;
    timers.delete(id); now = timer.due;
    await timer.callback();
  }
  now = end;
}
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/manager/database-workbench/workspace.js', 'utf8'), context);
(async () => {
  let value, locked, message, fail = false, release;
  const savedByDatabase = {};
  let currentOwner = 'alice';
  const calls = [];
  const workspace = context.window.DatabaseWorkbenchWorkspace.create({
    snapshot: () => value,
    restore: saved => { value = saved || {queries: [{id: 1, name: '查询 1', sql: ''}], activeId: 1, database: 'mysql'}; },
    lock: flag => { locked = flag; },
    status: text => { message = text; },
    post: async (path, body) => {
      const key = `${currentOwner}:${body.database || 'mysql'}`;
      if (path.endsWith('/11')) return {database: body.database || 'mysql', workspace: savedByDatabase[key] || null};
      calls.push(JSON.parse(JSON.stringify(body)));
      if (release) { const callback = release; release = null; await callback(); }
      if (fail) throw Error('offline');
      savedByDatabase[key] = JSON.parse(JSON.stringify(body));
      return {success: true};
    },
  });
  await workspace.init('alice');
  assert.equal(locked, false);
  value.queries[0].sql = 'SELECT 2;';
  workspace.changed();
  await advance(4999);
  assert.equal(calls.length, 0, 'idle debounce must wait five seconds');
  await advance(1);
  assert.equal(calls.at(-1).queries[0].sql, 'SELECT 2;');
  const revertedCount = calls.length;
  value.queries[0].sql = 'SELECT temporary;'; workspace.changed();
  value.queries[0].sql = 'SELECT 2;'; workspace.changed();
  await workspace.flush();
  assert.equal(message, '已保存到账号', 'reverting to the saved draft must clear the unsaved status');
  await advance(5000);
  assert.equal(calls.length, revertedCount, 'reverted draft must not trigger an unnecessary save');
  value.queries[0].sql = 'SELECT 3;'; workspace.changed();
  for (let i = 1; i <= 14; i++) {
    await advance(4000);
    value.queries[0].sql = `SELECT ${i + 3};`; workspace.changed();
  }
  await advance(3999);
  assert.equal(calls.at(-1).queries[0].sql, 'SELECT 2;', 'continuous edit must remain debounced before 60 seconds');
  await advance(1);
  assert.equal(calls.at(-1).queries[0].sql, 'SELECT 17;', 'continuous edit must save within 60 seconds');
  const count = calls.length;
  await workspace.flush();
  assert.equal(calls.length, count, 'unchanged state must not write');
  value.queries.push({id: 2, name: '查询 2', sql: ''}); value.activeId = 2;
  let resolve;
  release = () => new Promise(done => { resolve = done; });
  const first = workspace.flush();
  await new Promise(done => setImmediate(done));
  value.queries[1].sql = 'SELECT 3;';
  const second = workspace.flush();
  resolve();
  await Promise.all([first, second]);
  assert.equal(calls.at(-1).queries[1].sql, 'SELECT 3;', 'queued autosave must use latest content');
  fail = true;
  value.queries[1].sql = '';
  assert.equal(await workspace.flush(), false);
  assert.match(message, /保存失败/);
  fail = false;
  assert.equal([...timers.values()].some(timer => timer.due === now + 3000), true, 'failed save schedules an automatic retry');
  await advance(3000);
  assert.equal(calls.at(-1).queries[1].sql, '', 'empty SQL must save');
  assert.equal(await workspace.switchDatabase('oracle'), true);
  assert.equal(value.database, 'oracle');
  assert.equal(value.queries[0].sql, '', 'a database without a draft starts separately');
  value.queries[0].sql = 'SELECT 1 FROM dual';
  await workspace.flush();
  assert.equal(await workspace.switchDatabase('mysql'), true);
  assert.equal(value.database, 'mysql');
  assert.equal(value.queries[1].sql, '', 'switching back restores that database draft');
  assert.equal(await workspace.switchDatabase('oracle'), true);
  assert.equal(value.queries[0].sql, 'SELECT 1 FROM dual', 'each database retains its own SQL');
  currentOwner = 'bob';
  await workspace.init('bob');
  assert.equal(value.queries.length, 1, 'account change must discard previous account state');
  workspace.reset();
  assert.equal(locked, true);
  await workspace.init('bob');
  assert.equal(locked, false, 'same-account login after logout must restore again');
  console.log('workspace autosave tests passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
