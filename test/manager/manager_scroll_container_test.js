const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/manager-core.js', 'utf8');
const sharedSource = fs.readFileSync('static/manager/manager-core-base.js', 'utf8');
const helper = sharedSource.match(/function prepareViewScroll\(\)\{[^\n]+\}/)?.[0];
assert.ok(helper, 'the shared view scroll wrapper should be present');
assert.doesNotMatch(source, /function prepareViewScroll\(/, 'view scroll wrapping should no longer live in the main controller');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
assert.ok(scripts.indexOf('manager-core-base.js') < scripts.indexOf('manager-core.js'), 'shared layout helpers load before the controller');

const title = {classList: {contains: value => value === 'view-title'}};
const content = {classList: {contains: () => false}};
const view = {
  children: [title, content],
  querySelector: selector => selector === ':scope > .view-scroll' ? view.scroll || null : null,
  appendChild: node => { view.scroll = node; },
};
const created = [];
const context = {
  document: {
    querySelectorAll: selector => {
      assert.equal(selector, '.view:not(.chat-view):not(.vector-view):not(.file-manager-view)');
      return [view];
    },
    createElement: tag => {
      assert.equal(tag, 'div');
      const scroll = {className: '', children: [], appendChild: child => scroll.children.push(child)};
      created.push(scroll);
      return scroll;
    },
  },
};

vm.runInNewContext(`${helper};prepareViewScroll();prepareViewScroll();`, context);
assert.equal(created.length, 1, 'repeated calls must not wrap a view twice');
assert.equal(created[0].className, 'view-scroll');
assert.deepEqual(created[0].children, [content], 'view title stays outside while content moves inside the scroller');
assert.equal(view.scroll, created[0]);
console.log('PASS Manager view scroll container preserves title and is idempotent');
