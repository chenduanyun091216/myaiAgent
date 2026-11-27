const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const start = source.indexOf('  function syncCloseButtonPosition(){');
const end = source.indexOf('\n  }', start) + 4;
assert.notEqual(start, -1, 'WiChat defines close button positioning');
const elements = {
  'wichat-window': {hidden:false, classList:{contains:()=>false}, getBoundingClientRect:()=>({right:920,top:50})},
  'wichat-window-close': {style:{}, matches:()=>false, showPopover(){}, hidePopover(){}, hidden:true},
};
const position = new Function('$', `${source.slice(start,end)};return syncCloseButtonPosition;`)(id=>elements[id]);
position();
assert.equal(elements['wichat-window-close'].style.left, '906px', 'the close button sits 4px inside the window right edge');
assert.equal(elements['wichat-window-close'].style.top, '44px', 'the close button sits 4px inside the window top edge');

console.log('PASS WiChat close button is inset 4px from the window corner');
