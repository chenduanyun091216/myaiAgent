const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/knowledge-base/knowledge-base.js', 'utf8');
function classList(initial = []) {
  const values = new Set(initial);
  return { add: value => values.add(value), remove: value => values.delete(value), contains: value => values.has(value), toggle(value, on) { if (on) values.add(value); else values.delete(value); } };
}
const elements = {
  knowledgeResults: { hidden: false }, knowledgeSuggestions: { hidden: true }, knowledgeSearchProgress: { hidden: true },
  knowledgeMoreResults: {},
  knowledgeSearchForm: { attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } },
  knowledgeSearchInput: { attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } },
};
const containers = Object.fromEntries(['.knowledge-search-card', '.knowledge-left', '.knowledge-search-composer'].map(selector => [selector, { classList: classList(['has-results']) }]));
const context = { knowledgeSearchRequest: 0, knowledgeResultsExit: null, knowledgeSearchPage: {more:true}, $: id => elements[id], document: { querySelector: selector => containers[selector] } };
vm.createContext(context);
for (const name of ['setSuggestions', 'setSearchLoading', 'updateSearchMoreButton', 'closeResults']) {
  const start = source.indexOf(`  function ${name}(`);
  const end = source.indexOf('\n  }', start) + 4;
  vm.runInContext(source.slice(start, end), context);
}
context.setSearchLoading(true);
assert.equal(elements.knowledgeSearchProgress.hidden, false, 'search progress is visible while a request is pending');
assert.equal(elements.knowledgeSearchForm.attributes['aria-busy'], 'true');
assert.equal(elements.knowledgeSearchInput.attributes['aria-busy'], 'true');
context.setSearchLoading(false);
assert.equal(elements.knowledgeSearchProgress.hidden, true, 'search progress can be dismissed');
context.setSuggestions(true);
assert.equal(elements.knowledgeResults.hidden, false, 'opening suggestions must preserve previous search results');
assert.equal(elements.knowledgeSuggestions.hidden, true, 'suggestions stay closed while results are visible');
for (const selector of ['.knowledge-search-card', '.knowledge-left']) assert.equal(containers[selector].classList.contains('has-results'), true);
context.closeResults();
assert.equal(context.knowledgeSearchPage, null);
assert.equal(elements.knowledgeMoreResults.hidden, true);
context.setSuggestions(true);
assert.equal(elements.knowledgeSuggestions.hidden, false);
assert.equal(elements.knowledgeSearchInput.attributes['aria-expanded'], 'true');
for (const selector of ['.knowledge-search-card', '.knowledge-left']) assert.equal(containers[selector].classList.contains('has-results'), false);
context.setSuggestions(false);
assert.equal(elements.knowledgeSuggestions.hidden, true);
assert.equal(elements.knowledgeResults.hidden, true);
const listeners = {};
elements.knowledgeSearchInput.addEventListener = (event, callback) => { listeners[event] = callback; };
for (const line of source.split('\n').filter(line => line.includes("$('knowledgeSearchInput').addEventListener("))) vm.runInContext(line, context);
for (const event of ['focus', 'click']) {
  elements.knowledgeResults.hidden = false;
  elements.knowledgeSuggestions.hidden = true;
  assert.equal(typeof listeners[event], 'function');
  listeners[event]();
  assert.equal(elements.knowledgeResults.hidden, false, `${event} must preserve results`);
  assert.equal(elements.knowledgeSuggestions.hidden, true, `${event} must keep suggestions closed`);
  context.closeResults();
  listeners[event]();
  assert.equal(elements.knowledgeSuggestions.hidden, false, `${event} must open suggestions after results are closed`);
}

elements.knowledgeResults.hidden = false;
elements.knowledgeSearchInput.value = 'new query';
assert.equal(typeof listeners.input, 'function');
listeners.input();
assert.equal(elements.knowledgeResults.hidden, false, 'editing a nonempty query preserves results');
elements.knowledgeSearchInput.value = '';
listeners.input();
assert.equal(elements.knowledgeResults.hidden, true, 'clearing the search field closes results');
for (const selector of ['.knowledge-search-card', '.knowledge-left']) assert.equal(containers[selector].classList.contains('has-results'), false);
console.log('Knowledge search result persistence and clearing: passed');

