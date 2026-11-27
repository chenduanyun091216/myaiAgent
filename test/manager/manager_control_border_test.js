const assert = require('node:assert/strict');
const fs = require('node:fs');

const styles = fs.readFileSync('templates/manager/styles.html', 'utf8');
const focus = fs.readFileSync('static/manager/shared/manager-focus.css', 'utf8');

// 表单控件的基础规则必须重置 border 简写。只写 border-color 会保留浏览器
// 默认的 `2px inset` 边框，所有输入框都会带上内阴影式的“类 3D”斜面。
assert.match(
  styles,
  /input,textarea,select \{ border:1px solid #dce5f1; border-radius:11px; background:#fff; \}/,
  'base form controls use a flat 1px solid border',
);
assert.doesNotMatch(
  styles,
  /input,textarea,select \{ border-color:#dce5f1/,
  'base form controls do not fall back to the UA 2px inset border',
);
assert.match(
  focus,
  /outline: 1px solid color-mix\(in srgb, var\(--manager-dropdown-accent, #08766d\) 58%, #fff\) !important;/,
  'keyboard focus stays a 1px flat ring',
);

console.log('PASS form controls keep flat 1px borders and a 1px focus ring');
