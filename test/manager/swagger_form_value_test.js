const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '../..');
const parseSwaggerFormValue = require(path.join(ROOT, 'static/manager/api-docs/swagger-form-value.js'));

const columns = '["title","actual_score","scorer"]';
const workflowInput = '{"question":"解析附件"}';
const text = '{"note":"保留原文"}';

assert.equal(parseSwaggerFormValue(columns, { type: 'string' }), columns);
assert.equal(parseSwaggerFormValue(workflowInput, { type: 'string' }), workflowInput);
assert.equal(parseSwaggerFormValue(text, { type: ['string', 'null'] }), text);
assert.deepEqual(parseSwaggerFormValue('["one","two"]', { type: 'array', items: { type: 'string' } }), ['one', 'two']);
assert.deepEqual(parseSwaggerFormValue('{"value":1}', { type: 'object' }), { value: 1 });
assert.equal(parseSwaggerFormValue('not-json', { type: 'object' }), 'not-json');

const bundle = fs.readFileSync(path.join(ROOT, 'static/vendor/swagger-ui/swagger-ui-bundle.js'), 'utf8');
const template = fs.readFileSync(path.join(ROOT, 'templates/manager/swagger.html'), 'utf8');
assert.ok(bundle.includes('__jxaiSwaggerFormValue(a[i]'), 'Swagger request builder must use the schema-aware form parser');
assert.ok(template.indexOf('swagger-form-value.js') < template.indexOf('swagger-ui-bundle.js'), 'Form parser must load before Swagger UI');
assert.match(template, /swagger-ui-bundle\.js\?v=5\.32\.0-jxai-form-string/);

process.stdout.write('Swagger form value compatibility checks passed.\n');
