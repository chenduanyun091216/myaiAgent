const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const wichatSource = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const favoritesSource = fs.readFileSync('static/manager/personal-favorites/personal-favorites.js', 'utf8');
const workbenchSource = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const workbenchCss = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const workbenchTemplate = fs.readFileSync('templates/manager/agent-studio.html', 'utf8');
const syncStart = wichatSource.indexOf('  function syncMaximizedBounds(){');
const syncEnd = wichatSource.indexOf('  function syncPetVisibility()', syncStart);
const syncSource = wichatSource.slice(syncStart, syncEnd);

assert.ok(syncStart >= 0 && syncEnd > syncStart, 'WiChat maximized bounds function exists');
assert.doesNotMatch(syncSource, /activeViews|activateForMeasure|classList\.(?:add|remove)\('active'\)/,
  'WiChat measures its frame without toggling active pages');
assert.ok(/workbenchContent\.classList\.add\('agent-studio-workbench-content'\);[\s\S]*?workbenchContent\.append\(workbenchHost\);\s*workbenchHost\.append\(workbenchDialog\)/.test(workbenchSource),
  'Agent Studio work mode is anchored inside the moving content box');
assert.match(workbenchTemplate, /<dialog id="agentStudioWorkbench" class="agent-studio-workbench"/,
  'the work mode stays a non-modal dialog in its layout host');
assert.doesNotMatch(workbenchTemplate, /id="agentStudioWorkbench"[^>]*popover=/,
  'the frame itself is not detached into the top layer');
assert.match(workbenchCss, /\.agent-studio-workbench-host\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0;[^}]*background:\s*transparent/s,
  'the host fills the main content box and follows it synchronously in every layout');
assert.match(workbenchCss, /\.agent-studio-workbench-host\s*\{[^}]*z-index:\s*60;/,
  'the host stays above ordinary page content, including its elevated workspace heading');
assert.match(workbenchCss, /#shell > \.content\.agent-studio-workbench-content\s*\{[^}]*position:\s*relative/s,
  'the main content provides the workbench host positioning context');
assert.match(workbenchCss, /\.agent-studio-workbench-host\s*\{[^}]*padding:\s*0!important/s,
  'the workbench frame inset is supplied by the shared content geometry');
assert.match(workbenchSource, /bottom=Math\.max\(0,pixels\(style\.paddingBottom\)-top\)/,
  'the workbench bottom edge uses the same inset calculation as WiChat');
assert.match(workbenchCss, /\.agent-studio-workbench\s*\{[^}]*position:\s*relative;[^}]*flex:\s*1 1 auto;[^}]*width:\s*100%;[^}]*height:\s*auto/s,
  'the workbench fills the host content box, including the same theme padding');
assert.match(workbenchSource, /const workbenchBoundsObserver=new ResizeObserver\(syncWorkbenchBounds\);[\s\S]*?workbenchBoundsObserver\.observe\(workbenchContent\);[\s\S]*?workbenchBoundsObserver\.observe\(workbenchDialog\)/,
  'workbench bounds update when the shared content geometry changes');
assert.match(syncSource, /const content=document\.querySelector\('#shell > \.content'\)/,
  'WiChat still measures the original main content column');
assert.match(syncSource, /rect\.bottom-pixels\(contentStyle\.borderBottomWidth\)-pixels\(contentStyle\.paddingBottom\)\+pixels\(contentStyle\.paddingTop\)/,
  'WiChat maximized frame follows the chat workspace bottom while preserving its page inset');
const base = {getBoundingClientRect: () => ({left: 258, top: 8, right: 1432, bottom: 892})};
const baseStyle = {getPropertyValue: () => '12px', paddingTop: '12px', paddingRight: '12px', paddingBottom: '12px', paddingLeft: '12px'};
const properties = {};
const win = {classList: {contains: () => true}, style: {setProperty: (name, value) => {properties[name] = value;}}};
vm.runInNewContext(syncSource + '\nsyncMaximizedBounds()', {
  $: () => win, document: {querySelector: () => base}, getComputedStyle: () => baseStyle, innerWidth: 1440, innerHeight: 900,
});
assert.deepEqual(
  ['left', 'top', 'width', 'height'].map(edge => properties[`--wichat-max-${edge}`]),
  ['258px', '8px', '1174px', '884px'],
  'maximized WiChat matches the outer bounds of the 3D base',
);
const workbenchSync = workbenchSource.slice(workbenchSource.indexOf('const syncWorkbenchBounds='), workbenchSource.indexOf('workbenchContent.append(workbenchHost)'));
vm.runInNewContext(workbenchSync + '\nsyncWorkbenchBounds()', {
  workbenchContent: base, getComputedStyle: () => baseStyle, syncAgentStudioWorkbenchCloseButton() {},
  workbenchHost: {style: {setProperty: (name, value) => {properties[name] = value;}}},
});
assert.equal(properties.padding, '0px 0px 0px 0px', 'Work mode fills the 3D base without content padding');
assert.match(wichatSource, /raisePersonalFavoritesAboveWiChat\?\.\(\)/,
  'opening WiChat raises the personal favorites entry above its popover');
assert.match(wichatSource, /restorePersonalFavoritesAfterWiChat\?\.\(\)/,
  'closing WiChat restores the personal favorites layer');
assert.match(favoritesSource, /window\.raisePersonalFavoritesAboveWiChat\s*=\s*\(\)\s*=>/,
  'personal favorites exposes a WiChat layer promotion hook');
assert.match(favoritesSource, /window\.restorePersonalFavoritesAfterWiChat\s*=\s*\(\)\s*=>/,
  'personal favorites removes its temporary WiChat layer when appropriate');

console.log('PASS WiChat and Agent Studio share the content grid geometry without delayed frame synchronization');
