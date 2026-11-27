const assert = require('node:assert/strict');
const fs = require('node:fs');

const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const fileTemplate = fs.readFileSync('templates/manager/files.html', 'utf8');

const creatorCard = fileTemplate.match(/<article class="stat-card file-metric-card">(?:(?!<\/article>)[\s\S])*id="fileCreatorCount"[\s\S]*?<\/article>/)?.[0];
assert.ok(creatorCard, 'file creator metric card should be present');
assert.doesNotMatch(creatorCard, /<svg/);
assert.ok(
  /#shell #view-files \.file-metric-card:nth-child\(5\) \.stat-icon\s*\{\s*background:\s*url\([^)]*tokens\.png/.test(enterpriseCss),
  'the file creator metric must retain its 3D icon without the SVG overlay'
);

console.log('PASS file creator icon stays separate from the dashboard token icon');
