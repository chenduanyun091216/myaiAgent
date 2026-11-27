const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const start = source.indexOf('  function renderObjects()');
const end = source.indexOf('  function renderCacheTime(', start);
const makeNode = () => ({
  children: [],
  dataset: {},
  open: false,
  scrollTop: 0,
  className: '',
  textContent: '',
  append(...children) { this.children.push(...children); },
  replaceChildren() { this.children = []; this.scrollTop = 0; },
  querySelectorAll(selector) {
    return selector === '.dbw-object-group' ? this.children.filter(child => child.className === selector.slice(1)) : [];
  },
});
const nodes = new Map();
const node = selector => {
  if (!nodes.has(selector)) nodes.set(selector, makeNode());
  return nodes.get(selector);
};
const context = {
  state: {
    objects: {tables: [{name: 'orders'}], views: [{name: 'summary'}], routines: []},
    objectRenderCounts: {tables: 100, views: 100, routines: 100},
    objectFilterQuery: null,
  },
  $: node,
  document: {
    createElement: makeNode,
    createTextNode: text => ({text}),
  },
  createObjectButton(item, group) { return {item, group}; },
};
node('#dbwObjectFilter').value = '';
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

context.renderObjects();
const tree = node('#dbwObjectTree');
tree.children[0].open = false;
tree.children[1].open = true;
tree.scrollTop = 180;
context.renderObjects();

assert.equal(tree.children[0].open, false, 'rerender must preserve a collapsed object group');
assert.equal(tree.children[1].open, true, 'rerender must preserve an expanded object group');
assert.equal(tree.scrollTop, 180, 'rerender must preserve the object tree scroll position');
console.log('PASS object tree rerender preserves group state and scroll position');
