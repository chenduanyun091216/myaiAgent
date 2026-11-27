const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/files/file-manager.js', 'utf8');
const fileTemplate = fs.readFileSync('templates/manager/files.html', 'utf8');
const fileStyles = fs.readFileSync('static/manager/files/file-manager.css', 'utf8');
const helper = source.match(/async function copyFileLinkToClipboard\(value\)\{[^\n]+\}/)?.[0];
assert.ok(helper, 'file manager link copy helper should be present');
assert.match(fileTemplate, /id="filePrevPage"[^>]*><svg[^>]*><path d="m10 3-5 5 5 5"/);
assert.match(fileTemplate, /id="fileNextPage"[^>]*><svg[^>]*><path d="m6 3 5 5-5 5"/);
assert.match(source, /class="small-btn secondary file-row-action-btn" data-copy-file=/);
assert.match(source, /data-delete-file=.*?<\/svg>删除文件<\/button>/);
assert.match(fileStyles, /\.file-row-action-btn \{[^}]*width:72px; min-width:72px;/);

async function runCopy(copyManagerText, document, value) {
  const context = { copyManagerText, document };
  const copy = vm.runInNewContext(`(${helper})`, context);
  await copy(value);
}

async function main() {
  let copied = '';
  await runCopy(async value => { copied = value; }, {}, 'https://example.test/file/456');
  assert.equal(copied, 'https://example.test/file/456');
  await assert.rejects(runCopy(async () => { throw new Error('copy failed'); }, {}, 'http://example.test/file/000'), /copy failed/);
}

main().then(() => console.log('PASS file manager copy delegates to shared helper')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
