const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');

// 模板卡片曾依赖早期全局 `input,textarea,select { width:100% }`。该规则收窄后，
// 标识符和提示词退回浏览器固有宽度（约 171px / 146px），卡片右侧留下大块空白，
// 「更多配置」的输入还会压到相邻列。这里锁定恢复后的列宽规则。
assert.match(
  css,
  /#shell #templateRows \.template-card :is\(\.template-identifier, \.template-prompt\)[\s\S]*?\{[^}]*width:\s*100%/,
  'template identifier and prompt fill the card column',
);
assert.match(
  css,
  /#shell \.template-more \.config-grid :is\(input, select\)[\s\S]*?\{[^}]*width:\s*100%/,
  'template settings inputs and selects fill their grid column',
);
assert.match(
  css,
  /#shell \.template-more \.config-grid \.field label\s*\{[^}]*display:\s*block/,
  'template settings labels sit above their control instead of inline',
);

console.log('PASS template fields fill their column and settings labels stack above controls');
