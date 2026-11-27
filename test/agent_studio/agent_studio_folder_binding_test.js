const assert=require('node:assert/strict');
const fs=require('node:fs');

const script=fs.readFileSync('static/manager/agent-studio/agent-studio.js','utf8');
const template=fs.readFileSync('templates/manager/agent-studio.html','utf8');
const index=fs.readFileSync('templates/manager/index.html','utf8');

assert(!template.includes('agentStudioRebindProjectButton'),'work mode must not offer a folder rebinding action');
assert.match(script,/agentStudioChooseProject'\)\.classList\.toggle\('hidden',Boolean\(agent\)\)/,'existing agents must hide the folder picker');
assert.match(script,/创建后不可更换，如需更换请新建智能体/,'existing work agents must explain the immutable folder rule');
assert.match(script,/工作型智能体创建后不能更换项目文件夹；请新建智能体绑定其他文件夹/,'stale picker events must not replace a saved binding');
assert.match(index,/agent-studio\/agent-studio\.js\?v=[^"]*folder-binding-immutable-01/,'folder policy changes must invalidate the cached script');
assert(!script.includes('rebindWorkProject'),'the old rebind flow must be removed');

console.log('PASS Agent Studio folder binding is fixed at agent creation');
