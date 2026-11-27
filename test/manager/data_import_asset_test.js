const assert = require('node:assert/strict');
const fs = require('node:fs');

const source = fs.readFileSync('static/manager/data-management/import.js', 'utf8');
const template = fs.readFileSync('templates/manager/data-import.html', 'utf8');
assert.match(source, /dataImportFile/);
assert.match(source, /selectedFile\.size<=50\*1024\*1024/);
assert.match(source, /data-import\/preview/);
assert.match(source, /data-import\/run/);
assert.match(source, /missing_primary_keys/);
assert.match(source, /showManagerPermissionToast/);
assert.match(template, /<div id="dataImportCreateFields" class="full">[\s\S]*?<span>是否新建表<\/span>[\s\S]*?<input id="dataImportCreateTable" type="checkbox">/);
assert.ok(template.indexOf('dataImportDeleteBeforeWrite') < template.indexOf('dataImportCreateTable'));
assert.ok(template.indexOf('dataImportCreateTable') < template.indexOf('dataImportDeleteWhere'));
assert.doesNotMatch(source, /dataImportCreateFields[^;]*classList\.(?:add|toggle)\('hidden'/);
console.log('PASS data import asset retains upload, validation, and permission paths');
