const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { marked } = require('../../static/manager/vendor/marked-12.0.2.min.js');

const markdownScript = fs.readFileSync('static/manager/chat/markdown.js', 'utf8');
const managerScripts = `${markdownScript}\n${fs.readFileSync('static/manager/manager-core.js', 'utf8')}`;
const start = markdownScript.indexOf('function normalizeManagerCjkEmphasis(');
const end = markdownScript.indexOf('\nfunction renderManagerMarkdown(', start);
assert.ok(start >= 0 && end > start, 'CJK emphasis normalizer is available before the shared Markdown renderer');
assert.ok(fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('chat/markdown.js') < fs.readFileSync('templates/manager/scripts.html', 'utf8').indexOf('manager-core.js'));
const context = {};
vm.runInNewContext(`${managerScripts.slice(start, end)};this.normalizeManagerCjkEmphasis=normalizeManagerCjkEmphasis;`, context);

const render = source => marked.parse(context.normalizeManagerCjkEmphasis(source), { gfm: true, breaks: true });
const mysql = render('MySQL 是目前世界上最流行的**开源关系型数据库管理系统(RDBMS)**之一,由瑞典 MySQL AB 公司开发。');
assert.match(mysql, /<strong>开源关系型数据库管理系统\(RDBMS\)<\/strong>&#8203;之一/);

for (const [source, tag] of [
  ['中文**加粗)**后文', 'strong'],
  ['中文**加粗！**后文', 'strong'],
  ['中文__加粗。__后文', 'strong'],
  ['中文*倾斜)*后文', 'em'],
  ['中文_倾斜。_后文', 'em'],
  ['中文***粗斜体！***后文', 'em'],
]) assert.match(render(source), new RegExp(`<${tag}[^>]*>`), source);

assert.match(render('中文~~删除。~~后文'), /<del>删除。<\/del>/);
assert.match(render('### 标题\n\n- 列表项\n- **重点。**后文'), /<h3[^>]*>标题<\/h3>/);
assert.match(render('### 标题\n\n- 列表项\n- **重点。**后文'), /<strong>重点。<\/strong>&#8203;后文/);
assert.match(render('`**代码。**后文`'), /<code>\*\*代码。\*\*后文<\/code>/);
assert.doesNotMatch(context.normalizeManagerCjkEmphasis('`**代码。**后文`'), /&#8203;/);
assert.equal(context.normalizeManagerCjkEmphasis('<span data-label="**bold.**中文">**粗体。**中文</span>'), '<span data-label="**bold.**中文">**粗体。**&#8203;中文</span>');
assert.match(render('```md\n**代码。**后文\n```'), /<code[^>]*>\*\*代码。\*\*后文/);
assert.doesNotMatch(context.normalizeManagerCjkEmphasis('```md\n**代码。**后文\n```'), /&#8203;/);

const rendererSections = managerScripts.split('function renderManagerMarkdownWithLineNumbers(');
assert.equal(rendererSections.length, 2, 'the line-number renderer remains a single active function');
assert.match(rendererSections[1], /const markdown=normalizeManagerCjkEmphasis\(text\)[\s\S]*?marked\.parse\(markdown/);
assert.match(managerScripts, /const markdown=normalizeManagerCjkEmphasis\(text\)[\s\S]*?marked\.parse\(markdown/);

const markdownHeadings=[{textContent:'重复 标题'},{textContent:'重复 标题'}];
let sanitizedMarkdown='';
const markdownRuntime={
  window:{
    marked:{Renderer:class{},parse:(text,options)=>`<h1>${text}</h1>${options.renderer.code('<script>alert(1)</script>\nsecond','<img>')}`},
    DOMPurify:{sanitize:html=>{sanitizedMarkdown=html;return html;}}
  },
  document:{createElement:tag=>{
    if(tag==='template')return{content:{querySelectorAll:()=>[]},set innerHTML(value){this._html=value;},get innerHTML(){return this._html;}};
    return{querySelectorAll:()=>markdownHeadings,set innerHTML(value){this._html=value;},get innerHTML(){return this._html;}};
  }},
  escapeHtml:value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]))
};
vm.createContext(markdownRuntime);
vm.runInContext(markdownScript,markdownRuntime);
const functionLine=name=>{
  const start=managerScripts.indexOf(`function ${name}(`);
  const end=managerScripts.indexOf('\n',start);
  assert.ok(start>=0&&end>start,`${name} is present in the concatenated Manager scripts`);
  return managerScripts.slice(start,end);
};
vm.runInContext(`${functionLine('managerMarkdownSlug')}\n${functionLine('renderManagerMarkdownWithLineNumbers')}`,markdownRuntime);
const numberedMarkdown=markdownRuntime.renderManagerMarkdownWithLineNumbers('输入 Markdown');
assert.match(numberedMarkdown,/class="manager-code-number">1<\/span>/);
assert.match(numberedMarkdown,/class="manager-code-number">2<\/span>/);
assert.match(numberedMarkdown,/&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
assert.doesNotMatch(numberedMarkdown,/<script>alert/);
assert.match(numberedMarkdown,/class="language-&lt;img&gt;"/);
assert.equal(sanitizedMarkdown,numberedMarkdown);
assert.equal(markdownHeadings[0].id,'重复-标题');
assert.equal(markdownHeadings[1].id,'重复-标题-2');
markdownRuntime.window.marked=null;
assert.equal(markdownRuntime.renderManagerMarkdownWithLineNumbers('plain <tag>\nnext'),'plain &lt;tag&gt;<br>next');
assert.equal(markdownRuntime.renderManagerMarkdownWithLineNumbers('   '),'');

console.log('Manager Markdown CJK emphasis regression tests passed');
