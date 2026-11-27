const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8');

// 对象导航的搜索框需要填满它所在的 .dbw-filter-wrap。否则 input 保持浏览器
// 固有宽度（约 176px），比下方同宽的连接卡片短一截，右侧留下空档。
assert.match(
  css,
  /\.dbw-filter-wrap input \{[^}]*box-sizing:\s*border-box;[^}]*width:\s*100%/,
  'database workshop object filter fills the navigator width',
);

// 右上角数据库下拉框同样要填满 picker，才能和下方“运行SQL”按钮右对齐；
// picker 留白时必须由 select 吸收，不能把右侧 44px 空档留在按钮组里。
assert.match(
  css,
  /\.dbw-database-picker select \{[^}]*flex:\s*1 1 auto;/,
  'database picker select fills the remaining header width',
);

console.log('PASS database workshop filter and header database picker align to the right edge');
