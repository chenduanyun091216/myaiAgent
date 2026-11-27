const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/agent-studio/agent-studio.js', 'utf8');
const css = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');
const renderer = fs.readFileSync('static/manager/chat/renderer.js', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(script, /\['pin',agent\.is_pinned\?'取消置顶':'置顶'\],\['config','配置'\]/, 'agent menu offers pin and unpin');
assert.match(script, /agents\/\$\{agent\.id\}\/pin`,\{method:'POST',body:JSON\.stringify\(\{is_pinned:pinned\}\)\}/, 'pin uses the dedicated agent pin endpoint');
assert.match(script, /sortAgentsByPin\(agents\)/, 'pinned agents are ordered first in the mine tab');
assert.match(script, /card\.classList\.toggle\('is-pinned', !isSystem && Boolean\(agent\.is_pinned\)\)/, 'pinned cards expose a state class');
assert.ok(script.includes("pin.textContent='📌'"), 'agent pin uses the WiChat pushpin marker');
assert.match(renderer, /class="chat-session-pin"[^>]*role="img">📌<\/span>/, 'chat history uses the same WiChat pushpin marker');
assert.doesNotMatch(css, /\.is-pinned \.agent-studio-list-item \{[^}]*padding-left/, 'the pin must not reserve content space or shift card text');
assert.match(css, /\.agent-studio-pin \{[^}]*position:absolute;[^}]*top:0;[^}]*left:6px;[^}]*font-size:12px;[^}]*transform:rotate\(-32deg\)/, 'pin overlays the top-left corner with the WiChat rotation');
assert.match(index, /agent-studio\/agent-studio\.css\?v=[^"]*agent-pin-02/, 'agent studio styles use the pin overlay cache key');
assert.match(index, /agent-studio\/agent-studio\.js\?v=[^"]*agent-pin-01/, 'agent studio script uses the pin cache key');
console.log('PASS agent studio pin menu, ordering, WiChat-style red marker and cache keys');