async function verifySearchCoordinatesRetraction() {
  const start = source.indexOf('  async function search()');
  const end = source.indexOf('\n  }', start) + 4;
  vm.runInContext(source.slice(start, end), context);
  let finishRequest;
  let requested = false;
  let rendered = false;
  let faded = 0;
  context.window = {ManagerActionFeedback: {results(element) {
    assert.equal(element, elements.knowledgeResultsList);
    faded += 1;
  }}};
  elements.knowledgeSuggestions.hidden = false;
  elements.knowledgeSuggestions.getBoundingClientRect = () => ({bottom: 340});
  elements.knowledgeSuggestions.getAnimations = () => [];
  elements.knowledgeResults.getBoundingClientRect = () => ({top: 100});
  const resultStyles = {};
  elements.knowledgeResults.style = {setProperty: (key, value) => { resultStyles[key] = value; }};
  elements.knowledgeSearchInput.value = 'query';
  elements.knowledgeSearchCategory = {value: 'all'};
  elements.knowledgeResultsList = {};
  context.request = () => { requested = true; return new Promise(resolve => { finishRequest = resolve; }); };
  context.positionResults = () => {};
  context.renderItems = () => { rendered = true; };
  context.loadHome = async () => {};
  const pending = context.search();
  await Promise.resolve();
  assert.equal(requested, true, 'search starts before the coordinated transition');
  assert.equal(elements.knowledgeSearchProgress.hidden, false, 'progress appears before the search request resolves');
  assert.equal(elements.knowledgeSearchForm.attributes['aria-busy'], 'true');
  assert.equal(elements.knowledgeResults.hidden, true, 'results stay hidden during retraction');
  assert.equal(elements.knowledgeSuggestions.hidden, false, 'dropdown stays open until result data is ready');
  assert.equal(rendered, false);
  finishRequest({items: [{id: 'document'}]});
  await pending;
  assert.equal(elements.knowledgeResults.hidden, false, 'results appear when retraction starts');
  assert.equal(elements.knowledgeSearchProgress.hidden, true, 'progress clears after search results load');
  assert.equal(elements.knowledgeSearchForm.attributes['aria-busy'], 'false');
  assert.equal(rendered, true);
  assert.equal(faded, 1);
  assert.equal(resultStyles['--kb-results-entry-offset'], '240px', 'results start at the dropdown bottom using its real rendered height');
  assert.equal(elements.knowledgeSuggestions.hidden, true, 'dropdown retracts in the same update as result rendering');

  context.closeResults();
  rendered = false;
  let finishHome, signalHomeRequested;
  const homeRequested = new Promise(resolve => { signalHomeRequested = resolve; });
  context.loadHome = () => new Promise(resolve => { finishHome = resolve; signalHomeRequested(); });
  const pendingHome = context.search();
  await Promise.resolve();
  finishRequest({items: []});
  await Promise.race([homeRequested, pendingHome]);
  assert.equal(typeof finishHome, 'function');
  assert.equal(elements.knowledgeSearchProgress.hidden, true, 'progress ends when search results arrive, before home statistics refresh');
  finishHome();
  await pendingHome;

  context.loadHome = async () => {};
  context.closeResults();
  rendered = false;
  const cancelled = context.search();
  assert.equal(elements.knowledgeSearchProgress.hidden, false, 'a second search shows progress');
  context.closeResults();
  assert.equal(elements.knowledgeSearchProgress.hidden, true, 'clearing the query also clears pending progress');
  finishRequest({items: []});
  await cancelled;
  assert.equal(elements.knowledgeResults.hidden, true, 'clearing the query prevents a pending search from reopening results');
  assert.equal(rendered, false);
  console.log('Knowledge search coordinates dropdown retraction and cards: passed');
}
async function verifyAnimatedClose() {
  let completeExit;
  const results = elements.knowledgeResults;
  elements.knowledgeResultsList = {
    animate() {
      return {finished:new Promise(resolve => { completeExit = resolve; }), cancel() {}};
    },
  };
  context.window = {matchMedia: () => ({matches:false})};
  results.hidden = false;
  containers['.knowledge-left'].classList.add('has-results');
  listeners.input();
  assert.equal(results.hidden, false, 'cards stay visible during exit');
  assert.equal(results.inert, true, 'exiting cards cannot be activated');
  assert.equal(containers['.knowledge-left'].classList.contains('has-results'), true, 'leaderboard waits for the exit');
  completeExit();
  await Promise.resolve();
  assert.equal(results.hidden, true);
  assert.equal(results.inert, false);
  assert.equal(containers['.knowledge-left'].classList.contains('has-results'), false);

  results.hidden = false;
  listeners.input();
  context.closeResults();
  results.hidden = false;
  completeExit();
  await Promise.resolve();
  assert.equal(results.hidden, false, 'a cancelled exit cannot hide new results');

  context.window.matchMedia = () => ({matches:true});
  listeners.input();
  assert.equal(results.hidden, true, 'reduced motion restores the leaderboard immediately');
}
verifySearchCoordinatesRetraction().then(() => {
  elements.knowledgeSearchInput.value = '';
  return verifyAnimatedClose();
}).catch(error => { console.error(error); process.exitCode = 1; });
