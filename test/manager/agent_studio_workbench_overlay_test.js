const assert = require('node:assert/strict');
const fs = require('node:fs');

const workbench = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const workbenchCss = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const appearance = fs.readFileSync('static/manager/appearance.js', 'utf8');
const favorites = fs.readFileSync('static/manager/personal-favorites/personal-favorites.js', 'utf8');
const favoritesCss = fs.readFileSync('static/manager/personal-favorites/personal-favorites.css', 'utf8');
const motionCss = fs.readFileSync('static/manager/shared/manager-motion.css', 'utf8');
const wichat = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');

assert.ok(/function raiseWorkbenchOverlayControls\(\)[\s\S]*?wichat-pet[\s\S]*?raiseWorkbenchPopover\(el\('openPersonalFavorites'\)\)/.test(workbench),
  'WiChat and personal favorites controls remain in the top layer above the workbench');
assert.ok(/function raiseWorkbenchSettings\(\)[\s\S]*?raiseWorkbenchPopover\(settingsPanel,true\)/.test(workbench),
  'settings is moved to the top of the layer stack above the workbench');
assert.ok(/function openManagerSettings\(\)[\s\S]*?raiseAgentStudioWorkbenchSettings/.test(appearance),
  'opening settings from the sidebar promotes the drawer above the workbench');
assert.ok(/function openManagerSettings\(\)\{\$\('settingsPanel'\)\.classList\.remove\('hidden'\);if\(typeof window\.raiseAgentStudioWorkbenchSettings==='function'\)window\.raiseAgentStudioWorkbenchSettings\(\)/.test(appearance),
  'opening settings uses its dedicated top-layer promotion path');
assert.ok(/#settingsPanel,\s*#settingsPanel\s*\{[^}]*overlay\s+\.5s\s+allow-discrete/s.test(motionCss),
  'the settings drawer keeps its entrance and exit transitions while moving into the top layer');
assert.ok(/#settingsPanel\[popover\][^{]*\{[^}]*inset:\s*0;[^}]*margin:\s*0/s.test(motionCss),
  'the promoted settings backdrop keeps its full-screen geometry');
assert.ok(/workbenchContent\.classList\.add\('agent-studio-workbench-content'\);[\s\S]*?workbenchContent\.append\(workbenchHost\);\s*workbenchHost\.append\(workbenchDialog\)/.test(workbench),
  'the workbench host is anchored inside the content element that moves with the page');
assert.ok(/#shell > \.content\.agent-studio-workbench-content\s*\{[^}]*position:\s*relative/s.test(workbenchCss),
  'the moving content element provides the workbench host positioning context');
assert.ok(/\.agent-studio-workbench-host\s*\{[^}]*position:\s*absolute;[^}]*z-index:\s*60;[^}]*inset:\s*0;[^}]*padding:\s*0!important;[^}]*background:\s*transparent/s.test(workbenchCss),
  'the workbench host leaves its frame inset to the live shared content bounds');
assert.ok(/\.agent-studio-workbench\s*\{[^}]*position:\s*relative;[^}]*flex:\s*1 1 auto;[^}]*width:\s*100%;[^}]*height:\s*auto/s.test(workbenchCss),
  'the workbench fills its content-aligned host without JavaScript geometry updates');
