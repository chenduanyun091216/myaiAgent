'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '../..');
const source = fs.readFileSync(path.join(root, 'static/manager/shared/g2-cards.js'), 'utf8');

function element(className, radii, width = 160, height = 100) {
    const [borderTopLeftRadius, borderTopRightRadius, borderBottomRightRadius, borderBottomLeftRadius] = radii;
    return {
        className, nodeType: 1, isConnected: true, offsetWidth: width, offsetHeight: height,
        computed: {
            boxSizing: 'border-box', width: width + 'px', height: height + 'px',
            borderTopLeftRadius, borderTopRightRadius, borderBottomRightRadius, borderBottomLeftRadius
        },
        shape: '', hasG2: false,
        matches(selector) { return selector.split(',').includes('.' + this.className); },
        querySelectorAll() { return []; },
        style: {
            getPropertyValue() { return this.owner.shape; },
            setProperty(name, value) { assert.equal(name, 'border-shape'); this.owner.shape = value; }
        },
        toggleAttribute(name, present) { assert.equal(name, 'data-g2-card'); this.hasG2 = present; }
    };
}

function run(page, elements, supported = true, useIntersection = false) {
    elements.forEach(el => { el.style.owner = el; });
    let resize;
    let mutations;
    let intersects;
    const frames = [];
    const watched = new Set();
    class ResizeObserver {
        constructor(handler) { resize = handler; }
        observe(target) { watched.add(target); }
        unobserve(target) { watched.delete(target); }
    }
    class IntersectionObserver {
        constructor(handler) { intersects = handler; }
        observe() {}
        unobserve() {}
    }
    vm.runInNewContext(source, {
        document: {
            currentScript: { dataset: { g2Page: page } },
            documentElement: {},
            querySelectorAll: selector => elements.filter(el => el.matches(selector)),
            createTreeWalker: () => ({nextNode: () => null})
        },
        window: { CSS: { supports: () => supported }, ResizeObserver, IntersectionObserver: useIntersection && IntersectionObserver, addEventListener() {} },
        ResizeObserver,
        IntersectionObserver,
        MutationObserver: class {
            constructor(handler) { mutations = handler; }
            observe() {}
        },
        Node: { ELEMENT_NODE: 1 },
        NodeFilter: { SHOW_ELEMENT: 1 },
        performance: { now: () => 0 },
        requestAnimationFrame: callback => frames.push(callback),
        getComputedStyle: el => el.computed
    });
    return { frames, watched, resize, mutations, intersects };
}

const login = element('auth-card', Array(4).fill('22px'));
const info = element('knowledge-search-card', ['16px', '16px', '0px', '0px']);
const avatar = element('avatar', Array(4).fill('50%'));
const controller = run('manager', [login, info, avatar]);
controller.frames.shift()();
assert.equal(login.hasG2, true);
assert.match(login.shape, /^path\("M22\.0000 0\.0000L138\.0000 0\.0000C/);
assert.match(login.shape, /L138\.0000 0\.0000C143\.2800 0\.0000 150\.7600 0\.0000 155\.3800 4\.6200S160\.0000 16\.7200 160\.0000 22\.0000/);
assert.match(info.shape, /L160\.0000 100\.0000L0\.0000 100\.0000/);
assert.equal(avatar.shape, '');
assert.equal(controller.watched.has(avatar), false);

info.computed.borderBottomRightRadius = '16px';
controller.mutations([{type:'attributes', target:info}]);
controller.frames.shift()();
assert.match(info.shape, /L160\.0000 84\.0000C/);

const added = element('dashboard-v2-kpi', Array(4).fill('12px'));
added.style.owner = added;
controller.mutations([{type:'childList', addedNodes:[added], removedNodes:[]}]);
controller.frames.shift()();
assert.match(added.shape, /^path\("M12\.0000/);
added.isConnected = false;
controller.mutations([{type:'childList', addedNodes:[], removedNodes:[added]}]);
controller.frames.shift()();
assert.equal(added.shape, '');
assert.equal(controller.watched.has(added), false);

const clippedPanel = element('panel', Array(4).fill('16px'));
clippedPanel.computed.borderTopWidth = '1px';
const clipped = run('manager', [clippedPanel]);
clipped.frames.shift()();
assert.match(clippedPanel.shape, /^path\("M16\.0000 0\.5000/);
assert.match(clippedPanel.shape, /L16\.0000 99\.5000/);

const shell = element('shell', Array(4).fill('22px'));
const chat = run('chat', [shell]);
chat.frames.shift()();
assert.equal(shell.hasG2, true);
shell.computed.width = '40px';
chat.resize([{target:shell}]);
chat.frames.shift()();
assert.match(shell.shape, /^path\("M20\.0000/);

const search = element('search-card', Array(4).fill('12px'));
assert.equal(run('sql', [search], false).frames.length, 0);
assert.equal(search.shape, '');

const many = Array.from({length: 500}, () => element('panel', Array(4).fill('16px')));
const batched = run('manager', many);
batched.frames.shift()();
assert.ok(many.some(card => card.hasG2) && many.some(card => !card.hasG2), 'large updates yield between batches');
while (batched.frames.length) batched.frames.shift()();
assert.ok(many.every(card => card.hasG2), 'all pending cards are eventually updated');
many.forEach(card => { card.isConnected = false; });
batched.mutations([{type:'childList', addedNodes:[], removedNodes:many}]);
while (batched.frames.length) batched.frames.shift()();
assert.equal(batched.watched.size, 0, 'removed cards release their observations');

const below = element('panel', Array(4).fill('12px'));
const visible = run('manager', [below], true, true);
assert.equal(visible.frames.length, 0, 'offscreen cards do not schedule shape reads');
visible.intersects([{target:below,isIntersecting:true}]);
visible.frames.shift()();
assert.equal(below.hasG2, true);
assert.equal(visible.watched.has(below), true);
visible.intersects([{target:below,isIntersecting:false}]);
assert.equal(visible.watched.has(below), false, 'offscreen cards release their resize observer');
console.log('PASS G2 card radii, partial corners, dynamic cards, resizing and native fallback');
