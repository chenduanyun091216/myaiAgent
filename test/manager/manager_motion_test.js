const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/shared/manager-motion.js', 'utf8');
function setup(segment = false, listId = '') {
  let observer, resize, reduced = false, marker, animation, capture;
  const motionPreferenceListeners = [];
  let timerId = 0;
  const timers = new Map();
  const classes = () => { const set = new Set(); return {add: name => set.add(name), remove: name => set.delete(name), contains: name => set.has(name)}; };
  const vertical = listId === 'wichat-list' || listId === 'managerChatSessions';
  const buttons = [20, 160, 300].map((left, index) => ({classList: classes(), dataset: {session: String(index), conversation: String(index), workConversation: String(index)}, isConnected: true,
    getBoundingClientRect() {return {left: vertical ? 20 : left, top: vertical ? left + 20 : 40, width: this.isConnected ? 100 : 0, height: this.isConnected ? 38 : 0};}}));
  const sidebarActions = ['settingsBtn', 'logoutBtn'].map(id => ({
    id,
    addEventListener(type, callback) { if (type === 'click') this.click = callback; },
    animate(frames, options) {
      return this.animation = {frames, options, cancel() { this.cancelled = true; }};
    },
  }));
  let current = buttons[0];
  const group = {id: listId || (segment ? 'managerChatMode' : ''), classList: classes(), scrollLeft: 0, scrollTop: 0, clientLeft: 0, clientTop: 0,
    addEventListener: (_, cb) => {capture = cb;},
    querySelector: () => current, getBoundingClientRect: () => ({left: 10, top: 30}), append: element => {marker = element; element.isConnected = true;}};
  const context = {
    document: {addEventListener() {}, querySelectorAll: selector => selector === '#settingsBtn, #logoutBtn' ? sidebarActions : [group], createElement: () => ({style: {}, setAttribute() {}, remove() {this.removed = true;},
      isConnected: true, getBoundingClientRect() {return {left: vertical ? 20 : 90, top: vertical ? 110 : 40, width: this.isConnected ? 100 : 0, height: this.isConnected ? 38 : 0};},
      animate(frames, options) {animation = {frames, options, cancel() {this.cancelled = true;}}; return animation;}})},
    window: {matchMedia: () => ({get matches() {return reduced;}, addEventListener: (_, cb) => {motionPreferenceListeners.push(cb);}}), addEventListener: (_, cb) => {resize = cb;},
      setTimeout(callback) {const id = ++timerId; timers.set(id, callback); return id;}, clearTimeout(id) {timers.delete(id);}},
    MutationObserver: class {constructor(cb) {observer = cb;} observe() {}},
    getComputedStyle: () => ({color: 'red', background: 'green', border: '0px none', borderRadius: '10px', boxShadow: 'none'}),
  };
  vm.runInNewContext(source, context);
  return {buttons, sidebarActions, closeOverlay: context.window.closeManagerOverlay, select(index) {current = buttons[index]; observer();}, notify() {observer();},
    rebuild(index) {capture?.(); current.isConnected = false; if(marker)marker.isConnected = false; current = {...buttons[index], classList: classes(), isConnected: true}; observer();},
    closeDropdown: context.window.closeManagerDropdown, cancelDropdown: context.window.cancelManagerDropdownClose,
    dropdown() {const attributes = new Map(); return {classList: classes(), isConnected: true, inert: false,
      setAttribute(name, value) {attributes.set(name, value);}, removeAttribute(name) {attributes.delete(name);}, getAttribute(name) {return attributes.get(name);}};},
    runTimers() {for (const [id, callback] of timers) {timers.delete(id); callback();}},
    reduce() {reduced = true; motionPreferenceListeners.forEach(listener => listener());}, resize() {resize();}, get marker() {return marker;}, get animation() {return animation;}};
}
const pressFeedback = setup();
for (const button of pressFeedback.sidebarActions) {
  button.click();
  const firstPress = button.animation;
  const scales = Array.from(firstPress.frames, frame => Number(frame.scale));
  assert.deepEqual(scales, [1, .96, 1.02, 1], 'button shrinks, rebounds and returns to its original size');
  button.click();
  assert.equal(firstPress.cancelled, true, 'repeated clicks restart the feedback');
  assert.notEqual(button.animation, firstPress);
}
pressFeedback.reduce();
for (const button of pressFeedback.sidebarActions) {
  const previousPress = button.animation;
  assert.equal(previousPress.cancelled, true, 'reducing motion stops an in-flight rebound');
  button.click();
  assert.equal(button.animation, previousPress, 'reduced motion skips the rebound');
}
const segment = setup(true);
segment.select(1);
assert.equal(segment.marker.style.background, 'green', 'segmented controls slide the existing active background');
assert.match(segment.animation.frames[1].transform, /scale\(1\.32, 0\.78\)/, 'chat mode stretches during travel');
assert.match(segment.animation.frames[2].transform, /scale\(0\.88, 1\.1\)/, 'chat mode compresses on arrival');
assert.equal(segment.animation.frames.at(-1).transform, 'translate(0px, 0px) scale(1, 1)');
const dropMove = segment.animation;
segment.select(0);
assert.equal(dropMove.cancelled, true);
assert.match(segment.animation.frames[0].transform, /translate\(70px, 0px\)/, 'reversal starts from the visible drop');
segment.resize();
assert.equal(segment.animation.cancelled, true);
assert.equal(segment.buttons[0].classList.contains('manager-selection-in-motion'), false);
segment.select(2);
segment.reduce();
assert.equal(segment.animation.cancelled, true);
const last = segment.animation;
segment.select(0);
assert.equal(segment.animation, last, 'reduced motion creates no animation');
for (const id of ['managerChatSessions', 'agentStudioConversationList', 'wichat-list']) {
  const list = setup(false, id);
  list.rebuild(1);
  assert.equal(list.marker?.style.background, 'green', `${id} slides after replacing its DOM`);
  const vertical = id === 'wichat-list' || id === 'managerChatSessions';
  assert.equal(list.animation.options.duration, 450);
  if (vertical) {
    const [start, stretch, recoil, end] = list.animation.frames;
    assert.equal(start.transform, 'translate(0px, -140px) scale(1, 1)');
    assert.match(stretch.transform, /translate\(0px, -74\.[\d]+px\) scale\(1, 1\.08\)/);
    const centerOffset = frame => {
      const [, top, scale] = frame.transform.match(/translate\(0px, ([-\d.]+)px\) scale\(1, ([\d.]+)\)/);
      return Number(top) + (Number(scale) - 1) * 19;
    };
    assert.ok(centerOffset(recoil) > 0 && centerOffset(recoil) <= 5, `${id} slides just past the lower target before settling`);
    const upward = setup(false, id);
    upward.select(1);
    upward.animation.onfinish();
    upward.select(0);
    const rebound = centerOffset(upward.animation.frames.at(-2));
    assert.ok(rebound < 0 && rebound >= -5, `${id} rebounds in the direction of upward travel too`);
    assert.equal(end.transform, 'translate(0px, 0px) scale(1, 1)');
  }
  const moving = list.animation;
  list.rebuild(1);
  assert.equal(list.animation, moving, 'same conversation refresh must not restart animation');
  assert.ok(!moving.cancelled);
  assert.equal(list.marker.isConnected, true, 'refresh reattaches the running highlight');
  list.rebuild(2);
  assert.equal(moving.cancelled, true);
  assert.match(list.animation.frames[0].transform, vertical ? /translate\(0px, -210px\)/ : /translate\(-210px, 0px\)/, 'rapid rebuild continues from the rendered highlight');
  list.animation.onfinish();
  assert.equal(list.marker.removed, true);
  list.reduce();
  const finished = list.animation;
  list.rebuild(0);
  assert.equal(list.animation, finished, 'reduced motion switches selection directly');
}
assert.match(source, /window\.fadeManagerView=function/, 'page switches expose the requested opacity fade');
const motionCss = fs.readFileSync('static/manager/shared/manager-motion.css', 'utf8');
const dropdownClients = [
  fs.readFileSync('static/manager/shared/themed-select.js', 'utf8'),
  fs.readFileSync('static/manager/workflow/workflow.js', 'utf8'),
  fs.readFileSync('static/manager/app-config.js', 'utf8'),
  fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8'),
];
assert.match(motionCss, /manager-select-popover:not\(\[hidden\]\)/, 'custom select menus use dropdown motion');
assert.match(motionCss, /workflow-multi-panel:not\(\.hidden\)/, 'workflow multi-select menus use dropdown motion');
assert.match(motionCss, /rag-collection-menu:not\(\[hidden\]\)/, 'collection menus use dropdown motion');
assert.match(motionCss, /agent-studio-agent-menu\[open\] \.agent-studio-agent-menu-items/, 'agent action menus use dropdown motion');
assert.match(motionCss, /manager-dropdown-closing[\s\S]*manager-dropdown-close/, 'dropdown surfaces keep rendering long enough to animate closed');
assert.match(source, /window\.closeManagerDropdown=function/, 'dropdown close motion has a shared lifecycle helper');
assert.match(source, /window\.cancelManagerDropdownClose=function/, 'reopening a dropdown cancels its pending close');
for (const client of dropdownClients) {
  assert.match(client, /closeManagerDropdown/, 'custom dropdowns finish closing after their exit motion');
  assert.match(client, /cancelManagerDropdownClose/, 'custom dropdowns cancel closing when reopened');
}
assert.match(motionCss, /prefers-reduced-motion: reduce\)[\s\S]*manager-dropdown-open[\s\S]*none !important/, 'dropdown motion respects reduced-motion preference');
const motionVersion=fs.readFileSync('templates/manager/index.html', 'utf8').match(/manager-motion\.css\?v=(\d{8})-(\d+)/);
assert.ok(motionVersion&&(motionVersion[1]>'20261017'||motionVersion[1]==='20261017'&&Number(motionVersion[2])>=8), 'shared motion stylesheet cache version includes the overlay feedback fix');
assert.match(fs.readFileSync('templates/manager/index.html', 'utf8'), /manager-motion\.css\?v=[^"\s]*20261105-dropdown-close-01/, 'dropdown motion changes use a fresh stylesheet cache key');
const overlays=setup();let exitAnimation,closed=0;
const backdrop={animate(frames,options){assert.equal(frames[0].opacity,1);assert.equal(frames[1].opacity,0);assert.equal(options.duration,300);return {};},classList:{closing:false,contains(){return this.closing;},add(){this.closing=true;}},querySelector:()=>({animate(_,options){assert.equal(options.duration,300);exitAnimation={};return exitAnimation;}})};
overlays.closeOverlay(backdrop,()=>closed++);
assert.equal(closed,0,'removed editors remain attached until their exit finishes');
overlays.closeOverlay(backdrop,()=>closed++);
exitAnimation.onfinish();assert.equal(closed,1,'repeated close clicks cannot run cleanup twice');
overlays.reduce();backdrop.classList.closing=false;
overlays.closeOverlay(backdrop,()=>closed++);assert.equal(closed,2,'reduced motion closes editors immediately');
const dropdowns=setup(),dropdown=dropdowns.dropdown();let dropdownClosed=0;
dropdowns.closeDropdown(dropdown,()=>dropdownClosed++);
assert.equal(dropdown.classList.contains('manager-dropdown-closing'),true,'dropdown is marked during its exit');
assert.equal(dropdown.inert,true,'dropdown cannot be used while it exits');
assert.equal(dropdown.getAttribute('aria-hidden'),'true','dropdown leaves the accessibility tree while closing');
dropdowns.cancelDropdown(dropdown);dropdowns.runTimers();
assert.equal(dropdownClosed,0,'reopening cancels the pending close callback');
assert.equal(dropdown.inert,false,'reopening restores dropdown interaction');
dropdowns.closeDropdown(dropdown,()=>dropdownClosed++);dropdowns.runTimers();
assert.equal(dropdownClosed,1,'dropdown cleanup runs after the exit duration');
dropdowns.reduce();dropdowns.closeDropdown(dropdown,()=>dropdownClosed++);
assert.equal(dropdownClosed,2,'reduced motion closes dropdowns immediately');
console.log('PASS shared tab and segment motion, interruption, cleanup, resize, and reduced motion');

assert.match(motionCss, /transition: grid-template-columns \.46s cubic-bezier\(\.4, 0, \.2, 1\)/, 'sidebar width changes smoothly in both directions');
assert.match(motionCss, /prefers-reduced-motion: reduce\)[\s\S]*#shell:not\(\[data-layout="topbar"\]\)[\s\S]*transition: none !important/, 'sidebar motion respects reduced motion');

const hoverHandlers = {};
const hoverVariables = new Map();
const hoverClasses = () => {
  const names = new Set();
  return {add: name => names.add(name), remove: name => names.delete(name), contains: name => names.has(name)};
};
const listbox = {
  classList: hoverClasses(), scrollLeft: 0, scrollTop: 60, clientLeft: 0, clientTop: 0,
  offsetWidth: 180, offsetHeight: 160, getBoundingClientRect: () => ({left: 20, top: 100, width: 180, height: 160}),
  style: {setProperty: (name, value) => hoverVariables.set(name, value)},
  contains: target => Boolean(target?.getBoundingClientRect),
};
const option = (top, disabled = false) => ({
  classList: hoverClasses(), offsetWidth: 180, offsetHeight: 30,
  getBoundingClientRect: () => ({left: 20, top}),
  matches: selector => disabled && selector.includes('aria-disabled'),
  contains: () => false,
  querySelector: () => null,
});
const first = option(110), second = option(145), disabled = option(175, true);
for (const row of [first, second, disabled]) {
  row.closest = selector => selector.includes('.manager-select-options') ? listbox :
    selector.includes('.manager-select-option') ? row : null;
}
vm.runInNewContext(source.slice(source.indexOf('// Action menus and dropdown options')), {
  document: {addEventListener: (event, fn) => { hoverHandlers[event] = fn; }},
  window: {matchMedia: () => ({matches: true})},
  getComputedStyle: () => ({getPropertyValue: () => '', borderRadius: '8px'}),
});
hoverHandlers.pointerover({pointerType: 'touch', target: first});
assert.equal(hoverVariables.size, 0, 'touch does not start a hover');
hoverHandlers.pointerover({pointerType: 'mouse', target: first});
assert.equal(hoverVariables.get('--action-hover-y'), '70px', 'grouped options use scroll content coordinates');
hoverHandlers.pointerout({target: first, relatedTarget: second});
hoverHandlers.pointerover({pointerType: 'mouse', target: second, relatedTarget: first});
assert.equal(hoverVariables.get('--action-hover-y'), '105px', 'the same highlight moves to the next option');
assert.equal(first.classList.contains('manager-action-menu-hover-row'), false);
assert.equal(second.classList.contains('manager-action-menu-hover-row'), true);
hoverHandlers.pointerover({pointerType: 'mouse', target: disabled, relatedTarget: second});
assert.equal(listbox.classList.contains('manager-action-menu-tracking'), false, 'disabled options clear hover tracking');
hoverHandlers.pointerover({pointerType: 'mouse', target: first});
hoverHandlers.keydown();
assert.equal(listbox.classList.contains('manager-action-menu-tracking'), false, 'keyboard navigation restores static focus feedback');
