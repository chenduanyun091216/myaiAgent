const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const schedulerTemplate = fs.readFileSync('templates/manager/scheduler.html', 'utf8');
const schedulerStyles = fs.readFileSync('static/manager/scheduler/scheduler.css', 'utf8');
const managerIndex = fs.readFileSync('templates/manager/index.html', 'utf8');
const managerStyles = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const schedulerScript = fs.readFileSync('static/manager/scheduler/scheduler.js', 'utf8');

// 不执行浏览器初始化；用最小模拟节点注册事件，回归验证委托点击行为。
const schedulerRowHandlers = {};
const schedulerRowsMock = { addEventListener: (name, handler) => { schedulerRowHandlers[name] = handler; } };
const source = fs.readFileSync('static/manager/scheduler/scheduler.js', 'utf8').replace(
  '  bindEvents(); window.loadSchedulerJobs = loadSchedulerJobs;\n  window.schedulerInternals = {',
  '  globalThis.bindEventsForTest = bindEvents;\n  globalThis.editor = { selectTask, loadSchedulerJobs,',
);
const elements = new Map();
const sandbox = {
  console,
  $,
  document: { querySelectorAll: () => [], addEventListener: () => {} },
  escapeHtml: value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;'),
};
function $(id) { return id === 'schedulerTaskRows' ? schedulerRowsMock : elements.get(id); }
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const { editor } = sandbox;
sandbox.bindEventsForTest();

function field(value = '', checked = false) {
  return { value, checked, classList: { toggles: [], toggle(name, on) { this.toggles.push([name, on]); } } };
}
function containsToggles(element) {
  return Object.fromEntries(element.classList.toggles);
}
const json = value => JSON.stringify(value);
let tests = 0;
function test(name, fn) { fn(); tests++; console.log(`PASS ${name}`); }

test('scheduler time menu uses the top layer for viewport-safe positioning', () => {
  assert.match(schedulerTemplate, /id="schedulerTimeMenu"[^>]*popover="manual"/);
});

test('schedule text is readable for every schedule type', () => {
  assert.equal(editor.describeSchedule('interval', { interval_value: 30, interval_unit: 'minute' }), '每30 分钟');
  assert.equal(editor.describeSchedule('interval', { interval_value: 2, interval_unit: 'hour' }), '每2 小时');
  assert.equal(editor.describeSchedule('daily', { time: '02:00' }), '每天02:00');
  assert.equal(editor.describeSchedule('weekly', { weekday: 6, time: '09:00' }), '每周六 09:00');
  assert.equal(editor.describeSchedule('monthly', { month_day: 1, time: '03:00' }), '每月1日03:00');
  assert.equal(editor.describeSchedule('cron', { cron: '0 2 * * *' }), 'Cron 0 2 * * *');
  assert.equal(editor.describeSchedule('unknown', {}), '未配置');
});

test('interval fields are read with value and unit', () => {
  elements.clear();
  elements.set('schedulerScheduleType', field('interval'));
  elements.set('schedulerIntervalValue', field('15'));
  elements.set('schedulerIntervalUnit', field('minute'));
  assert.equal(json(editor.readScheduleFields()), json({
    schedule_type: 'interval', schedule: { interval_value: 15, interval_unit: 'minute' },
  }));
});

test('time based schedules share one time picker', () => {
  elements.clear();
  elements.set('schedulerScheduleType', field('weekly'));
  elements.set('schedulerWeekday', field('3'));
  elements.set('schedulerDailyTime', field('09:30'));
  assert.equal(json(editor.readScheduleFields()), json({ schedule_type: 'weekly', schedule: { weekday: 3, time: '09:30' } }));

  elements.set('schedulerScheduleType', field('monthly'));
  elements.set('schedulerMonthDay', field('28'));
  assert.equal(json(editor.readScheduleFields()), json({ schedule_type: 'monthly', schedule: { month_day: 28, time: '09:30' } }));

  elements.set('schedulerScheduleType', field('cron'));
  elements.set('schedulerCron', field('0 8 * * *'));
  assert.equal(json(editor.readScheduleFields()), json({ schedule_type: 'cron', schedule: { cron: '0 8 * * *' } }));
});

