const assert = require('node:assert/strict');
const fs = require('node:fs');

const scripts = require('./manager_core_source')();
const scriptTags = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const managerPage = fs.readFileSync('templates/manager/index.html', 'utf8');
const styles = fs.readFileSync('templates/manager/styles.html', 'utf8');
const enterpriseStyles = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const navigationController = fs.readFileSync('static/manager/navigation-controller.js', 'utf8');
const appConfigSecurity = fs.readFileSync('static/manager/app-config-security.js', 'utf8');
const appConfigCategories = fs.readFileSync('static/manager/app-config/categories.js', 'utf8');
const queryPrompts = fs.readFileSync('static/manager/app-config/query-prompts.js', 'utf8');
const agentStudioConfig = fs.readFileSync('static/manager/app-config/agent-studio.js', 'utf8');
const appConfigPromptStyles = fs.readFileSync('static/manager/app-config/query-prompts.css', 'utf8');

assert.ok(scriptTags.indexOf('manager-core.js') < scriptTags.indexOf('manager/app-config.js'), 'application configuration page loads after shared controller globals');
assert.ok(managerPage.indexOf('app-config-security.js') < managerPage.indexOf('app-config/categories.js'), 'cards are categorized after all configuration cards are created');
assert.match(appConfigCategories, /grid\.replaceChildren\(content\)/, 'categorization keeps each configuration card in the existing grid');
assert.match(appConfigCategories, /appendCategory\(\{ id: 'other', title: '其他配置' \}, ungroupedCards\)/, 'new cards remain visible until assigned to a category');
assert.match(appConfigCategories, /tab\.dataset\.managerAppConfigTab = 'true'/, 'every category tab uses application-config permissions');
assert.match(appConfigCategories, /label\.textContent = '系统配置'/, 'the configuration cards share one tab');
assert.match(appConfigCategories, /window\.selectSystemManagementTab\('app-config'\)/, 'system configuration is selected by default');
assert.match(appConfigCategories, /content\.append\(heading, \.\.\.cards\)/, 'cards from all categories share the same grid');
const cardStyles = fs.readFileSync('static/manager/app-config/cards.css', 'utf8');
assert.match(cardStyles, /\.app-config-card-grid \{[^}]*grid-auto-rows: 224px;/, 'every row uses the original compact height');
assert.match(cardStyles, /#shell #view-app-config \.app-config-card \{[^}]*overflow: auto;/, 'overflowing controls remain accessible inside the card');
assert.match(appConfigCategories, /grid\.dataset\.categoriesApplied = 'true'/, 'categorization runs once');
const categoryDefinitions = appConfigCategories.match(/const categories = (\[[\s\S]*?\n  \]);/);
assert.ok(categoryDefinitions, 'configuration categories are declared in one inspectable list');
const categories = new Function(`return ${categoryDefinitions[1]}`)();
assert.deepEqual(categories.map(category => category.title), ['对话与检索', '模型参数', '提示词配置', '文档导入', '接口与集成', '安全与隐私']);
const categorizedCards = categories.flatMap(category => category.cards);
assert.equal(categorizedCards.length, 17, 'all 17 application configuration cards are assigned');
assert.equal(new Set(categorizedCards).size, 17, 'each card appears in exactly one category');
assert.ok(categories.find(category => category.title === '对话与检索').cards.includes('群聊 A宝设置'));
assert.deepEqual(categories.find(category => category.title === '模型参数').cards, ['模型参数'], 'model parameters stay in their own category');
assert.ok(categories.every(category => typeof category.icon === 'string' && category.icon.length > 0), 'every category tab has an icon');
assert.match(scriptTags, /manager\/app-config\.js\?v=[^"]*-rag-remove-svg-center-01/);
assert.match(scripts, /const appConfigIconPaths=\{/);
for (const title of [
  '数据库表策略', '向量collection策略', '接口安全', '系统提示词',
  '模型参数', 'CORS跨域访问', '接口转发', 'RAG重排序', '智能对话',
  '查询检索提示词', 'SQLAI提示词', 'A宝提示词',
  '隐私保护', '第三方接口安全策略', '文档导入配置',
]) {
  assert.match(scripts, new RegExp(`['"]${title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}['"]:`), `${title} has a dedicated icon mapping`);
}
assert.match(scripts, /decorateManagerAppConfigIcons=\(\)=>/);
assert.match(scripts, /^ensureManagerChatOutputConfig\(\);$/m, 'the chat card exists before categories are built, even before login');
assert.match(appConfigCategories, /grid\.replaceChildren\(content\);\s*addManagerConfigRestoreButtons\(\);\s*decorateManagerAppConfigIcons\(\);/);
assert.doesNotMatch(scripts, /appConfigObserver\.observe\(appView,\{childList:true,subtree:true\}\)/, 'editing a control must not rescan every config card');
assert.match(scripts, /appConfigIconPaths\[name\]\|\|/);
assert.match(scripts, /title\.replaceChildren\(icon,label\)/);
assert.match(scripts, /importBatchCard\.innerHTML='<h3>文档导入配置<\/h3>/);
assert.match(scripts, /\/jxai\/apijson\/chromadb\/collections/);
assert.match(scripts, /rag-collection-menu/);
assert.match(scripts, /trigger\.onclick=async\(\)=>/);
assert.match(scripts, /checkbox\.checked=selected\.includes\(item\.name\)/);
assert.match(scripts, /rag-collection-chip/);
assert.match(scripts, /chip\.append\(document\.createTextNode\(name\)\)/);
assert.match(scripts, /remove\.className="rag-collection-remove"/);
assert.match(scripts, /remove\.innerHTML='<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3\.5 3\.5l5 5m0-5-5 5"\/><\/svg>'/);
assert.match(scripts, /selectedValues\(\)\.filter\(value=>value!==name\)/);
assert.match(scripts, /availableCollections=\(data\.collections\|\|\[\]\)[\s\S]*?if\(!embedded\)managerAvailableRagCollections=availableCollections/);
assert.doesNotMatch(scripts, /addButton\.disabled=managerAvailableRagCollections/);
assert.match(enterpriseStyles, /\.rag-collection-menu \{ position: fixed;/);
assert.match(scripts, /rag-collection-trigger">＋ 选择collection/);
assert.match(scripts, /#shell \.small-btn:not\(\.rag-collection-trigger\)/);
assert.doesNotMatch(enterpriseStyles, /\.rag-collection-trigger::after/);
assert.match(styles, /\.app-config-card h3 \{ display:flex; min-width:0; align-items:center; gap:8px; overflow:hidden; padding-right:92px; white-space:nowrap; \}/);
assert.match(styles, /\.app-config-title-label \{ flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; \}/);
assert.match(enterpriseStyles, /\.rag-collection-picker \{[^}]*margin-top: auto;/);
assert.match(enterpriseStyles, /\.rag-collection-chip \{[^}]*border-radius: 999px;[^}]*background:/);
assert.match(enterpriseStyles, /\.rag-collection-chip:hover \.rag-collection-remove, \.rag-collection-chip:focus-within \.rag-collection-remove/);
assert.match(enterpriseStyles, /\.scope-rows\[hidden\] \{ display: none; \}/);
assert.match(enterpriseStyles, /\.proxy-route-editor \.proxy-route-add \{ margin-top: auto; align-self: flex-start; \}/);
assert.match(enterpriseStyles, /\.bda-route-editor \.bda-route-add \{ margin-top: auto; align-self: flex-start; \}/);
assert.match(enterpriseStyles, /\.bda-route-rows \{[^}]*height: calc\(3 \* 32px \+ 2 \* 8px\);[^}]*overflow-y: auto;/);
assert.match(enterpriseStyles, /\.proxy-route-rows \{[^}]*height: calc\(3 \* var\(--proxy-route-row-height, 32px\) \+ 2 \* 8px\);[^}]*overflow-y: auto;/);
assert.match(scripts, /\.proxy-route-rows\{display:grid;height:calc\(3 \* var\(--proxy-route-row-height, 32px\) \+ 2 \* 8px\);align-content:start;/);
assert.match(scripts, /\.proxy-route-rows\{--proxy-route-row-height:72px\}/);
assert.match(appConfigSecurity, /const systemRoutes = new Set\(/);
for (const systemRoute of [
  'POST /jxai/apijson/agents/{agent_id}/run',
  '* /jxai/apijson/workflows/{workflow_id}/run',
  '* /jxai/apijson/sql2api/*',
]) assert.ok(appConfigSecurity.includes(systemRoute), `${systemRoute} is hidden as a system policy`);
assert.match(appConfigSecurity, /const visibleRoutes = \(Array\.isArray\(routes\) \? routes : \[\]\)\.filter\(route => !isSystemRoute\(route\)\)/);
assert.match(styles, /\.app-config-title-icon svg \{ width:17px; height:17px; fill:none; stroke:currentColor;/);
assert.match(styles, /\.import-batch-card \.app-config-fields > div \{ display:grid; grid-template-columns:max-content minmax\(90px,130px\); grid-template-rows:34px;/);
assert.match(enterpriseStyles, /\.system-management-tabs button\[aria-selected="true"\] \{ color: #d93036;/);
assert.doesNotMatch(enterpriseStyles, /system-management-logs-tab/, 'runtime logs no longer has a specialized tab style');
assert.doesNotMatch(enterpriseStyles, /button\.system-management-logs-tab/, 'runtime logs uses the shared category-tab styles');
assert.match(enterpriseStyles, /\.system-management-tabs button\[aria-selected="true"\] \{ color: #d93036; font-weight: 700; \}/, 'runtime logs selected state uses the shared red category style');
assert.match(enterpriseStyles, /\.system-management-tab-indicator \{[^}]*background: #d93036;/, 'runtime logs keeps the shared category underline');
assert.match(managerPage, /manager-enterprise\.css\?v=[^"]*-system-tabs-logs-05-themed-selected-01/, 'the themed runtime-log selection bypasses the cached stylesheet');
assert.match(managerPage, /app-config\/categories\.js\?v=[^"]*-categories-03-icons-01/, 'the category icons bypass the cached script');
assert.match(managerPage, /app-config\/cards\.css\?v=[^"]*-uniform-224px-01/, 'the compact card stylesheet bypasses the cache');
assert.match(enterpriseStyles, /\.system-management-tabs \{[^}]*overflow-x: auto;[^}]*scrollbar-width: none/);
assert.match(enterpriseStyles, /\.system-management-tab-indicator \{[^}]*transition: transform \.26s/);
assert.match(enterpriseStyles, /#shell #view-runtime-logs \.view-title \{ display: none; \}/);
assert.match(enterpriseStyles, /\.system-management-tab-bar \{ display: flex; align-items: center;/);
assert.match(enterpriseStyles, /\.system-management-tabs button svg \{ width: 15px; height: 15px;/);
assert.match(enterpriseStyles, /\.system-management-actions > \.view-actions \{ display: flex;/);
assert.match(enterpriseStyles, /#shell #view-app-config \.page-workspace-header \{ grid-template-rows: 59px; padding-bottom: 8px; \}/);
assert.match(enterpriseStyles, /\.system-management-tab-bar \{[^}]*margin-bottom: 14px;/);
assert.match(navigationController, /name==='app-config'\|\|name==='runtime-logs'\?'系统管理'/);
const closeQueryPrompts = queryPrompts.slice(queryPrompts.indexOf('const closeQueryPrompts='), queryPrompts.indexOf('const openQueryPrompts='));
assert.ok(closeQueryPrompts.indexOf('queryPromptsConfirmDialog.showModal()') < closeQueryPrompts.lastIndexOf('closePromptConfigDialog(queryPromptsDialog)'), 'confirmation appears above the drawer before it closes');
assert.match(closeQueryPrompts, /if\(!discard\)return;/, 'canceling confirmation keeps the drawer open');
assert.match(queryPrompts, /\[\.\.\.queryPromptsTextarea\.value\]\.length/, 'prompt character count handles Unicode code points');
assert.match(queryPrompts, /query-prompts-character-count/, 'active prompt title displays its character count');
assert.match(queryPrompts, /query_retrieval_prompt_defaults_en/);
assert.match(queryPrompts, /恢复默认中文提示词/);
assert.match(queryPrompts, /恢复默认英文提示词/);
assert.match(appConfigPromptStyles, /query-prompts-restore-actions \.small-btn \{ flex: none; min-height: 24px; height: 24px;/, 'restore buttons stay compact in both prompt editors');
assert.match(queryPrompts, /queryPromptsTextarea\.addEventListener\('input',[^\n]*updateQueryPromptCharacterCount\(\)/, 'prompt character count updates while editing');
assert.ok(agentStudioConfig.indexOf('class="small-btn agent-studio-prompt-open"') < agentStudioConfig.indexOf('<div class="agent-studio-config-engine">'), 'agent studio prompt button appears above the default engine');
assert.match(appConfigPromptStyles, /\.query-retrieval-prompts-card \.query-prompts-open, \.agent-studio-config-card \.agent-studio-prompt-open, \.ai-sql-config-card \.ai-sql-prompt-open, \.abao-prompt-config-card \.abao-prompt-open \{ align-self: flex-start; \}/, 'prompt buttons use the same natural width');
assert.match(appConfigPromptStyles, /\.agent-studio-config-card \.agent-studio-config-engine \{ display: grid; grid-template-columns: minmax\(0, 1fr\); gap: 6px;/, 'default engine label and select use separate rows');
assert.match(appConfigPromptStyles, /\.agent-studio-config-card \.agent-studio-config-engine select \{ width: 100%; \}/, 'default engine dropdown fills the row and aligns with the prompt button');

console.log('PASS application configuration card icon contracts');
