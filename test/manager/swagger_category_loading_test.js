const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const requests = [];
const renders = [];
const elements = {};
const node = () => ({hidden: false, dataset: {}, setAttribute(name, value) { this[name] = value; },
  appendChild(child) { this.children.push(child); },
  click() { return this.onclick(); },
  addEventListener(type, listener) { this[type] = listener; },
  querySelectorAll() { return (this.children || []).filter(child => child.role === "tab"); },
  replaceChildren(...children) { this.children = children; }, querySelector: () => null});
elements['swagger-ui'] = node();
elements['swagger-ui'].dataset.sectionsUrl = '/jxai/manager/openapi.json';
elements['swagger-status'] = node();
elements['swagger-category-count'] = node();
const category = elements['swagger-category'] = node();
const tab = tag => category.children.find(button => button.dataset.tag === tag);
const context = {
  URL, URLSearchParams, Map,
  location: {search: '', href: 'http://test/jxai/manager/docs'},
  history: {replaceState() {}},
  document: {documentElement: {dataset: {}}, getElementById: id => elements[id],
    createElement: node, createTextNode: text => ({text})},
  MutationObserver: class {observe() {}},
  fetch: url => new Promise(resolve => requests.push({url, resolve})),
  SwaggerUIBundle: options => {
    renders.push(options.spec);
    return {specActions: {updateSpec: spec => renders.push(JSON.parse(spec))}};
  },
};
context.SwaggerUIBundle.presets = {apis: {}};
context.window = {};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/manager/api-docs/swagger.js', 'utf8'), context);
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
const respond = (request, body, status = 200) => request.resolve({ok: status === 200, status, json: async () => body});
const spec = tag => ({openapi: '3.1.0', paths: {[`/${tag}`]: {get: {tags: [tag]}}}});

(async () => {
  assert.equal(requests.length, 1);
  assert.match(requests[0].url, /index=true/);
  respond(requests[0], {categories: [{name: 'A', count: 1}, {name: 'B', count: 1}, {name: 'C', count: 1}]});
  await flush();
  assert.equal(requests.length, 2);
  respond(requests[1], spec('A'));
  await flush();
  assert.equal(renders.length, 1);

  const b = tab('B').click();
  const c = tab('C').click();
  respond(requests[3], spec('C'));
  await c;
  respond(requests[2], spec('B'));
  await b;
  assert.equal(Object.keys(renders.at(-1).paths)[0], '/C', 'late response must not replace selected category');

  assert.equal(tab('C')['aria-selected'], 'true');
  assert.equal(tab('B').tabIndex, -1);
  await tab('A').click();
  assert.equal(requests.length, 4, 'return to cached category must not fetch again');
  assert.equal(Object.keys(renders.at(-1).paths)[0], '/A');

  const refresh = context.window.refreshSwaggerDocs();
  respond(requests[4], {categories: [{name: 'A', count: 1}, {name: 'B', count: 1}]});
  await flush();
  respond(requests[5], spec('A'));
  await refresh;
  assert.equal(requests.length, 6, 'refresh reloads index and current category only');

  const failed = tab('B').click();
  respond(requests[6], {}, 401);
  await failed;
  assert.equal(elements['swagger-status'].hidden, false);
  const retry = elements['swagger-status'].children[0].text;
  assert.match(retry, /登录已失效/);
  const retried = elements['swagger-status'].children[1].click();
  assert.equal(requests.length, 8, 'failed request must be removed from cache');
  respond(requests[7], spec('B'));
  await retried;
  assert.equal(elements['swagger-status'].hidden, true);
  console.log('Swagger category loading regression passed');
})();
