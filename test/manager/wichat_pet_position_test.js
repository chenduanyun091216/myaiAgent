const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
assert.match(source, /petLayoutObserver\.observe\(shell,\{attributes:true,attributeFilter:\['data-layout'\]\}\)/, 'launcher position updates immediately when navigation layout changes');
const start = source.indexOf('  let manualPetPosition=null;');
const end = source.indexOf('  function placeWindow()', start);
let edge = 270, docked = false;
const shell = {dataset: {layout: 'rail'}, offsetLeft: 0, offsetTop: 0, offsetParent: null};
const sidebar = {offsetLeft: 0, offsetTop: 0, offsetParent: shell,
  get offsetWidth() { return edge; },
  get offsetHeight() { return shell.dataset.layout === 'topbar' ? 60 : 900; },
  getBoundingClientRect() { throw new Error('entry transforms must not affect launcher positioning'); },
};
const pet = {offsetWidth: 40, offsetHeight: 40, style: {}, classList: {contains: () => docked}};
const context = { $: () => pet, innerWidth: 1440, innerHeight: 900,
  document: {querySelector: selector => selector === '#shell' ? shell : sidebar} };
vm.createContext(context);
const code = source.slice(start, end);
vm.runInContext(code + '\nplacePet();', context);
assert.deepEqual(pet.style, {left: '250px', top: '414px'});
edge = 72; vm.runInContext('placePet()', context);
assert.equal(pet.style.left, '52px');
shell.dataset.layout = 'topbar'; vm.runInContext('placePet()', context);
assert.deepEqual(pet.style, {left: '700px', top: '40px'});
shell.dataset.layout = 'rail';
vm.runInContext('manualPetPosition={x:400,y:300};placePet()', context);
edge = 270; vm.runInContext('placePet()', context);
assert.deepEqual(pet.style, {left: '400px', top: '300px'});
docked = true; edge = 72; vm.runInContext('placePet()', context);
assert.equal(pet.style.left, '400px');
docked = false; vm.runInContext(code + '\nplacePet();', vm.createContext({...context}));
assert.equal(pet.style.left, '52px');
const css=fs.readFileSync('static/manager/wichat/wichat.css','utf8');
assert.match(css,/\.wichat-pet\{[^}]*overflow:visible/,'the popover launcher does not clip its unread bubble');
assert.match(css,/#wichat-unread\{[^}]*border-radius:99px[^}]*background:#dc2626/,'the unread bubble stays a red pill');
console.log('PASS pet raised default position, sidebar follow, manual override, docking, page reset and unread bubble visibility');
