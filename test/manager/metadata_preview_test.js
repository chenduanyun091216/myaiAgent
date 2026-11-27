const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/vector/documents-ui.js', 'utf8')
  .split('\n').find(line => line.startsWith('function fitMetadataToDocument()'));
let height = 0;
const metadata = { style: {} };
const row = { querySelector: selector => selector === '.document-preview'
  ? { getBoundingClientRect: () => ({ height }) } : metadata };
const context = { requestAnimationFrame: callback => callback(),
  document: { querySelectorAll: () => [row] } };
vm.createContext(context);
vm.runInContext(source, context);
const fit = () => vm.runInContext('fitMetadataToDocument()', context);

fit();
assert.equal(metadata.style.maxHeight, undefined, 'hidden view keeps the CSS fallback');
for (const [measured, expected] of [[18, '72px'], [150, '150px'], [500, '180px']]) {
  height = measured;
  fit();
  assert.equal(metadata.style.maxHeight, expected);
}
height = 0;
fit();
assert.equal(metadata.style.maxHeight, '180px', 'hiding the view does not collapse a measured preview');
console.log('PASS metadata preview hidden-view handling and readable bounded heights');
