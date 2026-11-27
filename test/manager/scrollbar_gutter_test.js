const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const css = fs.readFileSync('static/manager/shared/manager-scrollbars.css', 'utf8');
const js = fs.readFileSync('static/manager/shared/manager-scrollbars.js', 'utf8');
const main = fs.readFileSync('templates/manager/index.html', 'utf8');
const swagger = fs.readFileSync('templates/manager/swagger.html', 'utf8');
const styles = fs.readFileSync('templates/manager/styles.html', 'utf8');
const design = fs.readFileSync('DESIGN.md', 'utf8');
const agentStudioCss = fs.readFileSync('static/manager/agent-studio/agent-studio.css', 'utf8');

assert.match(css, /scrollbar-gutter:\s*auto\s*!important/,
  'shared styles do not reserve scrollbar width');
assert.doesNotMatch(css, /scrollbar-gutter:\s*stable/i,
  'shared styles do not reintroduce a stable gutter');
assert.match(css, /width:\s*6px\s*!important[\s\S]*height:\s*6px\s*!important/,
  'WebKit scrollbars use a small shared size');
assert.match(css, /\.manager-scrollbar-overlay-thumb[\s\S]*?pointer-events:\s*none[\s\S]*?\.manager-scrollbar-overlay\.is-visible \.manager-scrollbar-overlay-thumb\s*\{\s*pointer-events:\s*auto/s,
  'hidden overlay thumbs do not intercept content clicks');
assert.match(css, /\.manager-scrollbar-overlay\s*\{[^}]*opacity:\s*0\s*;/,
  'overlay bars stay hidden until the scroll area is hovered');
assert.match(css, /\.manager-scrollbar-overlay\.is-visible\s*\{\s*opacity:\s*1;/,
  'hovered overlay bars become fully visible');
assert.match(css, /\.manager-scrollbar-overlay\[aria-controls="dbwResultContent"\]:focus\s*\{\s*outline:\s*none;/,
  'the query result scrollbar track has no focus outline');
assert.match(css, /\.manager-scrollbar-overlay\[aria-controls="dbwResultContent"\]:focus-visible \.manager-scrollbar-overlay-thumb\s*\{[^}]*outline:\s*none;[^}]*background:/,
  'the query result thumb uses color instead of an outline for keyboard focus');
assert.match(css, /\.manager-scrollbar-overlay\[data-scrollbar-context="chat-table"\]:focus\s*\{\s*outline:\s*none;/,
  'the focused chat table scrollbar has no track outline');
assert.match(js, /axis === 'x' && record\.element\.matches\('#managerChatMessages \.chat-table-scroll'\)[\s\S]{0,80}bar\.dataset\.scrollbarContext = 'chat-table'/,
  'the track rule applies only to horizontal scrollbars for tables in Smart Chat messages');
assert.match(css, /\.manager-scrollbars \*:hover\s*\{[^}]*scrollbar-color:/,
  'the shared scrollbar stylesheet retains native scrollbar hover color');
assert.match(css, /\.manager-scrollbars \*:hover::-webkit-scrollbar-thumb/,
  'the shared scrollbar stylesheet retains native WebKit thumb hover color');
assert.doesNotMatch(styles, /#shell:hover,\s*#shell \*:hover\s*\{\s*scrollbar-color:/,
  'Manager styles do not duplicate shared scrollbar hover colors');
assert.doesNotMatch(styles, /#shell:hover\s*::-webkit-scrollbar-thumb,\s*#shell \*:hover::-webkit-scrollbar-thumb/,
  'Manager styles do not duplicate shared WebKit scrollbar hover colors');
assert.match(css, /html\.manager-scrollbar-overlay-mode[\s\S]*?scrollbar-width:\s*none\s*!important/,
  'native bars are hidden when overlay bars are active');
assert.match(css, /\.manager-scrollbar-overlay\[data-axis="vertical"\]\s*\{\s*width:\s*8px;/,
  'vertical overlay bars keep the agreed narrow track');
assert.match(css, /\.manager-scrollbar-overlay\[data-axis="vertical"\] \.manager-scrollbar-overlay-thumb\s*\{\s*left:\s*2px;\s*right:\s*2px;/,
  'vertical overlay thumbs stay small without reserving layout width');
assert.doesNotMatch(js, /hasClassicScrollbars|probe\.offsetWidth/,
  'overlay behavior is not limited to classic native scrollbar platforms');
assert.match(js, /root\.classList\.add\('manager-scrollbar-overlay-mode'\)/,
  'the shared overlay scrollbar is enabled on every platform');
assert.match(js, /function rightPaddingLane\([\s\S]*?innerRight\s*-\s*paddingRight[\s\S]*?scrollportRight/s,
  'the shared script finds a padded card edge aligned with the scrollport');
const laneFunction = js.match(/function rightPaddingLane\([\s\S]*?\n  \}/)[0];
const root = {};
const padded = {parentElement: root, style: {paddingRight: '24px', borderLeftWidth: '0px', overflowX: 'hidden'}, clientWidth: 124, getBoundingClientRect: () => ({left: 0})};
const clipped = {parentElement: padded, style: {paddingRight: '0px', overflowX: 'clip'}};
const laneContext = {root, getComputedStyle: element => element.style};
const rightPaddingLane = vm.runInNewContext(`(${laneFunction})`, laneContext);
assert.equal(rightPaddingLane({parentElement: padded}, 100), 24, 'a directly padded container can host the overlay');
assert.equal(rightPaddingLane({parentElement: clipped}, 100), 0, 'a clipping ancestor prevents using an outside padding lane');
const updateBarFunction = js.match(/function updateBar\([\s\S]*?\n  \}/)[0];
const layer = {};
const modalLayer = {appendChild(item) { item.parentElement = this; }, getBoundingClientRect: () => ({left: 140, top: 90})};
const modal = {appendChild(item) { item.parentElement = this; }};
const layerContext = {
  layer,
  modalLayers: new WeakMap(),
  document: {createElement: () => modalLayer},
  getComputedStyle: () => ({getPropertyValue: () => ''})
};
layerContext.layerFor = vm.runInNewContext(`(${js.match(/function layerFor\([\s\S]*?\n  \}/)[0]})`, layerContext);
const updateBar = vm.runInNewContext(`(${updateBarFunction})`, layerContext);
const bar = {style: {setProperty() {}}, setAttribute() {}, classList: {remove() {}}};
const thumb = {style: {}};
bar.parentElement = layer;
const record = {element: {closest: () => null, scrollWidth: 1000, clientWidth: 400, scrollLeft: 0}, bars: {x: {bar, thumb}}};
updateBar(record, 'x', {left: 0, top: 100}, 0, 0, 400, 300, true, false, {left: 0, top: 100, right: 400, bottom: 400}, 0);
assert.equal(bar.style.clipPath, 'inset(0px 0px 0px 0px)', 'an unclipped horizontal scrollbar stays visible at the bottom of its scrollport');
updateBar(record, 'x', {left: 0, top: 100}, 0, 0, 400, 300, true, false, {left: 0, top: 395, right: 400, bottom: 400}, 0);
assert.equal(bar.style.clipPath, 'inset(3px 0px 0px 0px)', 'only the portion above a clipping boundary is hidden');
record.element.closest = selector => selector === 'dialog:modal' ? modal : null;
updateBar(record, 'x', {left: 160, top: 110}, 0, 0, 400, 300, true, false, {left: 160, top: 110, right: 560, bottom: 410}, 0);
assert.equal(bar.parentElement, modalLayer, 'an open modal hosts its scrollbar above the page overlay');
assert.equal(modalLayer.parentElement, modal);
assert.equal(bar.style.left, '20px', 'modal bars are positioned relative to their overlay layer');
assert.equal(bar.style.top, '312px');
assert.match(css, /dialog > \.manager-scrollbar-overlay-layer\s*\{[^}]*overflow:\s*clip/,
  'clipped nested bars cannot make the outer modal scroll');
assert.match(js, /Math\.max\(0,\s*\(rightLane\s*-\s*barWidth\)\s*\/\s*2\)/,
  'the overlay track is centered in the gap between content and card outline');
assert.match(js, /scrollportRight\s*\+\s*rightLane/,
  'the card padding remains inside the overlay clipping bounds');
assert.match(js, /pointermove[\s\S]*?scrollTop/,
  'overlay scroll thumbs remain draggable');
assert.match(js, /scrollportRight\s*\+\s*rightOffset/,
  'vertical overlay thumbs align with the scroll viewport or padded card lane');
assert.match(js, /element\?\.closest\('\.manager-scrollbar-overlay-layer'\)/,
  'overlay mutations do not trigger repeated rescans');
assert.match(js, /function needsSubtreeScan\(element, name\)[\s\S]*?name === 'class'/,
  'class-driven menu switches queue nested scroll containers');
assert.match(js, /element === document\.body \|\| element === document\.documentElement\) return false/,
  'body and html class changes never trigger a full-document scroll scan');
assert.match(js, /needsSubtreeScan\(element, attributeName\)/,
  'the subtree scan predicate receives the mutated element');
assert.match(js, /wasVisible[\s\S]*?queueScan\(element\)/,
  'other newly visible panels queue their nested scroll containers');
assert.match(js, /function queueScan\(node, force = false\)[\s\S]*?requestAnimationFrame\(flushScanJobs\)/,
  'menu and panel scans are queued outside the click task');
assert.match(js, /const SCAN_BUDGET_MS = 4;/,
  'queued scroll scans use a bounded per-frame budget');
const scanQueue = js.match(/function queueScan\(node, force = false\) \{([\s\S]*?)\n  \}/)?.[1] || '';
assert.match(scanQueue, /document\.createTreeWalker\(node,\s*NodeFilter\.SHOW_ELEMENT\)/,
  'queued scans walk descendants incrementally instead of materializing the full subtree');
assert.doesNotMatch(scanQueue, /querySelectorAll/,
  'queueing a page scan does not synchronously enumerate every descendant');
assert.match(js, /job\.walker\.nextNode\(\)/,
  'queued scan slices advance through descendants with the tree walker');
assert.match(js, /if \(!force && !isLayoutVisible\(node\)\) return;/,
  'hidden views and panels are not queued for scanning');
assert.match(js, /function flushScanJobs\(\)[\s\S]*?performance\.now\(\) >= deadline/,
  'queued scans resume across frames without a long task');
assert.match(js, /if \(!job\.root\.isConnected \|\| !isLayoutVisible\(job\.root\)\)/,
  'queued scans abandon views that were hidden before their slice ran');
assert.match(js, /name === 'open'[\s\S]*?name\.startsWith\('data-'\)/,
  'dialog and data-driven panels queue their nested scroll containers');
assert.match(js, /addEventListener\('toggle'[\s\S]*?hasAttribute\('popover'\)[\s\S]*?queueScan\(element\)/,
  'opened native popovers queue their nested scroll containers');
assert.doesNotMatch(js, /attributeFilter:\s*\[/,
  'all state attributes that can reveal a scroll area are observed');
assert.match(js, /function observeScrollCandidate\([\s\S]*?candidateResizeObserver\.observe\(element\)/,
  'potential scroll containers are observed before they overflow');
assert.match(js, /function unobserveScrollCandidate\([\s\S]*?candidateResizeObserver\?\.unobserve\(element\)/,
  'removed scroll candidates are released from resize observation');
assert.match(js, /new ResizeObserver\(entries[\s\S]*?ensureTarget\(target\)/,
  'a container that starts overflowing after a resize is registered immediately');
assert.match(js, /hovered:element\.matches\(':hover'\)[\s\S]*?if \(record\.hovered\) show\(record\)/,
  'a scroll container registered under the pointer keeps its scrollbar visible');
const scrollHandler = js.match(/document\.addEventListener\('scroll', event => \{([\s\S]*?)\n  \}, true\);/)?.[1] || '';
assert.ok(scrollHandler, 'the shared scroll handler is present');
assert.doesNotMatch(scrollHandler, /show\(record\)/,
  'scroll activity alone does not expose a scrollbar outside hover');
for (const [name, template] of [['Manager', main], ['Swagger', swagger]]) {
  assert.match(template, /manager-scrollbars\.css\?v=20261105-menu-scan-slice-01/,
    `${name} refreshes the shared scrollbar stylesheet`);
  assert.match(template, /manager-scrollbars\.js\?v=20261107-clipped-scroll-lane-01/,
    `${name} loads the shared overlay scrollbar behavior`);
}
assert.ok(main.indexOf('manager-scrollbars.css?') < main.indexOf('</head>'),
  'Manager loads overlay scrollbar styles before the first paint');
assert.match(design, /不占(?:据)?内容布局宽度/,
  'the shared scrollbar requirement is documented in DESIGN.md');
assert.match(agentStudioCss, /\.agent-studio-work-messages,\s*\.agent-studio-workspace-files\s*\{[^}]*align-self:\s*stretch;[^}]*box-sizing:\s*border-box;[^}]*min-width:\s*0;[^}]*width:\s*100%;/,
  'Agent Studio work scroll areas span their full panes so overlay bars align with the pane edge');
assert.match(agentStudioCss, /\.agent-studio-tools-panel\s*\{[^}]*padding:16px 14px;/,
  'the Agent Studio tools panel keeps its intended right inset');
assert.doesNotMatch(agentStudioCss, /#view-agent-studio\s+\.agent-studio-tools-panel\s*\{\s*padding-right:\s*0\s*;?\s*\}/,
  'overlay scrollbars do not remove the Agent Studio tools panel inset');
assert.match(main, /agent-studio\.css[^\"]*20261104-work-scroll-viewport-01/,
  'Agent Studio work scroll areas receive a fresh browser cache key');
for (const asset of ['manager-enterprise.css', 'wichat.css', 'personal-favorites.css', 'quick-access.css', 'agent-studio.css', 'vector-files.css']) {
  assert.match(main, new RegExp(`${asset.replaceAll('.', '\\.')}(?:\\?v=|[^\"]*\\?v=)[^\"]+`),
    `${asset} uses a versioned browser cache key`);
}
console.log('PASS shared overlay scrollbars do not reserve layout width');
