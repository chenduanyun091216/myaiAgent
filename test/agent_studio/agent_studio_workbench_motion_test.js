const assert = require('assert');
const fs = require('fs');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const template = fs.readFileSync('templates/manager/agent-studio.html', 'utf8');
const css = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(template, /<dialog id="agentStudioWorkbench" class="agent-studio-workbench"/, 'the workbench remains a non-modal dialog');
assert.doesNotMatch(template, /id="agentStudioWorkbench"[^>]*popover=/, 'the workbench itself stays out of the top layer');
assert.match(script, /if\(!el\('agentStudioWorkbench'\)\.open\)\s*\{[\s\S]*?el\('agentStudioWorkbench'\)\.show\(\);[\s\S]*?\}\s*raiseWorkbenchOverlayControls\(\)/, 'the workbench opens in its content-aligned grid host');
assert.match(script, /workbenchContent\.classList\.add\('agent-studio-workbench-content'\);[\s\S]*?workbenchContent\.append\(workbenchHost\);\s*workbenchHost\.append\(workbenchDialog\)/, 'the workbench host shares the moving content box');
assert.match(css, /\.agent-studio-workbench-host\s*\{[^}]*padding:\s*0!important/s, 'the workbench host gets its inset from the content geometry');
assert.match(script, /workbenchHost\.style\.setProperty\('padding',hasFloatingBase\?'0px 0px 0px 0px':`\$\{top\}px \$\{right\}px \$\{bottom\}px \$\{left\}px`,'important'\)/, 'the workbench host follows the content padding');
assert.match(css, /\.agent-studio-workbench-host\s*\{[^}]*z-index:\s*60;/s, 'the workbench paints above the page workspace heading layer');
assert.match(css, /#shell:not\(:has\(#view-agent-studio\.active\)\) \.agent-studio-workbench-host\s*\{[^}]*visibility:\s*hidden;/, 'the open workbench stops covering other views after navigation');
assert.match(index, /agent-studio\/agent-studio\.css\?v=[^"]*workbench-layer-order-01/, 'the style cache key tracks the workbench stacking correction');
assert.match(index, /agent-studio\/agent-studio\.css\?v=[^"]*workbench-navigation-visibility-01/, 'the style cache key tracks navigation visibility');
assert.match(script, /addEventListener\('close',\(\)=>\{[^}]*workbenchPageEnterAnimation\?\.cancel\(\);workbenchPageEnterAnimation=null;restoreWorkbenchOverlayControls\(\);\}\)/, 'closing the dialog cancels its page-enter animation and restores floating controls');
assert.match(script, /event\.key!=='Escape'\|\|!el\('agentStudioWorkbench'\)\.open\)return;\s*if\(!el\('view-agent-studio'\)\?\.classList\.contains\('active'\)\)return;/, 'Escape only closes the workbench while Agent Studio is active');
assert.match(script, /event\.preventDefault\(\);\s*confirmCloseWorkAgent\(\);/, 'Escape still routes through the existing confirmation and sync flow');
assert.doesNotMatch(script, /el\('agentStudioWorkbench'\)\.showModal\(\)/, 'the workbench must not use modal dialog semantics because page navigation stays available');
assert.doesNotMatch(script, /el\('agentStudioWorkbench'\)\.showPopover|fitWorkAgentDialog/, 'the workbench remains a non-modal dialog in its content host');
assert.match(script, /new ResizeObserver\(syncWorkbenchBounds\);\s*workbenchBoundsObserver\.observe\(workbenchContent\)/, 'the workbench host follows content resizing');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*workbench-content-anchor-01/, 'the script cache key tracks the content-anchored workbench');
console.log('PASS workbench follows the content grid while page navigation and top-layer controls remain available');

const vm = require('vm');
const enterStart = script.indexOf('  function animateWorkbenchPageEnter() {');
const enterEnd = script.indexOf('  async function closeWorkAgent() {', enterStart);
const calls = [];
const animation = {cancelled: false, cancel() { this.cancelled = true; }};
const dialog = {open: true, animate(frames, options) { calls.push({frames, options}); return animation; }};
const context = vm.createContext({el: id => id === 'agentStudioWorkbench' ? dialog : null, window: {matchMedia: () => ({matches: false})}});
vm.runInContext(`let workbenchPageEnterAnimation=null;\n${script.slice(enterStart, enterEnd)}\nglobalThis.enter=animateWorkbenchPageEnter;`, context);
context.enter();
assert.equal(calls.length, 1, 'returning to Agent Studio animates the open workbench');
assert.deepStrictEqual(structuredClone(calls[0].frames), [
  {opacity: .78, transform: 'scale(.99)'},
  {opacity: 1, transform: 'scale(1)'},
]);
assert.equal(calls[0].options.duration, 750, 'the workbench page-enter duration matches the system view transition');
assert.equal(calls[0].options.easing, 'cubic-bezier(.22, 1, .36, 1)', 'the workbench page-enter easing matches the system view transition');
context.enter();
assert.equal(animation.cancelled, true, 'a rapid re-entry cancels the previous workbench animation');
assert.match(script, /if \(isActive && !wasActive\) animateWorkbenchPageEnter\(\);/, 'the animation runs only on the inactive-to-active view transition');
assert.match(script, /new MutationObserver\(\(\) => \{[\s\S]*?attributeFilter: \['class'\]/, 'the workbench listens for the Agent Studio view becoming active again');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*workbench-page-enter-01/, 'the script cache key tracks the workbench page-enter animation');
console.log('PASS workbench returns with the same 99%-100% page transition as system views');
