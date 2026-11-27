const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.listeners = {};
    this.classes = new Set();
    this.classList = {
      add: name => this.classes.add(name),
      remove: (...names) => names.forEach(name => this.classes.delete(name)),
      contains: name => this.classes.has(name),
    };
    this.style = {setProperty() {}, getPropertyValue() { return ''; }};
  }
  set id(value) { this._id = value; elements.set(value, this); }
  get id() { return this._id; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute() {}
  addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); }
  dispatch(name, event = {}) { for (const callback of this.listeners[name] || []) callback(event); }
  showModal() { this.open = true; }
  close() { this.open = false; this.dispatch('close'); }
}

const elements = new Map();
const animationFrames = [];
let closeDelay = 0;
const document = {
  body: new Element('body'),
  createElement: tagName => new Element(tagName),
  getElementById: id => elements.get(id),
  addEventListener() {},
};
const window = {getComputedStyle: () => ({getPropertyValue: () => ''})};
vm.runInNewContext(fs.readFileSync('static/manager/shared/file-preview.js', 'utf8'), {
  document, window, location: {href: 'http://localhost/'}, URL,
  requestAnimationFrame: callback => animationFrames.push(callback),
  setTimeout: (callback, delay) => { closeDelay = delay; return setTimeout(callback, delay); }, clearTimeout,
});

let closeCalls = 0;
window.ManagerFilePreview.open({
  filename: 'clip.mp4',
  previewUrl: '/preview',
  mediaUrl: '/clip.mp4',
  downloadUrl: '/download',
  onClose: () => { closeCalls++; },
});

const dialog = elements.get('managerFilePreview');
const closeButton = dialog.children[0].children[1];
const body = elements.get('managerFilePreview').children[2];
assert.equal(dialog.open, true, 'preview opens');
assert.equal(dialog.classList.contains('is-opening'), true, 'open starts the entrance animation');
animationFrames.shift()();
assert.equal(dialog.classList.contains('is-opening'), false, 'entrance animation transitions to its settled state');
closeButton.onclick();
assert.equal(dialog.open, true, 'dialog remains mounted while the exit animation runs');
assert.equal(dialog.classList.contains('is-closing'), true, 'close starts the exit animation');
assert.equal(closeDelay, 360, 'exit animation lasts 360ms');
assert.equal(body.children.length, 1, 'preview content stays in place during the animation');
let cancelPrevented = false;
dialog.dispatch('cancel', {preventDefault: () => { cancelPrevented = true; }});
assert.equal(cancelPrevented, true, 'Escape is intercepted so the dialog does not skip its exit animation');

setTimeout(() => {
  assert.equal(dialog.open, false, 'dialog closes after the exit animation');
  assert.equal(body.children.length, 0, 'preview content is cleaned up after closing');
  assert.equal(closeCalls, 1, 'close callback runs once');
  console.log('PASS file preview closes without collapsing its content during the exit animation');
}, 420);
