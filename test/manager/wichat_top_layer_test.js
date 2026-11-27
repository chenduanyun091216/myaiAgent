const assert = require('node:assert/strict');
const fs = require('node:fs');

const html = fs.readFileSync('templates/manager/wichat.html', 'utf8');
const script = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const css = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(html, /<section id="wichat-window" class="wichat-window" popover="manual"/, 'the WiChat window can enter the top layer above the Agent Studio workbench');
assert.match(html, /<button id="wichat-pet" class="wichat-pet" popover="manual"/, 'the WiChat launcher also stays in the top layer');
assert.match(html, /<button id="wichat-window-close" class="wichat-window-close" popover="manual"/, 'the floating close button shares the WiChat top layer');
assert.match(script, /\$\('wichat-window'\)\.hidden=false;[^\n]*?try\{\$\('wichat-window'\)\.showPopover\?\.\(\);\}catch\(_\)\{\}/, 'opening WiChat promotes the window to the top layer');
assert.match(script, /\$\('wichat-window'\)\.hidePopover\?\.\(\)/, 'closing WiChat removes the window from the top layer');
assert.match(script, /\$\('wichat-window-close'\)\.hidePopover\?\.\(\)/, 'closing WiChat removes the close button from the top layer');
assert.match(script, /closeButton\.showPopover\?\.\(\)/, 'the close button joins the top layer after positioning');
assert.match(css, /\.wichat-window\[popover\](?:,#wichat-pet\[popover\])?\{inset:auto;margin:0\}/, 'the popover window keeps its dragged position');
assert.match(css, /\.wichat-window-close\[popover\]\{inset:auto;margin:0\}/, 'the popover close button keeps its anchored position');
assert.match(script, /const menu=document\.createElement\('div'\);menu\.className='wichat-file-menu wichat-message-menu';[\s\S]*?menu\.setAttribute\('popover','manual'\);document\.body\.append\(menu\);try\{menu\.showPopover\?\.\(\);\}catch\(_\)\{\}/, 'the right-click message menu joins the top layer above the WiChat window');
assert.match(css, /\.wichat-file-menu\[popover\],\.wichat-conversation-menu\[popover\]\{inset:auto;margin:0\}/, 'top-layer menus keep their viewport coordinates');
assert.match(script, /function syncWiChatPopoverOverlay\(element\)/, 'WiChat overlays are synchronized with the top layer');
assert.match(script, /'wichat-dialog-backdrop','wichat-search-backdrop','wichat-file-preview','wichat-capture-settings','wichat-user-card'/, 'favorites, search, preview, capture and user-card overlays are promoted');
assert.match(script, /initObserver\(new MutationObserver\(sync\),modal,\{attributes:true,attributeFilter:\['class'\]\}\)/, 'the global confirm modal follows the WiChat top layer');
assert.match(script, /screenshotWindow\?\.hidePopover\?\.\(\)/, 'the screenshot editor temporarily suspends the WiChat top layer');
assert.match(script, /function raiseWiChatPet\(\)[\s\S]*?pet\.hidePopover\?\.\(\);\s*pet\.showPopover\?\.\(\);/, 'opening the window re-raises the launcher above it');
assert.match(css, /#wichat-dialog-backdrop\[popover\][^{]*\{inset:0;width:auto;height:auto;/, 'full-screen WiChat overlays fill the viewport after entering the top layer');
assert.match(css, /#modal\[popover\]/, 'the global confirm modal keeps full-screen popover geometry');

assert.match(index, /wichat\/wichat\.js\?v=[^"]*top-layer-wichat-01[^"]*top-layer-modal-01/, 'the script cache key tracks the top-layer WiChat change');
assert.match(index, /wichat\/wichat\.css\?v=[^"]*wichat-polish-05[^"]*shared-switch-01/, 'the style cache key tracks the current WiChat styling');
assert.match(css, /#wichat-toast\[popover\]\{inset:auto;top:20px;left:50%;margin:0;transform:translateX\(-50%\)\}/, 'the file-size feedback stays centered in the top layer');
assert.match(css, /#wichat-toast\{[^}]*max-width:min\(560px,calc\(100vw - 32px\)\)[^}]*padding:12px 18px[^}]*font-size:14px/, 'WiChat feedback remains readable for long file-size errors');
assert.match(index, /wichat\/wichat\.css\?v=[^\"]*wichat-polish-05/, 'the current WiChat styling receives a stylesheet cache key');
console.log('PASS WiChat opens above the Agent Studio workbench in a non-modal top layer');
