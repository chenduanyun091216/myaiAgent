const assert = require('node:assert/strict');
const fs = require('node:fs');

const script = fs.readFileSync('static/manager/app-config/abao.js', 'utf8');
const categories = fs.readFileSync('static/manager/app-config/categories.js', 'utf8');
const appConfig = fs.readFileSync('static/manager/app-config.js', 'utf8');
assert.match(script, /className = 'template-card app-config-card abao-prompt-config-card'/);
assert.match(script, /JSON\.stringify\(\{abao_prompts: overrides\}\)/);
assert.match(script, /恢复默认中文提示词/);
assert.match(script, /恢复默认英文提示词/);
assert.match(script, /selectAbaoPromptLanguage\('zh'\)/);
assert.match(script, /selectAbaoPromptLanguage\('en'\)/);
assert.match(script, /abao_log_prompts: enabled/);
assert.match(script, /记录提示词摘要/);
assert.match(script, /仅记录消息数量与总字符数/);
assert.doesNotMatch(script, /将完整模型消息/);
assert.doesNotMatch(script, /当前调用语言|abao-prompt-active-language|query-prompts-flow-tabs|data-language=|abao_prompt_language: language/);
assert.match(categories, /'A宝提示词'/);
assert.match(appConfig, /'查询检索提示词':'<circle/);
assert.match(appConfig, /'SQLAI提示词':'<ellipse/);
assert.match(appConfig, /'A宝提示词':'<rect/);
assert.match(fs.readFileSync('static/manager/app-config/query-prompts.css', 'utf8'), /abao-prompt-config-card \.abao-prompt-open \{ align-self: flex-start; \}/);

console.log('PASS A宝 bilingual prompt controls, logging and dedicated card icon');
