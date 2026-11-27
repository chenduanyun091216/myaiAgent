const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {marked} = require('../../static/manager/vendor/marked-12.0.2.min.js');
const helpSource = fs.readFileSync('static/manager/help/documents.js', 'utf8');
const workbenchSource = fs.readFileSync('static/manager/api-docs/api-docs.css', 'utf8');
assert.match(workbenchSource,/\.help-doc \.chat-code-block pre\{[^}]*overflow:auto/);
const start = helpSource.indexOf('function managerHelpLink(');
const end = helpSource.indexOf('\nfunction prepareManagerHelpLinks(', start);
assert.ok(start >= 0 && end > start);
const context = {};
vm.runInNewContext(helpSource.slice(start, end), context);
const documents = fs.readdirSync('docs').filter(name => name.endsWith('.md'));
let count = 0;
function checkTokens(tokens) {
  for (const token of tokens) {
    if (token.type === 'link' && /^(?:\.\/)?[^/?#]+\.md(?:#.*)?$/i.test(token.href)) {
      const result = context.managerHelpLink(token.href, documents);
      assert.ok(result, `Missing target: ${token.href}`);
      const url = new URL(result.href, 'http://127.0.0.1:28081');
      assert.equal(url.pathname, '/jxai/manager');
      assert.equal(url.searchParams.get('view'), 'tools');
      assert.equal(url.searchParams.get('docTab'), 'help');
      assert.equal(url.searchParams.get('helpDoc'), result.name);
      if (result.hash) {
        const target = marked.lexer(fs.readFileSync(`docs/${result.name}`, 'utf8'));
        const slug = text => text.trim().toLowerCase().replace(/[`*_~]/g, '').replace(/[^\w\u00a0-\uffff -]/g, '').replace(/\s+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '') || 'section';
        assert.ok(target.some(token => token.type === 'heading' && slug(token.text) === decodeURIComponent(result.hash.slice(1))), `Missing chapter: ${token.href}`);
      }
      count++;
    }
    if (token.tokens) checkTokens(token.tokens);
    if (token.items) checkTokens(token.items);
    if (token.header) checkTokens(token.header);
    if (token.rows) token.rows.forEach(checkTokens);
  }
}
for (const name of documents) checkTokens(marked.lexer(fs.readFileSync(`docs/${name}`, 'utf8')));
const chapter = context.managerHelpLink('01-系统简介.md#第一次使用', documents);
assert.equal(chapter.hash, '#第一次使用');
assert.equal(context.managerHelpLink(encodeURIComponent('02-智能问答与知识库.md'), documents).name, '02-智能问答与知识库.md');
for (const href of ['https://example.com/a.md', '//example.com/a.md', '/docs', '#标题', '../secret.md', 'development/01-readme.md', 'missing.md', '%ZZ.md', 'javascript:alert(1)']) assert.equal(context.managerHelpLink(href, documents), null, href);
assert.ok(count >= documents.length - 1);
assert.ok(helpSource.includes('prepareManagerHelpLinks();'));
console.log(`Help links passed: ${count} relative links across ${documents.length} documents, encoded names, chapters and external-link boundaries`);
