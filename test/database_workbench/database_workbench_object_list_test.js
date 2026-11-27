const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  function renderObjects()');
const end = source.indexOf('  function renderCacheTime(', start);
const makeNode = () => ({
  children: [],
  dataset: {},
  listeners: {},
  open: false,
  scrollTop: 0,
  className: '',
  textContent: '',
  append(...children) { this.children.push(...children); },
  replaceChildren() { this.children = []; },
  querySelectorAll(selector) {
    return selector === '.dbw-object-group' ? this.children.filter(child => child.className === selector.slice(1)) : [];
  },
  addEventListener(name, callback) { this.listeners[name] = callback; },
});
const nodes = new Map();
const node = selector => {
  if (!nodes.has(selector)) nodes.set(selector, makeNode());
  return nodes.get(selector);
};
const created = [];
const context = {
  state: {
    objects: {
      tables: Array.from({length: 105}, (_, index) => ({name: `table_${index}`, type: 'TABLE'})),
      views: [], routines: [],
    },
    objectRenderCounts: {tables: 100, views: 100, routines: 100},
    objectFilterQuery: null,
  },
  $: node,
  document: {
    createElement: makeNode,
    createTextNode: text => ({text}),
  },
  createObjectButton(item, group) { created.push(item.name); return {item, group}; },
};
node('#dbwObjectFilter').value = '';
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

context.renderObjects();
assert.equal(created.length, 100, 'initial render must create only the first batch');
const tableGroup = node('#dbwObjectTree').children[0];
const tableList = tableGroup.children[1];
assert.equal(tableList.children.length, 101, 'first batch includes one show-more control');
const showMore = tableList.children.at(-1);
assert.match(showMore.textContent, /剩余\s*5/);
showMore.listeners.click();
assert.equal(created.length, 205, 'show more appends only the remaining matching objects');

node('#dbwObjectFilter').value = 'table_104';
context.renderObjects();
assert.equal(created.length, 206, 'filter searches all loaded names while rendering only matches');
assert.equal(node('#dbwObjectCount').textContent, '1/105');
console.log('PASS object list renders in bounded batches and filters the full list');
