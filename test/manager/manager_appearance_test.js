const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/appearance.js', 'utf8');
const scripts = fs.readFileSync('templates/manager/scripts.html', 'utf8');
const enterpriseCss = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const index = fs.readFileSync('templates/manager/index.html', 'utf8');
assert.match(enterpriseCss, /#shell\[data-theme="ocean"\] \.sidebar \{ background-color: #0e3b3b; \}/, 'State Grid green sidebar is only slightly lighter');
assert.match(enterpriseCss, /#shell:not\(\[data-layout="topbar"\]\) #managerNav button\.active \{ font-weight: 700; box-shadow: inset 3px 0 currentColor; \}/, 'the selected sidebar item remains bold');
assert.match(enterpriseCss, /#shell \.brand-architectural-en \{[^}]*font-weight: 700;/, 'the JXAI wordmark uses a bold font weight');
assert.doesNotMatch(enterpriseCss, /#shell:not\(\[data-layout="topbar"\]\) \.nav button:not\(\.nav-group-toggle\):hover\s*\{\s*font-size: 14px;/, 'sidebar hover does not temporarily enlarge menu labels');
assert.match(index, /manager-enterprise\.css\?v=[^"]+20261111-floating-sidebar-content-width-02/, 'the floating sidebar stylesheet change is cache-busted');
assert.match(enterpriseCss, /> \.sidebar,\s*#shell\.floating-sidebar[^\n]+ > \.content\s*\{\s*box-sizing: border-box;\s*height: calc\(100vh - 2 \* var\(--floating-sidebar-gap\)\);\s*min-height: 0;\s*margin-block: var\(--floating-sidebar-gap\);/, 'both desktop cards share an outer height and vertical gaps');
assert.match(scripts, /appearance\.js\?v=[^"]+20261111-floating-sidebar-01/, 'the floating sidebar script change is cache-busted');
assert.ok(scripts.indexOf('appearance.js') < scripts.indexOf('manager-core.js'), 'appearance functions and event bindings load before the main controller');
const values = new Map([
  ['jxai_manager_theme', 'aurora'],
  ['jxai_manager_background_transparency', '72'],
]);
const localStorage = {
  getItem(key) {return values.has(key) ? values.get(key) : null;},
  setItem(key, value) {values.set(key, String(value));},
  removeItem(key) {values.delete(key);},
};
const calls = [];
const shell = {
  dataset: {theme: 'ocean', layout: 'rail'},
  style: {setProperty(name, value) {this[name] = value;}},
  classList: {toggle(name, enabled) {this[name] = enabled;}},
};
const slider = {value: '50', disabled: false};
const output = {textContent: ''};
const tokenUnit = {style: {setProperty(name, value, priority) {this[name] = value; this.priority = priority;}}};
const tokenCard = {
  textContent: '12.5万',
  unitInserted: false,
  style: {},
  querySelector(selector) {return selector === '.stat-token-unit' && this.unitInserted ? tokenUnit : null;},
  set innerHTML(value) {this.html = value; this.unitInserted = true;},
  get innerHTML() {return this.html;},
};
const settingsPanel = {classList: {remove(name) {this.removed = name;}, add(name) {this.added = name;}}};
const settingsButton = {onclick: null};
const closeSettingsButton = {onclick: null};
const resetTransparencyButton = {onclick: null, disabled: false};
const compactToggle = {onchange: null};
const floatingSidebarToggle = {checked: true, onchange: null};
const themeChoices = ['ocean', 'aurora', 'midnight', 'white'].map(theme => ({
  dataset: {themeChoice: theme},
  classList: {toggle(name, active) {this.active = active;}},
}));
const layoutChoices = ['rail', 'topbar'].map(layout => ({
  dataset: {layoutChoice: layout},
  classList: {toggle(name, active) {this.active = active;}},
}));
const groups = [{collapsed: false, classList: {toggle(name, value) {this.collapsed = value;}}}];
const oceanCard = {removed: false, remove() {this.removed = true;}, insertAdjacentHTML(where, html) {this.inserted = {where, html};}};
const themeGrid = {
  prepended: null,
  querySelector(selector) {return selector.includes('ocean') ? oceanCard : null;},
  prepend(card) {this.prepended = card;},
};
let observed;
const document = {
  head: {append(style) {this.style = style;}},
  createElement(tag) {return {tagName: tag};},
  querySelector(selector) {
    return ({
      '#shell': shell,
      '#backgroundTransparency': slider,
      '#backgroundTransparencyValue': output,
      '#statLlmTokensCard': tokenCard,
      '#settingsPanel': settingsPanel,
      '#settingsBtn': settingsButton,
      '#closeSettings': closeSettingsButton,
      '#resetBackgroundTransparency': resetTransparencyButton,
      '#compactToggle': compactToggle,
      '#floatingSidebarToggle': floatingSidebarToggle,
      '.theme-grid': themeGrid,
      '.status-label': {textContent: ''},
    })[selector] || null;
  },
  querySelectorAll(selector) {
    if (selector === '[data-theme-choice]') return themeChoices;
    if (selector === '[data-layout-choice]') return layoutChoices;
    if (selector === '#managerNav .nav-group[data-nav-group]') return groups;
    return [];
  },
};
const manualState = new Set(['existing']);
const autoState = new Set(['existing']);
let autoInitialized = true;
let scheduled = 0;
const sandbox = {
  document,
  localStorage,
  window: null,
  $(id) {return document.querySelector(`#${id}`);},
  managerNavGroupManualState: manualState,
  managerNavGroupAutoState: autoState,
  managerNavGroupAutoInitialized: autoInitialized,
  setManagerNavGroupCollapsed(group, collapsed) {group.collapsed = collapsed; calls.push({group, collapsed});},
  scheduleManagerNavGroupAutoCollapse() {scheduled++;},
  escapeHtml(value) {return String(value);},
  MutationObserver: class {constructor(callback) {observed = callback;} observe(target, options) {if (!target) throw new TypeError('MutationObserver target must be an Element'); calls.push({observed: true, target, options});}},
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(`${source}\nthis.testAppearance={background:applyManagerBackgroundTransparency,theme:applyManagerTheme,layout:applyManagerLayout,open:openManagerSettings,format:formatTokenTotal,key:managerBackgroundTransparencyKey,layoutStorage:managerLayoutStorage};`, sandbox);

assert.equal(themeGrid.prepended, oceanCard, 'existing ocean theme is moved to the first position');
assert.equal(sandbox.testAppearance.layoutStorage, 'jxai_manager_layout', 'layout storage initializes without the removed classic dashboard grid');
assert.equal(oceanCard.inserted.where, 'afterend');
assert.match(oceanCard.inserted.html, /data-theme-choice="white"/);
assert.equal(typeof observed, 'undefined', 'the removed classic dashboard grid does not create a token update observer');
assert.equal(document.head.style.tagName, 'style');

const appearance = sandbox.testAppearance;
appearance.theme('enterprise');
assert.equal(shell.dataset.theme, 'white', 'legacy enterprise value maps to white');
assert.equal(values.get('jxai_manager_background_transparency_aurora'), '72', 'legacy transparency migrates under the prior theme');
assert.equal(values.get('jxai_manager_background_transparency_migrated'), '1');
assert.equal(values.get('jxai_manager_theme'), 'white');
assert.equal(slider.value, '0', 'white theme always uses zero background transparency');
assert.equal(slider.disabled, true, 'white theme locks background transparency');
assert.equal(resetTransparencyButton.disabled, true, 'white theme locks transparency reset');
assert.equal(output.textContent, '0%');
assert.equal(shell.style['--manager-bg-transparency'], '0');
assert.equal(themeChoices.find(choice => choice.dataset.themeChoice === 'white').classList.active, true);

appearance.theme('midnight');
assert.equal(slider.disabled, true, 'midnight theme disables background transparency');
assert.equal(tokenUnit.style.color, '#bcd6ff');
assert.equal(tokenUnit.style.priority, 'important');
assert.equal(tokenCard.innerHTML, '12.5<small class="stat-token-unit">万</small>');
assert.equal(appearance.format(12000), '1.20万');
assert.equal(appearance.format(120000000), '1.20亿');
assert.equal(appearance.format(-5), '0');

shell.dataset.theme = 'ocean';
appearance.background('150');
assert.equal(slider.value, '100', 'transparency is clamped to the supported range');
assert.equal(output.textContent, '100%');
assert.equal(shell.style['--manager-bg-transparency'], '1');
appearance.background('invalid');
assert.equal(slider.value, '50', 'invalid transparency falls back to the theme default');

appearance.layout('topbar');
assert.equal(shell.dataset.layout, 'topbar');
assert.equal(values.get('jxai_manager_layout'), 'topbar');
assert.equal(manualState.size, 0);
assert.equal(autoState.size, 0);
assert.equal(sandbox.managerNavGroupAutoInitialized, false);
assert.equal(groups[0].collapsed, true);
assert.equal(layoutChoices.find(choice => choice.dataset.layoutChoice === 'topbar').classList.active, true);
appearance.layout('invalid');
assert.equal(shell.dataset.layout, 'rail', 'unknown layout falls back to rail');
assert.equal(groups[0].collapsed, false);
assert.equal(layoutChoices.find(choice => choice.dataset.layoutChoice === 'rail').classList.active, true);
assert.equal(scheduled, 2);
assert.equal(floatingSidebarToggle.checked, true, 'the floating sidebar defaults to on');
assert.equal(shell.classList['floating-sidebar'], true);
floatingSidebarToggle.checked = true;
floatingSidebarToggle.onchange({target: floatingSidebarToggle});
assert.equal(values.get('jxai_manager_floating_sidebar'), '1');
assert.equal(shell.classList['floating-sidebar'], true);
vm.runInNewContext(source, {...sandbox});
assert.equal(floatingSidebarToggle.checked, true, 'a new page restores the saved setting');
assert.equal(shell.classList['floating-sidebar'], true);
floatingSidebarToggle.checked = false;
floatingSidebarToggle.onchange({target: floatingSidebarToggle});
assert.equal(values.get('jxai_manager_floating_sidebar'), '0');
assert.equal(shell.classList['floating-sidebar'], false);
vm.runInNewContext(source, {...sandbox});
assert.equal(floatingSidebarToggle.checked, false, 'a new page preserves an explicit opt-out');
assert.equal(shell.classList['floating-sidebar'], false);
const pendingAppearanceUpdates = [];
sandbox.transitionManagerTheme = update => pendingAppearanceUpdates.push(update);
function toggleFloatingSidebar(checked) {
  floatingSidebarToggle.checked = checked;
  floatingSidebarToggle.onchange({target: floatingSidebarToggle});
}
toggleFloatingSidebar(true);
assert.equal(pendingAppearanceUpdates.length, 1, 'opening uses the shared appearance transition');
assert.equal(shell.classList['floating-sidebar'], false, 'the old appearance stays until it is captured');
assert.equal(values.get('jxai_manager_floating_sidebar'), '1', 'the preference is saved immediately');
toggleFloatingSidebar(false);
assert.equal(pendingAppearanceUpdates.length, 2, 'closing also uses the shared appearance transition');
pendingAppearanceUpdates.shift()();
assert.equal(shell.classList['floating-sidebar'], false, 'a superseded opening cannot restore the old choice');
pendingAppearanceUpdates.shift()();
toggleFloatingSidebar(true);
pendingAppearanceUpdates.shift()();
assert.equal(shell.classList['floating-sidebar'], true, 'the opening applies inside the transition');
toggleFloatingSidebar(false);
pendingAppearanceUpdates.shift()();
assert.equal(shell.classList['floating-sidebar'], false, 'the closing applies inside the transition');
appearance.layout('topbar');
toggleFloatingSidebar(true);
assert.equal(pendingAppearanceUpdates.length, 0, 'topbar has no depth change to animate');
assert.equal(shell.classList['floating-sidebar'], true, 'the topbar still records the preference');
shell.classList.toggle('compact', false);
compactToggle.checked = true;
compactToggle.onchange({target: compactToggle});
assert.equal(values.get('jxai_manager_compact_v2'), '1');
assert.equal(pendingAppearanceUpdates.length, 1, 'compact mode uses the shared transition in topbar layout too');
assert.equal(shell.classList.compact, false, 'layout changes after the old appearance is captured');
pendingAppearanceUpdates.shift()();
assert.equal(shell.classList.compact, true);
compactToggle.checked = false;
compactToggle.onchange({target: compactToggle});
assert.equal(values.get('jxai_manager_compact_v2'), '0');
assert.equal(pendingAppearanceUpdates.length, 1, 'returning to standard spacing also transitions');
pendingAppearanceUpdates.shift()();
assert.equal(shell.classList.compact, false);
appearance.open();
assert.equal(settingsPanel.classList.removed, 'hidden');
async function verifySwitchSlideBeforePageTransition() {
  appearance.layout('rail');
  for (const toggle of [compactToggle, floatingSidebarToggle]) {
    let finishSlide;
    const finished = new Promise(resolve => {finishSlide = resolve;});
    toggle.nextElementSibling = {
      getAnimations(options) {
        assert.equal(options.subtree, true, 'include the knob pseudo-element');
        return [{transitionProperty: 'transform', finished}];
      },
    };
    toggle.checked = !toggle.checked;
    const changed = toggle.onchange({target: toggle});
    assert.equal(pendingAppearanceUpdates.length, 0, 'page capture waits for the switch to slide');
    finishSlide();
    await changed;
    assert.equal(pendingAppearanceUpdates.length, 1, 'page capture starts once the slide finishes');
    pendingAppearanceUpdates.shift()();
  }
}
verifySwitchSlideBeforePageTransition().then(() => {
  console.log('PASS Manager theme, layout settings and switch slide before page capture');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
