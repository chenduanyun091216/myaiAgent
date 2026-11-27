const assert = require('node:assert/strict');
const fs = require('node:fs');

const template = fs.readFileSync('templates/manager/files.html', 'utf8');
const script = fs.readFileSync('static/manager/files/file-manager.js', 'utf8');
const styles = fs.readFileSync('static/manager/files/file-manager.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');

assert.match(template, /<div class="stat-label">创建用户<\/div><div class="stat-value"><span id="fileCreatorCount">0<\/span><small>人<\/small><\/div>/);
assert.match(script, /fileCreatorCount'\)\.textContent = Number\(result\.creator_count \|\| 0\)\.toLocaleString\(\)/);
assert.match(script, /updateFilterOptionCounts\(result\.filter_counts\)/);
assert.match(script, /counts\?\.sources/);
assert.match(script, /counts\?\.types/);
assert.match(script, /counts\?\.creators/);
assert.match(script, /renderCreatorOptions\(result\.filter_counts\?\.creators\)/);
assert.match(script, /filter\.innerHTML = '<option value="">全部创建者<\/option>' \+ creators\.map/);
assert.doesNotMatch(script, /managerDisplayUsers\.map\(user => `<option value="\$\{escapeHtml\(user\.username\)\}/);
assert.match(template, /id="fileCreateGroupBtn"[^>]*><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7\.5/);
assert.match(styles, /\.file-manager-stats\s*\{[^}]*grid-template-columns:\s*repeat\(6,/);
assert.match(styles, /#view-files #fileCreatorCount \+ small[^}]*font-size:\s*12px/);
assert.match(index, /files\/file-manager\.css\?v=[^"\']+/);
assert.match(index, /files\/file-manager\.js\?v=[^"']+/);

console.log('PASS file manager creator metric markup, rendering and assets');
