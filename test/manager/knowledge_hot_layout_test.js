const assert = require('node:assert/strict');
const fs = require('node:fs');

const template = fs.readFileSync('templates/manager/knowledge-base.html', 'utf8');
const css = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
const section = template.match(/<section class="knowledge-hot-card">([\s\S]*?)<\/section>/)?.[1];

assert.ok(section, 'popular knowledge section exists');
const ruleIndex = section.indexOf('热度规则：检索 +1 · 点赞 +5');
const headingIndex = section.indexOf('knowledge-section-heading');
const listIndex = section.indexOf('id="knowledgeHotList"');
assert.ok(ruleIndex > headingIndex && ruleIndex < listIndex, 'heat rules sit in the section heading above the cards');
assert.doesNotMatch(section, /knowledge-hot-note/, 'the bottom rule note is removed');
assert.match(css, /\.knowledge-hot-list\s*\{[^}]*flex:1;[^}]*min-height:0;[^}]*overflow:auto;/, 'cards use the space below the heading and scroll within the panel');

console.log('popular knowledge layout regression: passed');
