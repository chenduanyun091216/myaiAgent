const fs = require('fs');
const path = require('path');
const assert = require('assert');
const css = fs.readFileSync(path.join(__dirname, '../../static/manager/agent-studio/agent-studio.css'), 'utf8');
const enterprise = fs.readFileSync(path.join(__dirname, '../../static/manager/shared/manager-enterprise.css'), 'utf8');

assert.match(css, /\.agent-studio-workbench \{[^}]*--agent-workbench-surface:var\(--manager-dropdown-surface,var\(--panel\)\);[^}]*background:var\(--agent-workbench-surface\);/);
assert.match(css, /\.agent-studio-workbench-header,\.agent-studio-workbench-conversations,\.agent-studio-workbench-files,\.agent-studio-workbench-chat \{ background:var\(--agent-workbench-surface\); \}/);
assert.match(css, /\.agent-studio-workbench\.workbench-modal-open \{ border:0 !important; outline:none; box-shadow:none !important; \}/);
assert.match(css, /\.agent-studio-confirm-layer::backdrop \{ background:rgba\(11,24,61,\.4\); backdrop-filter:blur\(4px\); \}/);
assert.match(css, /#agentStudioConfirmLayer #modal \{ background:transparent; backdrop-filter:none; -webkit-backdrop-filter:none; \}/);
const script = fs.readFileSync(path.join(__dirname, '../../static/manager/agent-studio/agent-studio.js'), 'utf8');
assert.match(script, /layer\.id='agentStudioConfirmLayer';[\s\S]*?showManagerModalInLayer\(layer,show,\.\.\.args\)/);
assert.match(css, /#shell #agentStudioWorkbench #agentStudioConversationList \.agent-studio-conversation-item \{[^}]*padding-right:14px;[^}]*padding-left:14px;/);
assert.match(css, /\.agent-studio-workbench-conversations \.chat-session-name \{[^}]*font-size:13px;/);
assert.match(css, /#shell \.agent-studio-workbench-conversations\.chat-sidebar \{[^}]*padding:0 12px 12px;/,
  'work-mode history starts directly below the workbench header');
assert.doesNotMatch(css, /#shell \.agent-studio-workbench-conversations \.chat-sidebar-head \{/,
  'work-mode history header inherits the Smart Chat header height');
assert.match(enterprise, /#shell \.agent-studio-workbench-conversations \.chat-kicker \{ display: none; \}/,
  'work-mode history hides the redundant kicker like Smart Chat');
assert.match(enterprise, /#shell \.agent-studio-workbench-conversations \.chat-new \{[^}]*height: 30px;[^}]*background: color-mix\(in srgb, var\(--brand\) 7%, var\(--surface\)\);/,
  'work-mode new conversation uses the compact Smart Chat card');
assert.match(enterprise, /#shell \.agent-studio-workbench-conversations \.chat-session \{[^}]*padding: 8px 11px;[^}]*border-radius: 10px;/,
  'work-mode history rows use the Smart Chat row rhythm');
assert.match(css, /#shell \.agent-studio-workbench-conversations \.agent-studio-conversation-item \{[^}]*position:relative;[^}]*z-index:1;/,
  'history cards stay above the sliding selection highlight');
assert.match(css, /#shell \.agent-studio-workbench-conversations \.agent-studio-conversation-item\.manager-selection-in-motion \{[^}]*background:transparent!important;[^}]*box-shadow:none!important;/,
  'the card background yields to the sliding highlight while it moves');
const template = fs.readFileSync(path.join(__dirname, '../../templates/manager/agent-studio.html'), 'utf8');
assert.match(template, /class="agent-studio-work-composer chat-composer"/);
assert.match(template, /class="chat-compose-row">\s*<textarea id="agentStudioWorkInput"/);
assert.match(template, /id="agentStudioWorkAttach"[^>]*>[\s\S]*?<\/button>\s*<div class="agent-studio-work-composer-footer">[\s\S]*?<\/div>\s*<button id="agentStudioWorkSend"/,
  'upload, mode hint and send occupy the same in-flow action row');
assert.match(css, /#shell \.agent-studio-work-composer \.chat-compose-row \{[^}]*display:grid;[^}]*grid-template-columns:auto minmax\(0,1fr\) auto;/);
const workUpload = template.match(/<button id="agentStudioWorkAttach"[^>]*>/)[0];
assert.match(workUpload, /aria-label="上传对话附件"/);
assert.doesNotMatch(workUpload, /\s(?:title|data-manager-tooltip-text)=/);
const index = fs.readFileSync(path.join(__dirname, '../../templates/manager/index.html'), 'utf8');
assert.match(index, /agent-studio\.css\?v=[^"]*work-history-font-01/);
console.log('PASS agent_studio_workbench_theme_test');
