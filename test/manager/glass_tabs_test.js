const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/shared/glass-tabs.js', 'utf8');
const classes = () => new Set();
function button(key, left, active = false) {
  const names = classes();
  return {
    dataset: { glassTabKey: key },
    getAttribute: name => name === 'aria-controls' ? 'test-panel' : null,
    isConnected: true,
    classList: { add: name => names.add(name), remove: name => names.delete(name), contains: name => names.has(name) },
    matches: selector => selector.includes('aria-selected') && active,
    getBoundingClientRect: () => ({ left, top: 10, width: 100, height: 36 }),
  };
}

let buttons = [button('a', 0, true), button('b', 100)];
let update, latest, marker, reduced = false;
let panelAnimation;
const panel = {
  classList: { contains: () => false },
  getClientRects: () => [{}],
  animate(frames, options) {
    panelAnimation = { frames, options, cancel() { this.cancelled = true; } };
    return panelAnimation;
  },
};
const handlers = {};
const groupClasses = classes();
const group = {
  classList: { add: name => groupClasses.add(name) },
  matches: selector => selector.split(',').some(part => part.trim() === '.api-docs-tabs'),
  scrollLeft: 0, scrollTop: 0, clientLeft: 0, clientTop: 0,
  querySelectorAll: () => buttons,
  getBoundingClientRect: () => ({ left: 0, top: 0 }),
  addEventListener: (name, handler) => { handlers[name] = handler; },
  append: node => { node.isConnected = true; marker = node; },
};

vm.runInNewContext(source, {
  document: {
    body: {},
    getElementById: id => id === 'test-panel' ? panel : null,
    documentElement: { matches: () => false, querySelectorAll: () => [group] },
    createElement: () => ({
      style: {},
      setAttribute() {},
      remove() { this.isConnected = false; },
      getBoundingClientRect: () => ({ left: 47, top: 10, width: 120, height: 33 }),
      animate(frames, options) {
        latest = { frames, options, cancel() { this.cancelled = true; } };
        return latest;
      },
    }),
  },
  window: { matchMedia: () => ({ get matches() { return reduced; }, addEventListener() {} }) },
  Element: class { animate() {} },
  MutationObserver: class { constructor(handler) { update ??= handler; } observe() {} },
  ResizeObserver: class { observe() {} },
});

function rebuild(key) {
  handlers.click();
  buttons.forEach(tab => { tab.isConnected = false; });
  if (marker) marker.isConnected = false;
  buttons = [button('a', 0, key === 'a'), button('b', 100, key === 'b')];
  update();
}

assert.ok(groupClasses.has('manager-glass-tabs'), 'the document manual uses the shared glass tabs');
assert.ok(buttons[0].classList.contains('manager-glass-selected'));
rebuild('a');
assert.equal(latest, undefined, 'refreshing the same logical tab does not animate');
assert.equal(panelAnimation, undefined, 'initial selection and same-tab redraw do not fade content');
rebuild('b');
assert.equal(panelAnimation.options.duration, 750);
assert.equal(panelAnimation.currentTime, 0, 'the first keyframe applies as soon as the panel switches');
assert.deepEqual(Array.from(panelAnimation.frames, frame => frame.scale), [.995, 1]);
const firstPanelAnimation = panelAnimation;
assert.equal(latest.options.duration, 500);
assert.equal(latest.options.fill, 'forwards', 'the marker holds its final frame until the static selection takes over');
assert.match(latest.frames[0].transform, /translate\(-100px, 0px\)/);
assert.match(latest.frames[1].transform, /scale\(1\.23, 0\.84\)/);
assert.match(latest.frames[2].transform, /scale\(0\.91, 1\.07\)/);
assert.ok(buttons[1].classList.contains('manager-glass-selected'));
const forward = latest;
rebuild('a');
assert.equal(firstPanelAnimation.cancelled, true, 'rapid switching cancels the previous content fade');
assert.equal(forward.cancelled, true);
assert.match(latest.frames[0].transform, /translate\(57px, -1\.5px\) scale\(1\.2,/);
latest.onfinish();
assert.equal(marker.isConnected, false);
assert.equal(buttons[0].classList.contains('manager-glass-moving'), false);
reduced = true;
const previous = latest;
const previousPanelAnimation = panelAnimation;
rebuild('b');
assert.equal(latest, previous);
assert.notEqual(panelAnimation, previousPanelAnimation, 'panel transitions play with reduced motion enabled');
assert.ok(buttons[1].classList.contains('manager-glass-selected'));
console.log('PASS glass tab redraw, interruption, rebound, cleanup, and reduced motion');