test('schedule fields toggle with the selected schedule type', () => {
  elements.clear();
  ['schedulerIntervalField', 'schedulerTimeField', 'schedulerWeekdayField', 'schedulerMonthDayField', 'schedulerCronField']
    .forEach(id => elements.set(id, field('')));
  editor.applyScheduleFields('weekly');
  assert.equal(json(containsToggles(elements.get('schedulerIntervalField'))), json({ hidden: true }));
  assert.equal(json(containsToggles(elements.get('schedulerTimeField'))), json({ hidden: false }));
  assert.equal(json(containsToggles(elements.get('schedulerWeekdayField'))), json({ hidden: false }));
  assert.equal(json(containsToggles(elements.get('schedulerMonthDayField'))), json({ hidden: true }));
  assert.equal(json(containsToggles(elements.get('schedulerCronField'))), json({ hidden: true }));

  editor.applyScheduleFields('cron');
  assert.equal(json(containsToggles(elements.get('schedulerCronField'))), json({ hidden: false }));
  assert.equal(json(containsToggles(elements.get('schedulerTimeField'))), json({ hidden: true }));
});

test('task config is read per task type', () => {
  elements.clear();
  elements.set('schedulerTaskType', field('sql'));
  elements.set('schedulerSqlDb', field('write-b'));
  elements.set('schedulerSqlMode', field('update'));
  elements.set('schedulerSqlText', field('  UPDATE books SET available = 1  '));
  assert.equal(json(editor.readTaskConfig()), json({ target_db: 'mysql', data_source_id: 'write-b', mode: 'update', sql_text: 'UPDATE books SET available = 1' }));

  elements.set('schedulerTaskType', field('workflow'));
  elements.set('schedulerWorkflowId', field('7'));
  elements.set('schedulerWorkflowInput', field('{"question":"你好"}'));
  assert.equal(json(editor.readTaskConfig()), json({ workflow_id: 7, input: '{"question":"你好"}' }));

  elements.set('schedulerTaskType', field('http'));
  elements.set('schedulerHttpMethod', field('POST'));
  elements.set('schedulerHttpUrl', field(' http://127.0.0.1:8080/hook '));
  elements.set('schedulerHttpHeaders', field('{"X-Token":"t"}'));
  elements.set('schedulerHttpBody', field('{"ds":"2026-09-15"}'));
  assert.equal(json(editor.readTaskConfig()), json({
    url: 'http://127.0.0.1:8080/hook', method: 'POST', headers: '{"X-Token":"t"}', body: '{"ds":"2026-09-15"}',
  }));

  elements.set('schedulerTaskType', field('python'));
  elements.set('schedulerPythonText', field('print("ok")'));
  assert.equal(json(editor.readTaskConfig()), json({ python_code: 'print("ok")' }));
});

test('payload carries the advanced settings and enabled flag', () => {
  elements.clear();
  elements.set('schedulerTaskType', field('sql'));
  elements.set('schedulerTaskName', field(' 每日同步 '));
  elements.set('schedulerSqlDb', field('read-a'));
  elements.set('schedulerSqlText', field('SELECT 1'));
  elements.set('schedulerScheduleType', field('daily'));
  elements.set('schedulerDailyTime', field('02:30'));
  elements.set('schedulerTimeout', field('120'));
  elements.set('schedulerRetryTimes', field('2'));
  elements.set('schedulerRetryInterval', field('5'));
  elements.set('schedulerEnabled', field('', true));
  assert.equal(json(editor.readTaskPayload()), json({
    task_name: '每日同步',
    task_type: 'sql',
    config: { target_db: 'mysql', data_source_id: 'read-a', mode: 'auto', sql_text: 'SELECT 1' },
    schedule_type: 'daily',
    schedule: { time: '02:30' },
    timeout_seconds: 120,
    retry_times: 2,
    retry_interval_seconds: 5,
    enabled: true,
  }));
});

