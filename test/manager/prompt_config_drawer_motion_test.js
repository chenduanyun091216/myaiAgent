const assert = require('node:assert/strict');
const fs = require('node:fs');

const styles = fs.readFileSync('static/manager/app-config/query-prompts.css', 'utf8');
const queryPrompts = fs.readFileSync('static/manager/app-config/query-prompts.js', 'utf8');
const agentStudio = fs.readFileSync('static/manager/app-config/agent-studio.js', 'utf8');
const aiSql = fs.readFileSync('static/manager/app-config/ai-sql.js', 'utf8');

assert.match(styles, /\.query-prompts-dialog\s*\{[^}]*width:\s*min\(960px, calc\(100vw - 32px\)\)/s, 'all three prompt drawers share the reduced width');
assert.match(styles, /\.query-prompts-dialog\[open\]\s*\{\s*animation: query-prompts-drawer-in \.6s/s, 'prompt drawers open with the shared 0.6 second animation');
assert.match(styles, /\.query-prompts-dialog\[open\]::backdrop\s*\{\s*animation: query-prompts-backdrop-in \.6s/s, 'the backdrop fades in with the drawer');
assert.match(styles, /\.query-prompts-dialog\[open\]\.is-closing\s*\{\s*animation: query-prompts-drawer-out \.6s/s, 'prompt drawers close with the same shared timing');
assert.match(styles, /\.query-prompts-dialog\[open\]\.is-closing::backdrop\s*\{\s*animation: query-prompts-backdrop-out \.6s/s, 'the backdrop fades out with the drawer');
assert.match(styles, /@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{[^}]*query-prompts-dialog/s, 'reduced-motion preference remains supported');

for (const [name, source, dialog] of [
  ['query and retrieval', queryPrompts, 'queryPromptsDialog'],
  ['Agent Studio Chat', agentStudio, 'agentStudioPromptDialog'],
  ['SQLAI', aiSql, 'aiSqlPromptDialog'],
]) {
  assert.match(source, new RegExp(`${dialog}\\.showModal\\(\\)`), `${name} drawer still opens natively`);
  assert.match(source, new RegExp(`closePromptConfigDialog\\(${dialog}\\)`), `${name} drawer uses the shared animated close`);
}

assert.match(queryPrompts, /const closePromptConfigDialog\s*=\s*dialog\s*=>/);
assert.match(queryPrompts, /setTimeout\([^\n]*600\)/, 'native close waits for the CSS exit animation');
console.log('PASS prompt configuration drawer width and motion');
