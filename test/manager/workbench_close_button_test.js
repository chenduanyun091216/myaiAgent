const assert = require('node:assert/strict');
const fs = require('node:fs');

const managerTemplate = fs.readFileSync('templates/manager/index.html', 'utf8');
const databaseTemplate = fs.readFileSync('templates/manager/database-workbench.html', 'utf8');
const databaseCss = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');
const databaseScript = fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8');
const agentTemplate = fs.readFileSync('templates/manager/agent-studio.html', 'utf8');
const agentCss = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const agentScript = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const wichatScript = fs.readFileSync('static/manager/wichat/wichat.js', 'utf8');
const wichatCss = fs.readFileSync('static/manager/wichat/wichat.css', 'utf8');

assert.match(managerTemplate, /wichat\/wichat\.js\?v=[^"]*20261104-image-copy-menu-02-close-position-03/,
  'WiChat loads the inset close button position');
assert.match(managerTemplate, /agent-studio\/agent-studio\.js\?v=[^"]*20261104-close-inset-02/,
  'Agent Studio loads the inset close button position');
assert.match(managerTemplate, /database-workbench\/database-workbench\.js\?v=[^"]*20261104-close-inset-02-20261104-layout-resync-01/,
  'Database Workbench loads the inset close button position');
assert.match(managerTemplate, /agent-studio\/agent-studio\.css\?v=[^"]*20261104-close-x-center-01/,
  'Agent Studio loads the centered close glyph');
assert.match(managerTemplate, /database-workbench\/database-workbench\.css\?v=[^"]*20261104-close-x-center-01/,
  'Database Workbench loads the centered close glyph');

assert.match(databaseTemplate, /<section id="view-database-workbench"[^>]*>\s*<button[^>]*class="dbw-icon-button dbw-close"[^>]*data-close-workbench[^>]*popover="manual"/,
  'the database workbench close button is outside the clipped frame and enters the top layer');
assert.match(databaseCss, /\.dbw-close\s*\{[^}]*position:\s*fixed;[^}]*z-index:\s*1200;[^}]*inset:\s*auto;/,
  'the database workbench close button uses a fixed top-layer position');
assert.match(databaseCss, /\.dbw-close\s*\{[^}]*width:\s*20px;[^}]*height:\s*20px;/,
  'the database close circle is 20 by 20 pixels');
assert.match(databaseCss, /\.dbw-close::before,\s*\.dbw-close::after\s*\{[^}]*position:\s*absolute;[^}]*left:\s*50%;[^}]*top:\s*50%;[^}]*transform:\s*translate\(-50%,\s*-50%\) rotate\(45deg\)/,
  'the database close glyph is drawn from the circle center');
assert.match(databaseCss, /\.dbw-close::after\s*\{[^}]*transform:\s*translate\(-50%,\s*-50%\) rotate\(-45deg\)/,
  'the database close glyph has two centered strokes');
assert.match(databaseCss, /\.dbw-close\s*\{[^}]*font-size:\s*0;[^}]*line-height:\s*0;/,
  'the database close button hides its text glyph behind the centered strokes');
assert.match(databaseScript, /function syncDatabaseWorkbenchCloseButton\(\)[\s\S]*?rect\.right\s*-\s*14[\s\S]*?rect\.top\s*-\s*6[\s\S]*?showPopover/,
  'the database close button is inset 4px from the frame corner');
assert.match(databaseScript, /function syncDatabaseWorkbenchView\(\)[\s\S]*?root\.getAnimations\?\.\(\)\.forEach[\s\S]*?animation\.addEventListener\('finish', syncDatabaseWorkbenchCloseButton/,
  'the database close button is repositioned after the page entrance animation finishes');
assert.match(databaseScript, /function syncDatabaseWorkbenchView\(\)[\s\S]*?setTimeout\(syncDatabaseWorkbenchCloseButton,\s*800\)/,
  'the database close button resyncs after late page layout changes');
assert.match(agentTemplate, /id="agentStudioWorkbenchClose"[^>]*popover="manual"/,
  'the agent workbench close button can escape clipping through the top layer');
assert.match(agentCss, /#shell #agentStudioWorkbenchClose\[popover\]\s*\{[^}]*position:\s*fixed;[^}]*z-index:\s*1200;[^}]*inset:\s*auto;/,
  'the agent workbench close button uses a fixed top-layer position');
assert.match(agentCss, /#shell #agentStudioWorkbenchClose\s*\{[^}]*width:\s*20px;[^}]*height:\s*20px;/,
  'the agent close circle is 20 by 20 pixels');
assert.match(agentCss, /#shell #agentStudioWorkbenchClose::before,\s*#shell #agentStudioWorkbenchClose::after\s*\{[^}]*position:\s*absolute;[^}]*left:\s*50%;[^}]*top:\s*50%;[^}]*transform:\s*translate\(-50%,\s*-50%\) rotate\(45deg\)/,
  'the agent close glyph is drawn from the circle center');
assert.match(agentCss, /#shell #agentStudioWorkbenchClose::after\s*\{[^}]*transform:\s*translate\(-50%,\s*-50%\) rotate\(-45deg\)/,
  'the agent close glyph has two centered strokes');
assert.match(agentCss, /#shell #agentStudioWorkbenchClose\s*\{[^}]*font-size:0;[^}]*line-height:0;/,
  'the agent close button hides its text glyph behind the centered strokes');
assert.match(agentScript, /function syncAgentStudioWorkbenchCloseButton\(\)[\s\S]*?rect\.right\s*-\s*14[\s\S]*?rect\.top\s*-\s*6[\s\S]*?showPopover/,
  'the agent close button is inset 4px from the frame corner');
assert.match(wichatScript, /closeButton\.style\.left=`\$\{rect\.right-14\}px`;\s*closeButton\.style\.top=`\$\{rect\.top-6\}px`/,
  'WiChat close button is inset 4px from the window corner');
assert.match(wichatCss, /\.wichat-window-close\s*\{[^}]*width:\s*20px;height:\s*20px;/,
  'the WiChat close circle is 20 by 20 pixels');
assert.match(agentScript, /function syncAgentStudioWorkbenchCloseButton\(\)[\s\S]*?hidePopover/,
  'the floating agent workbench close button is hidden when the workbench closes');
assert.match(databaseScript, /let closeButtonReady = false;/,
  'the database close button starts gated until the first object search settles');
assert.match(databaseScript, /async function loadDatabaseWorkbench\(\)[\s\S]*?closeButtonReady = false;[\s\S]*?syncDatabaseWorkbenchCloseButton\(\)/,
  'opening the workbench hides the close button before loading starts');
assert.match(databaseScript, /state\.loadingObjects = false;[\s\S]*?closeButtonReady = true;[\s\S]*?syncDatabaseWorkbenchCloseButton\(\)/,
  'the close button appears only after the object search finishes');
assert.match(databaseScript, /function syncDatabaseWorkbenchCloseButton\(\)[\s\S]*?!closeButton \|\| !root\.classList\.contains\('active'\) \|\| !closeButtonReady[\s\S]*?hidePopover/,
  'the close button stays hidden while the search gate is closed');

console.log('PASS workbench close glyphs are centered and buttons share a 4px inset');