test('client side validation mirrors the backend rules', () => {
  const base = {
    task_name: '任务', task_type: 'sql', config: { data_source_id: 'read-a', sql_text: 'SELECT 1' },
    schedule_type: 'daily', schedule: { time: '02:00' },
  };
  assert.equal(editor.validateTaskPayload(base), '');
  assert.match(editor.validateTaskPayload({ ...base, task_name: '' }), /任务名称/);
  assert.match(editor.validateTaskPayload({ ...base, config: { data_source_id: 'read-a', sql_text: '' } }), /SQL/);
  assert.match(editor.validateTaskPayload({ ...base, task_type: 'workflow', config: { workflow_id: 0, input: '{}' } }), /工作流/);
  assert.match(editor.validateTaskPayload({ ...base, task_type: 'workflow', config: { workflow_id: 3, input: '{oops}' } }), /JSON\s*对象/);
  assert.match(editor.validateTaskPayload({ ...base, task_type: 'http', config: { url: 'ftp://host/x', headers: '', method: 'GET' } }), /http/);
  assert.match(editor.validateTaskPayload({ ...base, task_type: 'http', config: { url: 'http://host/x', headers: '[1]', method: 'GET' } }), /请求头/);
  assert.equal(editor.validateTaskPayload({ ...base, task_type: 'http', config: { url: 'http://host/x', headers: '', method: 'GET' } }), '');
  assert.match(editor.validateTaskPayload({ ...base, task_type: 'python', config: { python_code: '' } }), /Python/);
  assert.equal(editor.validateTaskPayload({ ...base, task_type: 'python', config: { python_code: 'print(1)' } }), '');
  assert.match(editor.validateTaskPayload({ ...base, schedule_type: 'interval', schedule: { interval_value: 0, interval_unit: 'minute' } }), /间隔/);
  assert.match(editor.validateTaskPayload({ ...base, schedule_type: 'cron', schedule: { cron: '0 2 * *' } }), /Cron/);
  assert.equal(editor.validateTaskPayload({ ...base, schedule_type: 'cron', schedule: { cron: '0 2 * * *' } }), '');
});

test('task type badges and status labels cover every value used by the page', () => {
  assert.equal(json(Object.keys(editor.typeMeta).sort()), json(['data_integration', 'http', 'python', 'sql', 'workflow']));
  for (const kind of ['data_integration']) {
    assert.ok(schedulerStyles.includes(`.scheduler-type-badge.is-${kind} { color:`));
    assert.ok(schedulerStyles.includes(`#shell .scheduler-type-badge.is-${kind} {`));
  }
  assert.equal(editor.statusMeta.success.label, '成功');
  assert.equal(editor.statusMeta.failed.className, 'is-failed');
  assert.equal(editor.statusMeta.running.label, '执行中');
  assert.equal(editor.statusMeta.idle.className, 'is-idle');
});

test('task search matches task metadata and Python code', () => {
  editor.state.tasks = [
    { id: 1, task_name: '订单同步', task_type: 'sql', config: { sql_text: 'UPDATE orders SET synced = 1' }, schedule_type: 'daily', schedule: { time: '02:00' }, schedule_text: '每天02:00', last_run_status: 'success' },
    { id: 2, task_name: '独立脚本', task_type: 'python', config: { python_code: "print('standalone')" }, schedule_type: 'interval', schedule: { interval_value: 30, interval_unit: 'minute' }, schedule_text: '每30 分钟', last_run_status: 'idle' },
  ];
  editor.state.taskSearch = 'orders';
  assert.deepEqual(editor.filteredTasks().map(task => task.id), [1]);
  editor.state.taskSearch = 'standalone';
  assert.deepEqual(editor.filteredTasks().map(task => task.id), [2]);
  editor.state.taskSearch = '  ';
  assert.deepEqual(editor.filteredTasks().map(task => task.id), [1, 2]);
  editor.state.tasks = [];
  editor.state.taskSearch = '';
});

test('config text falls back to the workflow id when the list is missing', () => {
  assert.equal(
    editor.describeConfig({ task_type: 'workflow', config: { workflow_id: 9 }, config_text: '工作流 #9' }),
    '工作流 #9',
  );
  editor.state.workflows = [{ id: 9, name: '每日同步' }];
  assert.equal(
    editor.describeConfig({ task_type: 'workflow', config: { workflow_id: 9 }, config_text: '工作流 #9' }),
    '工作流「每日同步」',
  );
});

