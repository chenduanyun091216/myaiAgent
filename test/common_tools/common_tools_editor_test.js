const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/common-tools/common-tools.js', 'utf8')
  .replace('  function highlightCode(source, language) {', '  globalThis.highlightCode = function highlightCode(source, language) {')
  .replace('  function sqlForExecution(textarea) {', '  globalThis.sqlForExecution = function sqlForExecution(textarea) {');
const styles = fs.readFileSync('static/manager/common-tools/common-tools.css', 'utf8');
const template = fs.readFileSync('templates/manager/common-tools.html', 'utf8');
assert.match(styles, /#shell \.common-tools-editor-highlight code \{[^}]*font: inherit !important;/,
  '高亮文字必须继承文本层字体，并覆盖全局 #shell code 字体，避免全选末尾错位');
const syntaxSandbox = {window: {}};
vm.createContext(syntaxSandbox);
vm.runInContext(fs.readFileSync('static/manager/shared/syntax-highlight.js', 'utf8'), syntaxSandbox);
const sqlRunListeners = {};
const sqlRunButton = {addEventListener(type, listener) { sqlRunListeners[type] = listener; }};
const sandbox = {
  console,
  window: syntaxSandbox.window,
  document: {
    getElementById: id => (id === 'commonToolsRunSql' ? sqlRunButton : null),
    querySelectorAll: () => [],
  },
  managerSyntaxHighlight: (value, language) => syntaxSandbox.window.managerSyntaxHighlight(value, language),
};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);

assert.match(sandbox.highlightCode('def load(value): # comment', 'python'), /common-tools-token-keyword/);
assert.match(sandbox.highlightCode('SELECT count(*) FROM users -- comment', 'sql'), /common-tools-token-keyword/);
assert.match(sandbox.highlightCode('{"name": "jxai", "ok": true}', 'json'), /common-tools-token-property/);
assert.match(sandbox.highlightCode('const value = 1;', 'javascript'), /common-tools-token-keyword/);
assert.equal(sandbox.window.managerDetectLanguage('{"name": "jxai"}'), 'json');
assert.equal(sandbox.window.managerDetectLanguage('def load(value):\n    return value'), 'python');
assert.equal(sandbox.window.managerDetectLanguage('SELECT count(*) FROM users'), 'sql');
assert.equal(sandbox.window.managerDetectLanguage('ordinary words without code'), 'plaintext');
assert.equal(sandbox.window.managerDetectLanguage('result = len(items)'), 'python');
assert.match(sandbox.window.managerSyntaxHighlightAuto('{"count": 1}'), /syntax-token-property/);
assert.equal(sandbox.window.managerSyntaxHighlightAuto('ordinary words'), 'ordinary words');
assert.match(sandbox.highlightCode('{"foo": 42}', 'auto'), /syntax-token-property/);
assert.match(sandbox.highlightCode('def run():\n    return 1', 'auto'), /syntax-token-keyword/);
assert.match(sandbox.highlightCode('SELECT count(*) FROM users', 'auto'), /syntax-token-keyword/);
assert.equal(sandbox.highlightCode('ordinary words', 'auto'), 'ordinary words');
assert.equal(sandbox.sqlForExecution({ value: 'select 1;\nselect 2;', selectionStart: 10, selectionEnd: 19 }), 'select 2;');
assert.equal(sandbox.sqlForExecution({ value: '  select 1;  ', selectionStart: 0, selectionEnd: 0 }), 'select 1;');
assert.equal(sandbox.sqlForExecution({ value: 'select 1;\nselect 2;', selectionStart: 3, selectionEnd: 3 }), 'select 1;\nselect 2;');
assert.match(source, /database\/format/);
assert.doesNotMatch(source, /protectedParts/);
assert.match(source, /commonToolsJsonCopy/);
assert.match(source, /await copyManagerText\(value\)/);
assert.match(styles, /#view-common-tools \[data-common-tool-panel="json"\] \.common-tools-editor-field \{ display: flex; flex-direction: column; min-height: 0; \}/);
assert.match(styles, /#view-common-tools \[data-common-tool-panel="json"\] \.common-tools-code-editor \{ display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; \}/);
assert.match(styles, /\.common-tools-editor-highlight \[class\*="common-tools-token-"\], \.common-tools-diff-editor pre \[class\*="common-tools-token-"\] \{ font-weight: inherit; font-style: inherit; \}/);
assert.match(template, /common-tools-editor-bar-left"><span>输出JSON<\/span><span class="common-tools-editor-status">只读结果<\/span>/);
assert.match(source, /content_base64/);
assert.match(source, /URL\.createObjectURL\(new Blob/);
assert.match(template, /id="commonToolsJsonCopy"[^>]*>复制<\/button>/);
assert.match(template, /<option value="ecb" selected>AES-ECB（CryptoJS兼容）<\/option>/);
assert.match(template, /id="commonToolsAesKey"[^>]*placeholder="留空使用应用默认密钥"/);
assert.equal(typeof sqlRunListeners.click, 'function', '执行SQL按钮仍需保留点击执行');
assert.equal(typeof sqlRunListeners.mousedown, 'function', '执行SQL按钮需要拦截 mousedown，避免编辑器失焦丢失选中高亮');
let pointerDefaultPrevented = false;
sqlRunListeners.mousedown({preventDefault() { pointerDefaultPrevented = true; }});
assert.equal(pointerDefaultPrevented, true, '点击执行SQL不能把焦点从 SQL 编辑器移走');
console.log('PASS common-tools language-aware highlighting');
