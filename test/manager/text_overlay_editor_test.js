const assert = require('node:assert/strict');
const fs = require('node:fs');

const project = {
  databaseWorkbench: fs.readFileSync('static/manager/database-workbench/database-workbench.js', 'utf8'),
  databaseWorkbenchCss: fs.readFileSync('static/manager/database-workbench/database-workbench.css', 'utf8'),
  databaseWorkbenchAppearance: fs.readFileSync('static/manager/database-workbench/workbench-appearance.css', 'utf8'),
  workflow: fs.readFileSync('static/manager/workflow/workflow.js', 'utf8'),
  workflowCss: fs.readFileSync('static/manager/workflow/workflow.css', 'utf8'),
  commonTools: fs.readFileSync('static/manager/common-tools/common-tools.js', 'utf8'),
  commonToolsTemplate: fs.readFileSync('templates/manager/common-tools.html', 'utf8'),
  dataDistributionTemplate: fs.readFileSync('templates/manager/data-distribution.html', 'utf8'),
  commonToolsCss: fs.readFileSync('static/manager/common-tools/common-tools.css', 'utf8'),
  managerIndex: fs.readFileSync('templates/manager/index.html', 'utf8'),
  syntaxCss: fs.readFileSync('static/manager/shared/manager-syntax.css', 'utf8'),
};

assert.match(project.databaseWorkbench, /editorBody\.classList\.add\('dbw-editor-live-text'\)/);
assert.match(project.databaseWorkbench, /editorBody\.classList\.remove\('dbw-editor-live-text'\)/);
assert.match(project.databaseWorkbench, /\$\('#dbwDdlEditor'\)\.addEventListener\('input', paintDdlEditor\)/);
assert.doesNotMatch(project.databaseWorkbench, /manager(?:Bind|Sync)TextOverlay/);
assert.match(project.databaseWorkbenchCss, /\.dbw-editor-highlight \[class\^="syntax-token-"\] \{ font-weight: inherit; font-style: inherit; \}/);
assert.match(project.databaseWorkbenchCss, /\.dbw-ddl-editor-highlight \[class\^="syntax-token-"\] \{ font-weight: inherit; font-style: inherit; \}/);
assert.doesNotMatch(project.databaseWorkbenchAppearance, /dbw-ddl-editor-live-text/);

assert.match(project.workflow, /textarea\.addEventListener\('input', sync\)/);
assert.doesNotMatch(project.workflow, /manager(?:Bind|Sync)TextOverlay/);
assert.doesNotMatch(project.workflowCss, /is-live-text/);
assert.match(project.workflowCss, /\.workflow-code-view \[class\^="tok-"\] \{ font-weight: inherit; font-style: inherit; \}/);
assert.match(project.workflowCss, /font-feature-settings: "liga" 0/);
assert.match(project.syntaxCss, /\.syntax-token-keyword \{ color: #1d4ed8; font-weight: 650; \}/);

assert.match(project.commonTools, /editor\.body\.classList\.add\('is-live-editing'\)/);
assert.match(project.commonTools, /editor\.body\.classList\.remove\('is-live-editing'\)/);
assert.doesNotMatch(project.commonTools, /manager(?:Bind|Sync)TextOverlay/);
assert.match(project.commonToolsCss, /\.common-tools-editor-highlight \[class\*="common-tools-token-"\], \.common-tools-diff-editor pre \[class\*="common-tools-token-"\] \{ font-weight: inherit; font-style: inherit; \}/);
assert.match(project.commonToolsCss, /\.common-tools-editor-gutter \{[^}]*position: absolute;[^}]*bottom: 0;[^}]*width: 42px;/, 'line-number gutters must not expand the grid track and must stay within the editor viewport');
assert.match(project.commonToolsCss, /is-live-editing textarea \{ color: var\(--text\) !important; background: transparent !important;/);
assert.equal((project.commonToolsTemplate.match(/data-common-tool-tab=/g) || []).length, 4, 'all four common-tools tabs must remain covered');
for (const id of [
  'commonToolsAesInput', 'commonToolsAesOutput', 'commonToolsJsonInput', 'commonToolsJsonOutput',
  'commonToolsCompareLeft', 'commonToolsCompareRight', 'commonToolsPythonCode', 'commonToolsPythonInput',
]) assert.match(project.commonToolsTemplate, new RegExp(`id="${id}"`));
assert.match(project.commonTools, /enhanceAutoEditor\('commonToolsAesInput'\)/);
assert.match(project.commonTools, /enhanceAutoEditor\('commonToolsAesOutput'\)/);
assert.match(project.dataDistributionTemplate, /<textarea id="commonToolsSql"/);
assert.match(project.dataDistributionTemplate, /data-language="sql" data-editor="sql"/);
assert.match(project.managerIndex, /shared\/manager-syntax\.css/);
assert.doesNotMatch(project.managerIndex, /shared\/text-overlay-editor\.js/);

console.log('PASS layered SQL, Python, Common Tools and compare editors retain syntax colors with aligned text metrics');