test('time and duration formatting stay readable', () => {
  assert.equal(editor.formatDateTime('2026-09-15T02:00:00'), '2026-09-15 02:00:00');
  assert.equal(editor.formatDateTime('2026-09-15 02:00:00', false), '2026-09-15 02:00');
  assert.equal(editor.formatDateTime(null), '—');
  assert.equal(editor.formatDuration(320), '320 ms');
  assert.equal(editor.formatDuration(1500), '1.5秒');
  assert.equal(editor.formatDuration(65000), '1分5秒');
});

test('scheduler metrics use dedicated business bitmap icons and type scale', () => {
  ['scheduler-task-total', 'scheduler-enabled', 'scheduler-executions', 'scheduler-failures'].forEach(name => {
    assert.match(schedulerTemplate, new RegExp(`manager/shared/icons/${name}\\.png`));
  });
  assert.match(schedulerStyles, /scheduler-stat strong[\s\S]*font-family: "Barlow Condensed"/);
  assert.match(schedulerStyles, /scheduler-stat strong[\s\S]*color: #0b655d/);
  assert.match(schedulerStyles, /scheduler-stat-icon img[\s\S]*width: 64px/);
});

test('scheduler metric cards stay in one column at every page width', () => {
  assert.match(schedulerStyles, /#shell \.scheduler-overview-card \.scheduler-stats\s*\{[\s\S]*grid-template-columns: minmax\(0, 1fr\)/);
  assert.match(schedulerStyles, /@media \(max-width: 1180px\)[\s\S]*#shell \.scheduler-overview-card \.scheduler-stats\s*\{[\s\S]*grid-template-columns: minmax\(0, 1fr\)/);
});

test('selected scheduler task row uses the active theme brand color', () => {
  assert.match(managerIndex, /scheduler\/scheduler\.css\?v=[^"\']+/);
  assert.match(schedulerStyles, /#shell:is\(\[data-theme="ocean"\],\s*\[data-theme="white"\]\)\s*\{[^}]*--scheduler-selection-accent:\s*#0b7273/);
  assert.match(schedulerStyles, /scheduler-table-wrap tbody tr\.is-selected\s*\{[^}]*background:\s*color-mix\(in srgb, var\(--scheduler-selection-accent, var\(--brand\)\)[^}]*box-shadow:\s*inset 3px 0 0 var\(--scheduler-selection-accent, var\(--brand\)\)/);
  assert.match(schedulerStyles, /scheduler-table-wrap tbody tr:hover\s*\{[^}]*background:\s*color-mix\(in srgb, var\(--scheduler-selection-accent, var\(--brand\)\)/);
  assert.match(schedulerStyles, /body:has\(#shell\[data-theme="midnight"\]\)[\s\S]*scheduler-table-wrap tbody tr\.is-selected\s*\{[^}]*color-mix\(in srgb, var\(--scheduler-selection-accent, var\(--brand\)\) 18%, #16233a\)/);
  assert.doesNotMatch(schedulerStyles, /scheduler-table-wrap tbody tr\.is-selected\s*\{[^}]*#4a7ce8/);
});

test('scheduler SQL editor uses dark surfaces and readable text in midnight theme', () => {
  assert.match(schedulerStyles, /body:has\(#shell\[data-theme="midnight"\]\) #shell #schedulerSqlText:not\(\.is-highlighted\)[\s\S]*?color:\s*#e8eef9[\s\S]*?background:\s*#111a2b/);
  assert.match(schedulerStyles, /body:has\(#shell\[data-theme="midnight"\]\) #shell \.scheduler-sql-editor\s*\{[^}]*background:\s*#111a2b/);
  assert.match(schedulerStyles, /body:has\(#shell\[data-theme="midnight"\]\) #shell #schedulerSqlHighlight\s*\{[^}]*color:\s*#e8eef9/);
});

test('all data management tabs share the reduced left column width', () => {
  assert.match(managerStyles, /#shell \.data-distribution-layout\s*\{[\s\S]*grid-template-columns: minmax\(320px, 0\.44fr\) minmax\(760px, 1\.56fr\)/);
});

test('scheduler toggle clicks do not trigger task-row selection before label activation', () => {
  let taskRowLookup = false;
  schedulerRowHandlers.click({ target: { closest(selector) {
    if (selector === '.scheduler-mini-switch') return {};
    if (selector === '[data-task-id]') taskRowLookup = true;
    return null;
  } } });
  assert.equal(taskRowLookup, false);
  assert.match(schedulerScript, /schedulerTaskRows'\)\?\.addEventListener\('click',[\s\S]*event\.target\.closest\('\.scheduler-mini-switch'\)\) return/);
  assert.match(schedulerScript, /schedulerTaskRows'\)\?\.addEventListener\('change',[\s\S]*toggleTask\(toggle\.dataset\.schedulerToggle, toggle\.checked\)/);
});

test('scheduler overview keeps its clock icon while the task list title has none', () => {
  assert.match(schedulerTemplate, /<h3><span aria-hidden="true"><svg viewBox="0 0 24 24"[^>]*><circle cx="12" cy="12" r="8\.5"\/><path d="M12 7v5l3\.5 2"\/><\/svg><\/span>定时调度<\/h3>/);
  assert.match(schedulerTemplate, /<h3>调度任务<\/h3>/);
  assert.doesNotMatch(schedulerTemplate, /<h3><span>⏱<\/span>调度任务<\/h3>/);
  assert.match(schedulerTemplate, /<h3>运行记录<\/h3>/);
  assert.match(schedulerTemplate, /点击任务行查看该任务的执行历史。/);
  assert.doesNotMatch(schedulerTemplate, /<h3><span>≡<\/span>运行记录<\/h3>/);
  assert.doesNotMatch(schedulerScript, /data-scheduler-action="runs"/);
  assert.match(schedulerScript, /if \(!target\) \{[\s\S]*?const row = event\.target\.closest\('\[data-task-id\]'\);[\s\S]*?if \(row\) selectTask\(row\.dataset\.taskId, row\.dataset\.strategyType\)/);
  assert.match(schedulerScript, /function selectTask\(taskId, sourceType.*\{[\s\S]*?state\.selectedStrategyType = sourceType;[\s\S]*?loadRuns\(\{ reset: true \}\);/);
});

test('scheduler task title starts at the same top inset as the data import preview title', () => {
  assert.match(schedulerStyles, /#shell \.scheduler-tasks-card\s*\{[^}]*padding:\s*20px 20px;/);
  assert.match(schedulerStyles, /#shell \.scheduler-runs-card\s*\{[^}]*padding:\s*20px 20px;/);
});

test('hovered scheduler cards rise above adjacent cards', () => {
  assert.match(schedulerStyles, /#shell \.scheduler-results-column[\s\S]*overflow: visible/);
  assert.match(schedulerStyles, /scheduler-tasks-card:hover,[^{}]*scheduler-runs-card:hover\s*\{[^}]*z-index: 1/);
  assert.match(schedulerStyles, /#shell #data-scheduler-panel:not\(\.hidden\)[\s\S]*overflow: visible/);
});

test('scheduler drawer stacking context sits above the page title while open', () => {
  assert.match(schedulerStyles, /#shell #view-data-distribution:has\(#schedulerDrawer:not\(\.hidden\)\) > \.view-title\s*\{[^}]*z-index:\s*0/);
  assert.match(schedulerStyles, /#shell #view-data-distribution:has\(#schedulerDrawer:not\(\.hidden\)\) > \.view-scroll\s*\{[^}]*z-index:\s*1/);
});

test('new task button does not add a shadow beyond the shared button style', () => {
  const createButtonRule = schedulerStyles.match(/#shell \.scheduler-overview-card #schedulerCreateTask\s*\{([^}]*)\}/);
  assert.ok(createButtonRule);
  assert.doesNotMatch(createButtonRule[1], /box-shadow\s*:/);
});

test('SQL highlighting preserves raw input, escapes markup and follows scrolling', () => {
  sandbox.window = sandbox;
  vm.runInContext(fs.readFileSync('static/manager/shared/syntax-highlight.js', 'utf8'), sandbox);
  const textarea = { value: "SELECT '<script>' AS value, 42; -- comment\n", scrollTop: 28, scrollLeft: 60, classList: { toggle() {} } };
  const highlight = { innerHTML: '', scrollTop: 0, scrollLeft: 0, hidden: true };
  elements.set('schedulerSqlText', textarea);
  elements.set('schedulerSqlHighlight', highlight);
  const original = textarea.value;
  editor.syncSqlHighlight();
  assert.equal(textarea.value, original);
  assert.match(highlight.innerHTML, /syntax-token-keyword/);
  assert.match(highlight.innerHTML, /syntax-token-string/);
  assert.match(highlight.innerHTML, /syntax-token-number/);
  assert.match(highlight.innerHTML, /syntax-token-comment/);
  assert.ok(!highlight.innerHTML.includes('<script>'));
  assert.equal(highlight.scrollTop, textarea.scrollTop);
  assert.equal(highlight.scrollLeft, textarea.scrollLeft);
  assert.equal(highlight.hidden, false);
  sandbox.managerSyntaxHighlight = undefined;
  editor.syncSqlHighlight();
  assert.equal(highlight.hidden, true);
  assert.equal(textarea.value, original);
});

test('data management tabs follow the requested order', () => {
  const template = fs.readFileSync('templates/manager/data-management.html', 'utf8');
  const tabs = [...template.matchAll(/data-data-management-tab="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(tabs, ['scheduler', 'integration', 'import', 'query', 'sql2api']);
});

elements.clear();
for (const filter of ['all', 'enabled', 'today', 'success', 'failed']) {
  const button = { dataset: { schedulerFilter: filter }, addEventListener(_, handler) { this.click = handler; },
    getAttribute(name) { return this[name]; }, setAttribute(name, value) { this[name] = value; } };
  const panel = elements.get('data-scheduler-panel') || { buttons: [], querySelectorAll() { return this.buttons; } };
  panel.buttons.push(button);
  elements.set('data-scheduler-panel', panel);
}
sandbox.bindEventsForTest();

test('metrics filter tasks and retain failures after a successful rerun', () => {
  sandbox.managerUserDisplayName = value => value;
  sandbox.api = async () => ({ runs: [] });
  editor.state.tasks = [
    { id: 1, task_type: 'sql', task_name: '核查', enabled: false, today_total: 2, today_failed: 1, last_run_status: 'failed' },
    { id: 1, task_type: 'data_integration', task_name: '同步', enabled: true, today_total: 1, today_success: 1 },
  ];
  const [all, enabled, today, success, failed] = elements.get('data-scheduler-panel').buttons;
  const breakdown = ['schedulerStatScheduled', 'schedulerStatIntegration'];
  breakdown.forEach(id => elements.set(id, {}));
  enabled.click();
  assert.deepEqual(breakdown.map(id => elements.get(id).textContent), ['1', '1']);
  assert.equal(json(editor.filteredTasks().map(task => task.task_name)), json(['同步']));
  today.click();
  assert.equal(json(editor.filteredTasks().map(task => task.task_name)), json(['核查', '同步']));
  success.click();
  assert.equal(success['aria-pressed'], 'true');
  assert.equal(json(editor.filteredTasks().map(task => task.task_name)), json(['同步']));
  failed.click();
  assert.equal(failed['aria-pressed'], 'true');
  assert.equal(json(editor.filteredTasks().map(task => task.task_name)), json(['核查']));
  editor.applyTaskSearch('同步');
  assert.equal(editor.filteredTasks().length, 0);
  assert.equal(editor.state.selectedTaskId, 0);
  all.click();
  assert.equal(editor.filteredTasks().length, 2);
  assert.equal(all['aria-pressed'], 'true');
});

async function testRunningTaskCannotBeSubmittedAgain() {
  let submissions = 0;
  let status = 'running';
  sandbox.api = async path => {
    if (path.endsWith('/run')) submissions++;
    if (path.endsWith('/query')) return { tasks: [{ id: 1, task_type: 'sql', task_name: '查询', last_run_status: status }] };
    return { runs: [] };
  };
  await editor.loadSchedulerJobs();
  assert.match(schedulerRowsMock.innerHTML, /执行中/);
  assert.match(schedulerRowsMock.innerHTML, /data-scheduler-action="run"[^>]* disabled/);
  const target = { dataset: { schedulerAction: 'run', taskId: '1' } };
  await schedulerRowHandlers.click({ target: { closest: () => target } });
  assert.equal(submissions, 0);
  status = 'success';
  await editor.loadSchedulerJobs({ silent: true });
  assert.match(schedulerRowsMock.innerHTML, /成功/);
  assert.doesNotMatch(schedulerRowsMock.innerHTML, /data-scheduler-action="run"[^>]* disabled/);
  tests++;
  console.log('PASS running scheduler task blocks repeat execution until it finishes');
}

async function testStrategyHistorySelection() {
  const calls = [];
  sandbox.managerUserDisplayName = value => value;
  sandbox.api = async (path, options) => {
    calls.push({ path, options });
    return { runs: [{ id: 1, status: 'failed', trigger_type: 'schedule', duration_ms: 1500, message: '写入失败' }] };
  };
  const rows = {};
  elements.set('schedulerRunRows', rows);
  editor.state.tasks = [
    { id: 1, task_type: 'sql', task_name: '查询' },
    { id: 1, task_type: 'data_integration', task_name: '集成', last_run_at: '2026-11-18 09:00:00', last_run_duration_ms: 1500 },
  ];
  for (const kind of ['data_integration']) {
    await editor.selectTask(1, kind);
    assert.match(calls.at(-1).path, new RegExp(`/strategies/${kind}/1/runs$`));
    assert.equal(calls.at(-1).options.method, 'POST');
    assert.match(rows.innerHTML, /写入失败/);
    assert.match(rows.innerHTML, /<td>1\.5秒<\/td>/);
    assert.match(schedulerRowsMock.innerHTML, /1\.5秒 ·/);
    assert.match(schedulerRowsMock.innerHTML, new RegExp(`data-strategy-type="${kind}" class="is-selected"`));
  }
  tests++;
  console.log('PASS same-ID strategies load their own failure history');
}

async function testStrategyStatusRefresh() {
  let status = 'running';
  let timer;
  let runCalls = 0;
  const nodes = new Map();
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {
      classList: { contains: name => name === 'active' || (name === 'hidden' && id !== visiblePanel), toggle() {}, add() {} },
      addEventListener(name, handler) { this[name] = handler; },
      dataset: {}, toggleAttribute() {}, setAttribute() {},
    });
    return nodes.get(id);
  };
  let visiblePanel;
  const env = vm.createContext({
    $: node, document: { querySelector: selector => selector === '#dataIntegrationStrategyRows' ? node('dataIntegrationStrategyRows') : null, querySelectorAll: () => [] },
    MutationObserver: class { observe() {} },
    managerUserDisplayName: value => value, escapeHtml: value => String(value ?? ''),
    uiConfirm: async () => true,
    api: async path => {
      if (path.endsWith('/run')) { runCalls++; throw new Error('unexpected repeat submission'); }
      return { strategies: [{ id: 1, strategy_name: '测试', last_run_status: status, enabled: true }] };
    },
    setTimeout: callback => { timer = callback; return 1; },
    clearTimeout() {}, window: {},
  });
  // Skip time-picker initialization; its DOM is unrelated to the strategy lists.
  const strategySource = fs.readFileSync('static/manager/data-management/strategies.js', 'utf8')
    .replace(/^initDataTimePicker\('dataIntegration'\);$/m, '');
  vm.runInContext(strategySource, env);

  for (const [kind, prefix, runAttr, dataKey] of [
    ['integration', 'dataIntegration', 'data-integration-run', 'integrationRun'],
  ]) {
    visiblePanel = `data-${kind}-panel`;
    status = 'running';
    await env[`load${prefix[0].toUpperCase()}${prefix.slice(1)}`](true);
    const rows = node(`${prefix}StrategyRows`);
    assert.match(rows.innerHTML, /执行中/);
    assert.match(rows.innerHTML, new RegExp(`${runAttr}[^>]* disabled`));
    const staleButton = { dataset: { [dataKey]: '1' } };
    await rows.click({ target: { closest: selector => selector === `[${runAttr}]` ? staleButton : null } });
    assert.equal(runCalls, 0);
    status = 'success';
    env.scheduleDataTaskRefresh();
    await timer();
    assert.doesNotMatch(rows.innerHTML, /执行中/);
    assert.match(rows.innerHTML, new RegExp(`${runAttr}="1">执行`));
    tests++;
    console.log(`PASS ${kind} refresh shows running, blocks repeat submissions, and restores execution after completion`);
  }
}

testStrategyHistorySelection().then(testRunningTaskCannotBeSubmittedAgain).then(testStrategyStatusRefresh).then(() => console.log(`\n${tests} tests passed`)).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
