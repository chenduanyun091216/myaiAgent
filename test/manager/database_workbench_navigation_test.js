const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/navigation-controller.js', 'utf8');
const switchViewSource = source
  .slice(source.indexOf('function switchView(name, updateHistory=true, event=null, documentationTab=null) {'))
  .split("\ndocument.querySelectorAll('.nav button')", 1)[0];

function closeWorkbenchAfterTemporaryView(initialView) {
  const viewNames = ['data-distribution', 'common-tools', 'database-workbench'];
  const views = viewNames.map(name => {
    const view = {id: `view-${name}`, active: name === initialView};
    view.classList = {toggle(_className, active) { view.active = active; }};
    return view;
  });
  const tabs = [];
  const pageTitle = {textContent: ''};
  const context = {
    document: {
      querySelector(selector) {
        if (selector === '.view.active') return views.find(view => view.active);
        const match = selector.match(/\.nav button\[data-view="([^"]+)"\]/);
        return match ? {textContent: match[1]} : null;
      },
      querySelectorAll(selector) { return selector === '.view' ? views : []; },
    },
    window: {location: new URL('https://manager.test/jxai/manager'), switchDataManagementTab: tab => tabs.push(tab)},
    history: {pushState() {}},
    URL,
    managerViewFromUrl: () => 'dashboard',
    managerCurrentUser: null,
    managerDatabaseWorkbenchOpen: false,
    managerDatabaseWorkbenchReturnView: 'data-distribution',
    managerViewNames: new Set(viewNames),
    managerVisitedViews: new Set(viewNames),
    selectManagerNavItem() {},
    $: () => pageTitle,
  };
  vm.runInNewContext(`${switchViewSource}\nglobalThis.switchViewForTest=switchView;`, context);

  context.switchViewForTest('database-workbench', false);
  context.switchViewForTest('common-tools', false);
  context.switchViewForTest('data-distribution', false);
  context.closeDatabaseWorkbench();
  assert.deepEqual(tabs, ['query']);

  return views.find(view => view.active)?.id;
}

assert.equal(
  closeWorkbenchAfterTemporaryView('data-distribution'),
  'view-data-distribution',
  'closing the workbench after visiting Common Tools returns to Data Management',
);
assert.equal(closeWorkbenchAfterTemporaryView('common-tools'), 'view-data-distribution');
console.log('PASS closing database workbench opens the Data Query tab');