const workbenchNavHoverRule = workbenchCss.match(/#shell:has\(#agentStudioWorkbench\[open\]\) \.nav button:not\(\.active\):hover\s*\{([^}]*)\}/)?.[1] || '';
assert.ok(/background:transparent!important/.test(workbenchNavHoverRule) && /transition:none!important/.test(workbenchNavHoverRule) && /transform:none!important/.test(workbenchNavHoverRule),
  'hovering non-active sidebar menus cannot animate or flash while work mode is open');
assert.ok(/function raiseWorkbenchOverlayControls\(\)\s*\{\s*if\(!el\('agentStudioWorkbench'\)\?\.open\)return;[\s\S]*?openPersonalFavorites/.test(workbench),
  'the workbench overlay helper only raises controls while work mode is open');
assert.ok(/window\.raiseAgentStudioWorkbenchOverlayControls\s*=\s*raiseWorkbenchOverlayControls/.test(workbench),
  'WiChat can re-raise workbench controls after it enters the top layer');
assert.ok(/function restoreWorkbenchOverlayControls\(\)[\s\S]*?openPersonalFavorites[\s\S]*?hidePopover[\s\S]*?removeAttribute\('popover'\)/.test(workbench),
  'the personal favorites entry returns to its normal page layer when work mode closes');
assert.ok(/restoreWorkbenchOverlayControls\(\)[\s\S]*?personalFavoritesPanel[\s\S]*?hidePopover[\s\S]*?removeAttribute\('popover'\)/.test(workbench),
  'an already-open favorites drawer also returns to its normal layer when work mode closes');
assert.ok(/const favoritesPanel=el\('personalFavoritesPanel'\);\s*if\(favoritesPanel&&!favoritesPanel\.hidden\)raiseWorkbenchPopover\(favoritesPanel\)/.test(workbench),
  'an already-open favorites drawer is raised when work mode opens');
assert.ok(/agentStudioWorkbench'\)\.addEventListener\('close',[\s\S]*?restoreWorkbenchOverlayControls\(\)/.test(workbench),
  'closing work mode restores its floating controls');
assert.match(workbench, /const syncWorkbenchBounds=\(\)=>\{[\s\S]*?style\.paddingTop[\s\S]*?style\.paddingRight[\s\S]*?style\.paddingBottom[\s\S]*?style\.paddingLeft[\s\S]*?workbenchHost\.style\.setProperty\('padding'/,
  'the workbench uses the same live content insets as WiChat');
assert.match(workbench, /const workbenchBoundsObserver=new ResizeObserver\(syncWorkbenchBounds\);[\s\S]*?workbenchBoundsObserver\.observe\(workbenchContent\);[\s\S]*?workbenchBoundsObserver\.observe\(workbenchDialog\)/,
  'the workbench inset stays aligned when its content box resizes');
assert.ok(/el\('agentStudioWorkbench'\)\.show\(\);[\s\S]*?\}\s*raiseWorkbenchOverlayControls\(\)/.test(workbench),
  'the workbench stays in the shared content grid while floating controls enter the top layer');
assert.ok(/function openPersonalFavoritesPanel\(\)[\s\S]*?agentStudioWorkbench[\s\S]*?showPopover/.test(favorites),
  'the personal favorites drawer enters the top layer when opened over work mode');
const openFavoritesSource = favorites.slice(favorites.indexOf('function openPersonalFavoritesPanel()'), favorites.indexOf('window.resetPersonalFavorites'));
const topLayerIndex = openFavoritesSource.indexOf("panel.setAttribute('popover', 'manual')");
const unhideIndex = openFavoritesSource.indexOf('panel.hidden = false');
const showPopoverIndex = openFavoritesSource.indexOf('panel.showPopover?.()');
assert.ok(topLayerIndex >= 0 && topLayerIndex < unhideIndex && unhideIndex < showPopoverIndex,
  'the drawer enters the top layer before becoming visible, avoiding an intermediate page-layer frame');
assert.match(openFavoritesSource, /favoritesSearch'\)\.focus\(\{preventScroll:\s*true\}\)/,
  'focusing the search field cannot scroll or shake the workbench');
assert.ok(/#openPersonalFavorites\[popover\][^{]*\{[^}]*top:\s*50%;[^}]*right:\s*-14px;[^}]*margin:\s*0/s.test(favoritesCss),
  'the top-layer favorites entry keeps its viewport position');
assert.ok(/#personalFavoritesPanel\[popover\][^{]*\{[^}]*inset:\s*0;[^}]*margin:\s*0/s.test(favoritesCss),
  'the top-layer favorites drawer still fills the viewport');
assert.ok(/#personalFavoritesPanel\[hidden\]\s*\{[^}]*pointer-events:\s*auto/s.test(motionCss),
  'the fading favorites backdrop blocks clicks through to the workbench');
assert.ok(/#personalFavoritesPanel\s*\{[^}]*overlay\s+\.5s\s+allow-discrete/s.test(motionCss),
  'the drawer remains in the top layer until its exit completes');
assert.ok(/#personalFavoritesPanel\s*\{[^}]*opacity:\s*1;\s*transition:\s*opacity\s+\.5s\s+ease,\s*display\s+\.5s\s+allow-discrete,\s*overlay\s+\.5s\s+allow-discrete/s.test(motionCss),
  'the original backdrop fade is preserved while the drawer stays in the top layer');
assert.ok(/#personalFavoritesPanel \.favorites-drawer\s*\{[^}]*transition:\s*transform\s+\.6s\s+cubic-bezier\(\.22,\s*1,\s*\.36,\s*1\)/s.test(motionCss),
  'the original full-width 0.6 second drawer slide remains intact');
assert.ok(/@starting-style\s*\{\s*#personalFavoritesPanel\s*\{\s*opacity:\s*0;\s*\}\s*#personalFavoritesPanel \.favorites-drawer\s*\{\s*transform:\s*translateX\(100%\)/.test(motionCss),
  'the drawer starts a full drawer-width to the right');
assert.doesNotMatch(motionCss, /data-agent-studio-workbench-popover[^}]*\.favorites-drawer|\.favorites-drawer[^}]*transition-duration:\s*\.24s/,
  'workbench mode does not override the original drawer motion');
const openWindow = wichat.slice(wichat.indexOf('function openWindow('), wichat.indexOf('function closeWindow(', wichat.indexOf('function openWindow(')));
assert.ok(openWindow.indexOf('raiseWiChatPet();') >= 0 && openWindow.indexOf('raiseWiChatPet();') < openWindow.indexOf('window.raiseAgentStudioWorkbenchOverlayControls?.();'),
  'opening WiChat raises the personal favorites entry and any open drawer above it');
assert.ok(/#personalFavoritesPanel\[hidden\]\s+\.favorites-drawer\s*\{[^}]*pointer-events:\s*none/s.test(motionCss),
  'the closing favorites drawer itself cannot be interacted with');
assert.ok(/event\.target\s*===\s*panel\s*&&\s*!panel\.hidden/.test(favorites),
  'clicks on the closing backdrop do not retrigger drawer close');

console.log('PASS Agent Studio workbench keeps WiChat and personal favorites controls visible and layered');
