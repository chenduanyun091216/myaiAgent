const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Node {
  constructor(tag) { this.tagName = tag; this.children = []; this.textContent = ''; }
  replaceChildren() { this.children = []; }
  append(...children) { this.children.push(...children); }
  prepend(child) { this.children.unshift(child); }
  querySelectorAll() { return []; }
}
const context = {document: {createElement: tag => new Node(tag), getElementById: () => null}, window: {}};
vm.runInNewContext(fs.readFileSync('static/manager/shared/file-preview-content.js', 'utf8'), context);
const container = new Node('div');
const text = node => node.textContent + node.children.map(text).join('');
context.window.ManagerFileContent.renderPreview(container, {kind:'text', language:'plaintext', text:'<script>raw</script>', notice:'WPS'});
assert.equal(text(container), '<script>raw</script>');
assert.equal(container.children[0].tagName, 'pre');
context.window.ManagerFileContent.renderPreview(container, {kind:'office', sections:[{title:'旧缓存工作表', blocks:[{type:'table',rows:[['姓名','','金额'],['测试','','42']]},{type:'paragraph',text:'缓存文字'}]}], truncated:true});
assert.ok(text(container).includes('姓名 |  | 金额'));
assert.ok(text(container).includes('缓存文字'));
assert.ok(text(container).includes('预览已截取'));
assert.equal(container.children[1].tagName, 'pre');
console.log('Office content: plaintext, literal HTML, truncation and legacy cache compatibility passed');
let parsed = 0, highlighted = 0;
context.window.marked = {parse: value => {parsed++; return value;}};
context.window.DOMPurify = {sanitize: value => value};
context.window.managerSyntaxHighlight = value => {highlighted++; return value;};
context.window.ManagerFileContent.render(container, '# small Markdown', 'markdown');
context.window.ManagerFileContent.render(container, 'print(1)', 'python');
assert.equal(parsed, 1, 'small Markdown retains rich rendering');
assert.equal(highlighted, 1, 'small code retains highlighting');
context.window.marked = {parse: () => {throw new Error('large Markdown must render as plaintext');}};
context.window.DOMPurify = {sanitize: () => {throw new Error('large Markdown must skip rich rendering');}};
context.window.managerSyntaxHighlight = () => {throw new Error('large code must skip highlighting');};
for (const language of ['markdown', 'python', 'plaintext']) {
  context.window.ManagerFileContent.render(container, 'x'.repeat(300000), language);
  assert.ok(text(container).includes('预览已截取'));
  assert.ok(text(container).length < 201000);
}
context.window.ManagerFileContent.render(container, 'row\n'.repeat(50000), 'plaintext');
assert.ok(text(container).split('\n').length <= 2001);
context.window.ManagerFileContent.renderPreview(container, {kind:'office', sections:[{title:'cached',blocks:[{type:'table',rows:Array.from({length:500},()=>Array(100).fill('x'.repeat(4000)))}]}]});
assert.ok(text(container).length < 201000, 'old structured caches are bounded before flattening');
assert.ok(text(container).includes('预览已截取'));
