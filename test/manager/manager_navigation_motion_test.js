const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/navigation-controller.js', 'utf8').split('function managerViewFromUrl')[0];
let reduced = false, layout = 'sidebar', nextAnimation, indicator;
const makeButton = (top, active = false) => ({
  dataset: {}, style: {}, active, hidden: false,
  classList: {add() {}, remove() {}, toggle() {}},
  getBoundingClientRect() { return {left: 10, top, width: 180, height: this.hidden ? 0 : 40}; },
});
const buttons = [makeButton(20, true), makeButton(100), makeButton(180)];
buttons.forEach((button, i) => {
  button.dataset.view = String(i);
  button.classList.toggle = (name, state) => { if (name === 'active') button.active = state; };
});
let navTop = 0;
const nav = {scrollLeft: 0, scrollTop: 0, clientLeft: 0, clientTop: 0, clientHeight: 240,
  getBoundingClientRect: () => ({left: 0, top: navTop}),
  append: element => { indicator = element; },
};
const context = {
  document: {
    addEventListener() {},
    querySelector: selector => selector.includes('.active') ? buttons.find(button => button.active) : null,
    querySelectorAll: () => buttons,
    createElement: () => ({style: {}, setAttribute() {}, remove() { this.removed = true; },
      getBoundingClientRect: () => ({left: 10, top: 60, width: 180, height: 40}),
      animate(frames, options) {
        nextAnimation = {frames, options, cancel() { this.cancelled = true; }};
        return nextAnimation;
      },
    }),
  },
  $: id => id === 'shell' ? {dataset: {layout}} : nav,
  window: {matchMedia: () => ({matches: reduced})},
  getComputedStyle: () => ({background: '#abc', border: '1px solid transparent', borderRadius: '10px', boxShadow: 'none'}),
};
vm.createContext(context);
vm.runInContext(source, context);
const select = name => vm.runInContext(`selectManagerNavItem('${name}')`, context);
select('1');
assert.equal(buttons[1].active, true);
assert.equal(nextAnimation.options.duration, 500);
assert.ok(nextAnimation.frames[0].transform.includes('-80px'));
for (const frame of nextAnimation.frames) {
  assert.ok(Object.keys(frame).every(key => ['offset', 'easing', 'transform'].includes(key)));
}
assert.equal(nextAnimation.frames[1].transform, 'translate(0, 5px) scale(1, 1)', 'downward slide settles from below');
assert.equal(nextAnimation.frames.at(-1).transform, 'translate(0, 0) scale(1, 1)');
const first = nextAnimation, firstIndicator = indicator;
select('2');
assert.equal(first.cancelled, true);
assert.equal(firstIndicator.removed, true);
assert.ok(nextAnimation.frames[0].transform.includes('-120px'), 'rapid clicks continue from the rendered highlight');
nextAnimation.onfinish();
assert.equal(indicator.removed, true);
select('0');
assert.equal(nextAnimation.frames[1].transform, 'translate(0, -5px) scale(1, 1)', 'upward slide settles from above');
nextAnimation.onfinish();
reduced = true;
const last = nextAnimation;
select('2');
assert.equal(nextAnimation, last, 'reduced motion switches without animation');
reduced = false;
layout = 'topbar';
select('1');
assert.equal(nextAnimation, last, 'topbar keeps its dropdown behavior');
layout = 'sidebar';
buttons[1].hidden = true;
select('2');
assert.equal(nextAnimation, last, 'hidden previous selection does not fly in from the page origin');
buttons[1].hidden = false;
navTop = 17;
select('0');
assert.equal(nextAnimation.frames[1].transform, 'translate(0, -3px) scale(1, 1)', 'upward overshoot stays within the scrollport');
nextAnimation.onfinish();
nav.clientHeight = 205;
select('2');
assert.equal(nextAnimation.frames[1].transform, 'translate(0, 2px) scale(1, 1)', 'downward overshoot stays within the scrollport');
nextAnimation.onfinish();
console.log('PASS Manager sliding highlight, interruption, reduced motion, topbar, and hidden selection');

const navigationCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
assert.ok(/#shell \.nav button:hover\s*\{\s*transform: none;/.test(navigationCss),
  'hover must not create an identity transform and change navigation compositing');
