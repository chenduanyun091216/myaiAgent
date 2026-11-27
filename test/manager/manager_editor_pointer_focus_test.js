const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/shared/manager-focus-modality.js', 'utf8');
const body = { dataset: {} };
const listeners = {};
const document = {
  body,
  addEventListener(type, listener, options) {
    listeners[type] = { listener, options };
  },
};

vm.runInNewContext(source, { document });
assert.equal(listeners.pointerdown.options, true, 'pointer modality is captured before focus');
listeners.pointerdown.listener();
assert.equal(body.dataset.managerFocusModality, 'pointer');
listeners.keydown.listener({ key: 'Enter' });
assert.equal(body.dataset.managerFocusModality, 'pointer', 'typing or activation does not restore the editor ring');
listeners.keydown.listener({ key: 'Tab' });
assert.equal(body.dataset.managerFocusModality, 'keyboard', 'Tab navigation restores keyboard focus rings');

const styles = fs.readFileSync('static/manager/shared/manager-focus.css', 'utf8');
assert.match(styles, /#view-data-distribution #commonToolsSql/);
assert.match(styles, /#view-database-workbench #dbwSql/);
assert.match(styles, /#view-common-tools textarea/);
assert.match(styles, /#data-sql2api-panel #s2a-sql/);
assert.match(styles, /:focus-visible[\s\S]*?outline: 1px solid/);

console.log('PASS editor pointer focus is quiet and keyboard focus remains visible');
