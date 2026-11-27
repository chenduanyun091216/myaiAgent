const assert = require('node:assert/strict');
const fs = require('node:fs');

const templateStyles = fs.readFileSync('templates/manager/styles.html', 'utf8');
const page = fs.readFileSync('templates/manager/index.html', 'utf8');
const styles = fs.readFileSync('static/manager/app-config/cards.css', 'utf8');

assert.match(templateStyles, /\.template-grid \{ display:grid; grid-template-columns:repeat\(auto-fit,minmax\(260px,1fr\)\);/);
assert.match(styles, /width: 100%;[\s\S]*margin-inline: 0/);
assert.match(styles, /#shell #view-app-config:not\(:has\(#view-runtime-logs\.active\)\) > \.view-scroll > \.app-config-grid \{[^}]*padding-top: 4px;[^}]*transform: translateY\(-4px\);[^}]*\}/);
assert.doesNotMatch(styles, /#shell #view-app-config \.app-config-card:hover \{\s*transform: none;\s*\}/);
assert.doesNotMatch(styles, /max-width: 1319px/);
assert.doesNotMatch(styles, /\.app-config-category-heading:first-child/, 'category alignment does not depend on DOM position');
assert.match(styles, /\.app-config-card-grid > \[hidden\] \{\s*display: none !important;\s*\}/, 'category headings and cards must stay hidden despite their display rules');
assert.match(styles, /#shell #view-app-config \.app-config-card:has\(#appManagerChatTokensPerSecond\) \.manager-chat-fields \{\s*gap: 4px;\s*\}/);
assert.match(styles, /\.app-config-card button \{[\s\S]*height: 28px;[\s\S]*padding: 4px 8px;[\s\S]*font-size: 11px/);
assert.match(styles, /\.app-config-card button\.scope-remove \{[\s\S]*width: 24px;[\s\S]*height: 24px/);
assert.match(styles, /\.app-config-card \.secret-field button \{[\s\S]*width: 28px;[\s\S]*height: 28px/);
assert.match(styles, /\.app-config-card button\.rag-collection-remove \{[\s\S]*width: 14px;[\s\S]*height: 14px/);
assert.match(styles, /\.app-config-card button\.rag-collection-remove \{[\s\S]*display: grid;[\s\S]*place-items: center;[\s\S]*line-height: 1;/);
assert.match(styles, /#shell #view-app-config \.app-config-card button\.rag-collection-remove svg \{[^}]*width: 10px;[^}]*height: 10px;[^}]*stroke-linecap: round;/);
assert.match(styles, /\.app-config-card h3 \{[\s\S]*white-space: nowrap/);
assert.match(styles, /\.app-config-title-label \{[\s\S]*overflow: hidden;[\s\S]*text-overflow: ellipsis;[\s\S]*white-space: nowrap;[\s\S]*overflow-wrap: normal/);
assert.match(styles, /\.app-config-card \.app-config-restore \{[\s\S]*height: 24px;[\s\S]*font-size: 11px/);
assert.match(styles, /\.app-system-prompt \{[\s\S]*height: 88px;[\s\S]*min-height: 88px/);
assert.match(styles, /\.import-batch-card \.app-config-fields > div \{[\s\S]*grid-template-columns: minmax\(0, 1fr\) 72px/);


assert.match(page, /manager\/app-config\/cards\.css\?v=[^"]*group-layout-01/);
assert.match(styles, /\.app-config-card-grid \{[^}]*grid-template-columns: repeat\(auto-fill, minmax\(min\(100%, max\(210px, calc\(\(100% - 4 \* var\(--app-config-grid-gap\)\) \/ 5\)\)\), 1fr\)\)/, 'the grid fills its width with up to five responsive columns');
assert.doesNotMatch(styles, /\.app-config-card:last-child:nth-child\(odd\)/);
const appConfig = fs.readFileSync('static/manager/app-config.js', 'utf8');
assert.match(appConfig, /<label for="appManagerChatSqlMode">查询引擎<\/label><select id="appManagerChatSqlMode">/);
assert.match(styles, /\.manager-chat-fields > div:has\(> #appManagerChatSqlMode\) \{[^}]*flex-wrap: wrap;/);
const embedApps = fs.readFileSync('static/manager/app-config/embed-apps.js', 'utf8');
assert.match(embedApps, /grid\.append\(card\)/);
assert.match(embedApps, /card\.innerHTML = `[^`]*<code class="embed-app-url">http:\/\/ip:port\/jxai\/chat-embed\/110017\?namecode=001023&amp;theam=ocean&amp;bda-req-spell=凭据<\/code>/);
assert.doesNotMatch(embedApps, /dialog\.innerHTML = `[^`]*embed-app-url/);
assert.match(embedApps, /dialog\.showModal\(\)/);
assert.match(embedApps, /<select name="default_chat_mode">/);
assert.match(embedApps, /dialog\.setAttribute\('data-manager-select-dialog', ''\)/,
  'the shared dropdown must open above the modal backdrop');
assert.match(embedApps, /<textarea name="sql_table_scope"/);
assert.doesNotMatch(embedApps, /resources\.tables|data\.tables/);
assert.match(embedApps, /initManagerScopeEditor\(editor,/);
assert.match(embedApps, /method: 'DELETE'/);
assert.match(fs.readFileSync('static/manager/app-config/embed-apps.css', 'utf8'), /width: min\(460px, 100vw\)/);
console.log('PASS responsive application configuration card layout');
