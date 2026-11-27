(function () {
  const typeMeta = {
    sql: { label: 'SQL / 存储过程', short: 'SQL' },
    workflow: { label: '工作流', short: '工作流' },
    http: { label: 'HTTP接口', short: '接口' },
    python: { label: 'Python脚本', short: 'Python' },
    data_integration: { label: '数据集成', short: '数据集成', tab: 'integration' },
  };
  const statusMeta = {
    idle: { label: '待执行', className: 'is-idle' },
    running: { label: '执行中', className: 'is-running' },
    success: { label: '成功', className: 'is-success' },
    failed: { label: '失败', className: 'is-failed' },
    stopping: { label: '停止中', className: 'is-running' },
    cancelled: { label: '已停止', className: 'is-idle' },
  };
  const triggerMeta = { schedule: '定时', manual: '手动', legacy: '未记录' };
  const weekdayNames = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const state = {
    tasks: [], workflows: [], summary: {}, selectedTaskId: 0, selectedStrategyType: '', runs: [], runLimit: 20,
    runsHasMore: false, editingId: 0, taskSearch: '', taskFilter: 'all', runPollTimer: null, runPollCount: 0, previewTimer: null, loading: false,
  };
  const submittingTasks = new Set();
  const fieldValue = (id, fallback = '') => $(id)?.value ?? fallback;
  const numberValue = (id, fallback) => { const value = Number(fieldValue(id, fallback)); return Number.isFinite(value) ? value : fallback; };
  const payloadText = (id) => String(fieldValue(id)).trim();

  const formatDateTime = (value, withSeconds = true) => {
    if (!value) return '—';
    const text = String(value).replace('T', ' ');
    return withSeconds ? text.slice(0, 19) : text.slice(0, 16);
  };
  const formatDuration = (ms) => {
    const value = Number(ms) || 0;
    if (value < 1000) return `${value} ms`;
    if (value < 60000) return `${(value / 1000).toFixed(1)}秒`;
    const minutes = Math.floor(value / 60000);
    return `${minutes}分${Math.round((value % 60000) / 1000)}秒`;
  };
  const strategyTab = (taskType) => typeMeta[taskType]?.tab;
  const strategyType = (task) => strategyTab(task?.task_type) ? task.task_type : '';
  const taskById = (id, sourceType = '') => state.tasks.find(
    task => Number(task.id) === Number(id) && strategyType(task) === sourceType
  ) || null;
  const selectedTask = () => taskById(state.selectedTaskId, state.selectedStrategyType);
  const normalizeSearchText = (value) => String(value ?? '').trim().toLocaleLowerCase();

  const taskFilters = {
    all: () => true,
    enabled: task => task.enabled,
    today: task => task.today_total > 0,
    success: task => task.today_success > 0,
    failed: task => task.today_failed > 0,
  };
  const filterEmptyText = { enabled: '暂无已启用任务。', today: '今天暂无执行记录。', success: '今天暂无成功任务。', failed: '今天暂无失败任务。' };

  function filteredTasks() {
    const query = normalizeSearchText(state.taskSearch);
    return state.tasks.filter(task => {
      if (!taskFilters[state.taskFilter](task)) return false;
      if (!query) return true;
      const type = typeMeta[task.task_type] || {};
      const status = statusOf(task.last_run_status);
      const searchable = [
        task.task_name,
        task.task_type,
        type.label,
        type.short,
        describeConfig(task),
        task.schedule_text,
        describeSchedule(task.schedule_type, task.schedule),
        status.label,
        task.created_by,
        task.last_run_message,
        JSON.stringify(task.config || {}),
      ].join(' ');
      return normalizeSearchText(searchable).includes(query);
    });
  }

  // 后端已返回 schedule_text，这里只是编辑时的本地兜底展示。
  function describeSchedule(type, schedule) {
    schedule = schedule || {};
    if (type === 'interval') {
      const unit = { second: '秒', minute: '分钟', hour: '小时', day: '天' }[schedule.interval_unit] || '分钟';
      return `每${schedule.interval_value} ${unit}`;
    }
    if (type === 'daily') return `每天${schedule.time || ''}`;
    if (type === 'weekly') return `每${weekdayNames[(schedule.weekday || 1) - 1] || ''} ${schedule.time || ''}`;
    if (type === 'monthly') return `每月${schedule.month_day || 1}日${schedule.time || ''}`;
    if (type === 'cron') return `Cron ${schedule.cron || ''}`;
    return '未配置';
  }

  function describeConfig(task) {
    const config = task.config || {};
    if (task.task_type === 'sql') {
      const sql = String(config.sql_text || '').split(/\s+/).join(' ');
      const target = 'MySQL';
      return `${target} · ${sql.length > 70 ? `${sql.slice(0, 70)}…` : sql}`;
    }
    if (task.task_type === 'workflow') {
      const workflow = state.workflows.find(item => Number(item.id) === Number(config.workflow_id));
      return workflow ? `工作流「${workflow.name}」` : `工作流 #${config.workflow_id}`;
    }
    if (task.task_type === 'http') return `${config.method || 'GET'} ${config.url || ''}`;
    if (task.task_type === 'python') return 'Python脚本（独立进程）';
    if (strategyType(task)) return task.config_text || '';
    return task.config_text || '';
  }

  function readScheduleFields() {
    const scheduleType = fieldValue('schedulerScheduleType', 'interval');
    if (scheduleType === 'interval') {
      return { schedule_type: scheduleType, schedule: { interval_value: numberValue('schedulerIntervalValue', 30), interval_unit: fieldValue('schedulerIntervalUnit', 'minute') } };
    }
    if (scheduleType === 'cron') return { schedule_type: scheduleType, schedule: { cron: payloadText('schedulerCron') } };
    if (scheduleType === 'daily') return { schedule_type: scheduleType, schedule: { time: fieldValue('schedulerDailyTime', '02:00') } };
    if (scheduleType === 'weekly') {
      return { schedule_type: scheduleType, schedule: { weekday: numberValue('schedulerWeekday', 1), time: fieldValue('schedulerDailyTime', '09:00') } };
    }
    return { schedule_type: scheduleType, schedule: { month_day: numberValue('schedulerMonthDay', 1), time: fieldValue('schedulerDailyTime', '03:00') } };
  }

  function readTaskConfig() {
    const type = fieldValue('schedulerTaskType', 'sql');
    if (type === 'sql') {
      return { target_db: 'mysql', data_source_id: fieldValue('schedulerSqlDb', ''), mode: fieldValue('schedulerSqlMode', 'auto'), sql_text: payloadText('schedulerSqlText') };
    }
    if (type === 'workflow') {
      return { workflow_id: numberValue('schedulerWorkflowId', 0), input: payloadText('schedulerWorkflowInput') || '{}' };
    }
    if (type === 'python') return { python_code: payloadText('schedulerPythonText') };
    return {
      url: payloadText('schedulerHttpUrl'),
      method: fieldValue('schedulerHttpMethod', 'GET'),
      headers: payloadText('schedulerHttpHeaders'),
      body: fieldValue('schedulerHttpBody'),
    };
  }

  function readTaskPayload() {
    const schedule = readScheduleFields();
    return {
      task_name: payloadText('schedulerTaskName'),
      task_type: fieldValue('schedulerTaskType', 'sql'),
      config: readTaskConfig(),
      schedule_type: schedule.schedule_type,
      schedule: schedule.schedule,
      timeout_seconds: numberValue('schedulerTimeout', 300),
      retry_times: numberValue('schedulerRetryTimes', 0),
      retry_interval_seconds: numberValue('schedulerRetryInterval', 10),
      enabled: Boolean($('schedulerEnabled')?.checked),
    };
  }

  const isJsonObject = (raw) => {
    if (!raw) return true;
    try {
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed);
    } catch (error) {
      return false;
    }
  };

  function validateTaskPayload(payload) {
    if (!payload.task_name) return '请填写任务名称';
    if (payload.task_type === 'sql' && !payload.config.data_source_id) return '请选择业务数据源';
    if (payload.task_type === 'sql' && !payload.config.sql_text) return '请填写要执行的SQL';
    if (payload.task_type === 'workflow') {
      if (!payload.config.workflow_id) return '请选择要执行的工作流';
      if (!isJsonObject(String(payload.config.input || '').trim())) return '工作流入参必须是JSON对象，例如 {"question": "你好"}';
    }
    if (payload.task_type === 'http') {
      if (!/^https?:\/\/[^\s]+$/i.test(payload.config.url)) return '接口地址必须是完整的http/https地址';
      if (!isJsonObject(String(payload.config.headers || '').trim())) return '请求头必须是JSON对象，例如 {"Content-Type": "application/json"}';
    }
    if (payload.task_type === 'python') {
      if (!String(payload.config.python_code || '').trim()) return '请填写要执行的Python代码';
      if (String(payload.config.python_code).length > 50000) return 'Python代码不能超过50000个字符';
    }
    if (payload.schedule_type === 'interval' && !(payload.schedule.interval_value > 0)) return '间隔时长必须是大于0的整数';
    if (payload.schedule_type === 'cron' && payload.schedule.cron.split(/\s+/).filter(Boolean).length !== 5) return 'Cron表达式必须是5段：分钟 小时 日 月 星期';
    return '';
  }

  const escapeText = (value) => (typeof escapeHtml === 'function' ? escapeHtml(value) : String(value ?? ''));
  const statusOf = (status) => statusMeta[status] || { label: status || '待执行', className: 'is-idle' };

  function setStat(id, value) {
    const node = $(id);
    if (node) node.textContent = String(value ?? 0);
  }

  let statSelectionMotion;

  function slideStatSelection(previous, selected) {
    if (!selected?.animate) return;
    const from = (statSelectionMotion?.indicator || previous)?.getBoundingClientRect();
    statSelectionMotion?.animation.cancel();
    statSelectionMotion?.clear();
    const to = selected.getBoundingClientRect();
    if (!from?.height || !to.height ||
        window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    const list = selected.parentElement;
    const origin = list.getBoundingClientRect();
    const indicator = document.createElement('span');
    indicator.className = 'scheduler-stat-selection';
    indicator.setAttribute('aria-hidden', 'true');
    Object.assign(indicator.style, {
      left: `${to.left - origin.left + list.scrollLeft}px`,
      top: `${to.top - origin.top + list.scrollTop}px`,
      width: `${to.width}px`,
      height: `${to.height}px`,
      borderRadius: getComputedStyle(selected).borderRadius,
    });
    list.append(indicator);
    selected.classList.add('is-selection-moving');
    const offset = from.top - to.top;
    const animation = indicator.animate([
      { transform: `translateY(${offset}px)`, easing: 'cubic-bezier(.2, .7, .3, 1)' },
      { transform: 'translateY(0)' },
    ], { duration: 360 });
    const clear = () => {
      indicator.remove();
      selected.classList.remove('is-selection-moving');
      statSelectionMotion = null;
    };
    statSelectionMotion = { indicator, animation, clear };
    animation.onfinish = clear;
  }

  function renderStats() {
    const tasks = filteredTasks();
    const enabled = state.tasks.filter(task => task.enabled).length;
    const integration = state.tasks.filter(task => task.task_type === 'data_integration').length;
    setStat('schedulerStatTotal', state.tasks.length);
    setStat('schedulerStatScheduled', state.tasks.length - integration);
    setStat('schedulerStatIntegration', integration);
    setStat('schedulerStatEnabled', enabled);
    setStat('schedulerStatToday', state.summary.today_total || 0);
    setStat('schedulerStatSuccess', state.summary.today_success || 0);
    setStat('schedulerStatFailed', state.summary.today_failed || 0);
    const buttons = Array.from($('data-scheduler-panel')?.querySelectorAll('[data-scheduler-filter]') || []);
    const previous = buttons.find(button => button.getAttribute('aria-pressed') === 'true');
    const selected = buttons.find(button => button.dataset.schedulerFilter === state.taskFilter);
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button === selected)));
    if (previous && previous !== selected) slideStatSelection(previous, selected);
    const count = $('schedulerTaskCount');
    if (count) count.textContent = state.taskSearch.trim() || state.taskFilter !== 'all'
      ? `${tasks.length} / ${state.tasks.length}条`
      : `${state.tasks.length}条`;
  }

  function renderTasks() {
    const rows = $('schedulerTaskRows');
    if (!rows) return;
    renderStats();
    const tasks = filteredTasks();
    if (!tasks.length) {
      const query = state.taskSearch.trim();
      rows.innerHTML = query
        ? `<tr><td colspan="7" class="data-table-empty">未找到与“${escapeText(query)}”匹配的调度任务。</td></tr>`
        : `<tr><td colspan="7" class="data-table-empty">${filterEmptyText[state.taskFilter] || '暂无调度任务，点击「新建任务」开始配置。'}</td></tr>`;
      return;
    }
    rows.innerHTML = tasks.map(task => {
      const type = typeMeta[task.task_type] || { label: task.task_type, short: task.task_type };
      const sourceType = strategyType(task);
      const running = task.last_run_status === 'running' || (!sourceType && submittingTasks.has(Number(task.id)));
      const status = statusOf(running ? 'running' : task.last_run_status);
      const canManage = Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && (managerCurrentUser.is_admin || task.created_by === managerCurrentUser.username));
      const creator = `创建：${escapeText(managerUserDisplayName(task.created_by || '—'))}`;
      const meta = sourceType ? creator : `${creator} · 累计${task.run_count || 0}次 / 失败${task.fail_count || 0}次`;
      const attempt = sourceType ? '' : `<small class="scheduler-task-meta">超时${task.timeout_seconds}秒${task.retry_times ? ` · 重试${task.retry_times}次` : ''}</small>`;
      const duration = task.last_run_duration_ms == null ? '' : `${formatDuration(task.last_run_duration_ms)} · `;
      return `<tr data-task-id="${task.id}" data-strategy-type="${sourceType}" class="${task === selectedTask() ? 'is-selected' : ''}">
        <td><strong class="scheduler-task-name">${escapeText(task.task_name)}</strong><small class="scheduler-task-meta">${meta}</small></td>
        <td><span class="scheduler-type-badge is-${escapeText(task.task_type)}">${escapeText(type.short)}</span><small class="scheduler-task-config" title="${escapeText(describeConfig(task))}">${escapeText(describeConfig(task))}</small></td>
        <td><span class="scheduler-schedule">${escapeText(task.schedule_text || describeSchedule(task.schedule_type, task.schedule))}</span>${attempt}</td>
        <td><span class="scheduler-status ${status.className}">${escapeText(status.label)}</span><small class="scheduler-task-meta">${task.enabled ? '已启用' : '已停用'}</small></td>
        <td>${formatDateTime(task.last_run_at)}<small class="scheduler-task-meta" title="${escapeText(task.last_run_message || '')}">${task.last_run_at ? `${duration}${escapeText(String(task.last_run_message || '').slice(0, 24))}` : '尚未执行'}</small></td>
        <td>${task.enabled ? formatDateTime(task.next_run_at, false) : '—'}</td>
        <td class="scheduler-col-actions">${sourceType ? `<div class="scheduler-row-actions">
          <button type="button" class="scheduler-mini-btn" data-scheduler-action="source" data-source-tab="${strategyTab(sourceType)}">打开配置</button>
        </div>` : `<div class="scheduler-row-actions" ${canManage ? '' : 'data-manager-permission="无权操作该任务，仅创建者或管理员可操作" aria-disabled="true"'}>
          <button type="button" class="scheduler-mini-btn" data-scheduler-action="run" data-task-id="${task.id}"${running ? ' disabled' : ''}>执行</button>
          <button type="button" class="scheduler-mini-btn" data-scheduler-action="edit" data-task-id="${task.id}">编辑</button>
          <button type="button" class="scheduler-mini-btn is-danger" data-scheduler-action="delete" data-task-id="${task.id}">删除</button>
          <label class="scheduler-mini-switch" title="${task.enabled ? '停用任务' : '启用任务'}">
            <input type="checkbox" data-scheduler-toggle="${task.id}" ${task.enabled ? 'checked' : ''} aria-label="启用任务">
            <i></i>
          </label>
        </div>`}</td>
      </tr>`;
    }).join('');
  }

  function applyTaskSearch(value) {
    state.taskSearch = value;
    return syncFilteredTasks();
  }

  function syncFilteredTasks() {
    const tasks = filteredTasks();
    if (tasks.includes(selectedTask())) {
      renderTasks();
      return;
    }
    return selectTask(tasks[0]?.id || 0, strategyType(tasks[0]));
  }

  function renderRuns() {
    const rows = $('schedulerRunRows');
    if (!rows) return;
    const task = selectedTask();
    const hint = $('schedulerRunsHint');
    if (hint) {
      hint.textContent = task
        ? `任务「${task.task_name}」的最近执行记录。${task.schedule_text ? `调度规则：${task.schedule_text}。` : ''}`
        : '点击任务行查看执行历史。';
    }
    if (!task) {
      rows.innerHTML = '<tr><td colspan="6" class="data-table-empty">尚未选择任务</td></tr>';
      return;
    }
    if (!state.runs.length) {
      rows.innerHTML = '<tr><td colspan="6" class="data-table-empty">该任务还没有执行记录</td></tr>';
      return;
    }
    rows.innerHTML = state.runs.map(run => {
      const status = statusOf(run.status);
      const trigger = triggerMeta[run.trigger_type] || run.trigger_type;
      const who = run.trigger_type === 'manual' && run.triggered_by ? ` · ${escapeText(run.triggered_by)}` : '';
      return `<tr>
        <td>${formatDateTime(run.started_at)}</td>
        <td><span class="scheduler-trigger ${run.trigger_type === 'manual' ? 'is-manual' : ''}">${escapeText(trigger)}</span>${who ? `<small class="scheduler-task-meta">${escapeText(run.triggered_by)}</small>` : ''}</td>
        <td><span class="scheduler-status ${status.className}">${escapeText(status.label)}</span></td>
        <td>${run.status === 'running' || run.duration_ms == null ? '—' : formatDuration(run.duration_ms)}</td>
        <td class="scheduler-run-message" title="${escapeText(run.message || '')}">${escapeText(run.message || '')}</td>
        <td class="scheduler-col-actions"><button type="button" class="scheduler-mini-btn" data-scheduler-action="run-detail" data-run-id="${run.id}">详情</button></td>
      </tr>`;
    }).join('');
  }

  function hasRunningRun() {
    return state.runs.some(run => run.status === 'running');
  }

  function stopRunPolling() {
    if (state.runPollTimer) clearTimeout(state.runPollTimer);
    state.runPollTimer = null;
  }

  function scheduleRunPolling() {
    stopRunPolling();
    if (!hasRunningRun() || state.runPollCount >= 100) return;
    state.runPollTimer = setTimeout(async () => {
      state.runPollCount += 1;
      await loadRuns({ silent: true, polling: true });
      if (hasRunningRun()) scheduleRunPolling();
    }, 2000);
  }

  async function loadSchedulerJobs({ silent = false } = {}) {
    if (!$('schedulerTaskRows') || state.loading) return;
    state.loading = true;
    try {
      const [taskData, optionData] = await Promise.all([
        api('/myai/apijson/manager/scheduler/tasks/query', {
          method: 'POST', body: JSON.stringify({ include_strategies: true }),
          headers: { 'X-Manager-Activity': silent ? '0' : '1' },
        }),
        silent ? null : api('/myai/apijson/manager/scheduler/options'),
      ]);
      const tasks = Array.isArray(taskData.tasks) ? taskData.tasks : [];
      const summary = taskData.summary || {};
      if (silent && JSON.stringify(tasks) === JSON.stringify(state.tasks) &&
          JSON.stringify(summary) === JSON.stringify(state.summary)) return;
      const previousTask = selectedTask();
      state.tasks = tasks;
      state.summary = summary;
      if (silent) {
        await syncFilteredTasks();
        if (previousTask?.id === selectedTask()?.id &&
            strategyType(previousTask) === state.selectedStrategyType &&
            previousTask?.last_run_status !== selectedTask()?.last_run_status) {
          await loadRuns({ silent: true, polling: true });
        }
        return;
      }
      state.workflows = Array.isArray(optionData.workflows) ? optionData.workflows : [];
      const visibleTasks = filteredTasks();
      if (!visibleTasks.includes(selectedTask())) {
        state.selectedTaskId = Number(visibleTasks[0]?.id || 0);
        state.selectedStrategyType = strategyType(visibleTasks[0]);
        state.runs = [];
        state.runsHasMore = false;
        $('schedulerRunDetailWrap')?.classList.add('hidden');
      }
      fillWorkflowOptions();
      renderTasks();
      if (state.selectedTaskId) await loadRuns();
      else renderRuns();
    } catch (error) {
      const rows = $('schedulerTaskRows');
      if (rows && !silent) rows.innerHTML = `<tr><td colspan="7" class="data-table-empty">读取调度任务失败：${escapeText(error.message)}</td></tr>`;
    } finally {
      state.loading = false;
    }
  }

  let runsRequest = 0;
  let runsPending = false;

  async function loadRuns({ reset = true, silent = false, polling = false } = {}) {
    if ((!reset || polling) && runsPending) return;
    const request = ++runsRequest;
    const taskId = state.selectedTaskId;
    const sourceType = state.selectedStrategyType;
    const status = $('schedulerRunsStatus');
    const scroll = $('schedulerRunsScroll');
    runsPending = Boolean(taskId);
    if (status) status.textContent = reset ? '' : '正在加载更早的运行记录…';
    if (!taskId) { renderRuns(); return; }
    if (reset && !polling) {
      state.runPollCount = 0;
      if (scroll) scroll.scrollTop = 0;
    }
    const offset = reset ? 0 : state.runs.length;
    try {
      const data = sourceType ? await api(`/myai/apijson/manager/scheduler/strategies/${sourceType}/${taskId}/runs`, {
        method: 'POST',
        body: JSON.stringify({ limit: state.runLimit, offset }),
        headers: { 'X-Manager-Activity': silent ? '0' : '1' },
      }) : await api(`/myai/apijson/manager/scheduler/tasks/${taskId}/runs?limit=${state.runLimit}&offset=${offset}`, { headers: { 'X-Manager-Activity': silent ? '0' : '1' } });
      if (request !== runsRequest || taskId !== state.selectedTaskId || sourceType !== state.selectedStrategyType) return;
      const runs = Array.isArray(data.runs) ? data.runs : [];
      const previous = state.runs;
      const combined = polling ? [...runs, ...previous] : reset ? runs : [...previous, ...runs];
      const unique = new Map();
      for (const run of combined) {
        if (!unique.has(run.id)) unique.set(run.id, run);
      }
      state.runs = [...unique.values()];
      if (!polling || previous.length <= state.runLimit) state.runsHasMore = Boolean(data.has_more);
      if (status) status.textContent = '';
      renderRuns();
      scheduleRunPolling();
    } catch (error) {
      if (request === runsRequest && taskId === state.selectedTaskId && !silent && status) {
        status.textContent = `读取运行记录失败：${error.message}`;
      }
    } finally {
      if (request === runsRequest) runsPending = false;
    }
  }

  function fillWorkflowOptions() {
    const select = $('schedulerWorkflowId');
    if (!select) return;
    const current = select.value;
    if (!state.workflows.length) {
      select.innerHTML = '<option value="">暂无可用工作流</option>';
      return;
    }
    select.innerHTML = state.workflows
      .map(item => `<option value="${item.id}">${escapeText(item.name)}（#${item.id}）</option>`)
      .join('');
    if (state.workflows.some(item => String(item.id) === String(current))) select.value = current;
  }

  // ---------------- 编辑抽屉 ----------------

  function syncSqlHighlight() {
    const textarea = $('schedulerSqlText'), highlight = $('schedulerSqlHighlight');
    if (!textarea || !highlight) return;
    const enabled = typeof window.managerSyntaxHighlight === 'function';
    highlight.hidden = !enabled;
    textarea.classList.toggle('is-highlighted', enabled);
    if (!enabled) return;
    highlight.innerHTML = window.managerSyntaxHighlight(`${textarea.value}\n`, 'sql');
    highlight.scrollTop = textarea.scrollTop;
    highlight.scrollLeft = textarea.scrollLeft;
  }

  function applyTypeFields() {
    const type = fieldValue('schedulerTaskType', 'sql');
    [['schedulerSqlFields', 'sql'], ['schedulerWorkflowFields', 'workflow'], ['schedulerHttpFields', 'http'], ['schedulerPythonFields', 'python']]
      .forEach(([id, name]) => $(id)?.classList.toggle('hidden', name !== type));
  }

  function applyScheduleFields(scheduleType) {
    const type = scheduleType || fieldValue('schedulerScheduleType', 'interval');
    $('schedulerIntervalField')?.classList.toggle('hidden', type !== 'interval');
    $('schedulerTimeField')?.classList.toggle('hidden', !['daily', 'weekly', 'monthly'].includes(type));
    $('schedulerWeekdayField')?.classList.toggle('hidden', type !== 'weekly');
    $('schedulerMonthDayField')?.classList.toggle('hidden', type !== 'monthly');
    $('schedulerCronField')?.classList.toggle('hidden', type !== 'cron');
  }

  function fillTaskForm(task) {
    const config = task?.config || {};
    $('schedulerTaskName').value = task?.task_name || '';
    $('schedulerTaskType').value = task?.task_type || 'sql';
    $('schedulerEnabled').checked = task ? Boolean(task.enabled) : true;
    syncEnabledText();
    $('schedulerSqlDb').value = config.data_source_id || '';
    $('schedulerSqlMode').value = config.mode || 'auto';
    $('schedulerSqlText').value = config.sql_text || '';
    syncSqlHighlight();
    $('schedulerWorkflowInput').value = task && task.task_type === 'workflow'
      ? JSON.stringify(config.input ?? {}, null, 2)
      : '{}';
    $('schedulerHttpMethod').value = config.method || 'GET';
    $('schedulerHttpUrl').value = config.url || '';
    $('schedulerHttpHeaders').value = config.headers && Object.keys(config.headers).length
      ? JSON.stringify(config.headers, null, 2)
      : '';
    $('schedulerHttpBody').value = typeof config.body === 'string' ? config.body : '';
    $('schedulerPythonText').value = config.python_code || '';
    const schedule = task?.schedule || {};
    const scheduleType = task?.schedule_type || 'interval';
    $('schedulerScheduleType').value = scheduleType;
    $('schedulerIntervalValue').value = schedule.interval_value ?? 30;
    $('schedulerIntervalUnit').value = schedule.interval_unit || 'minute';
    $('schedulerWeekday').value = String(schedule.weekday ?? 1);
    $('schedulerMonthDay').value = schedule.month_day ?? 1;
    $('schedulerCron').value = schedule.cron || '';
    if (typeof initDataTimePicker === 'function') initDataTimePicker('scheduler');
    const time = schedule.time || (scheduleType === 'daily' ? '02:00' : scheduleType === 'weekly' ? '09:00' : '03:00');
    if (typeof setDataTimeValue === 'function') setDataTimeValue('scheduler', time);
    $('schedulerTimeout').value = task?.timeout_seconds ?? 300;
    $('schedulerRetryTimes').value = task?.retry_times ?? 0;
    $('schedulerRetryInterval').value = task?.retry_interval_seconds ?? 10;
    if (task && task.task_type === 'workflow') $('schedulerWorkflowId').value = String(config.workflow_id ?? '');
    setFormError('');
    applyTypeFields();
    applyScheduleFields(scheduleType);
  }

  function syncEnabledText() {
    const enabled = Boolean($('schedulerEnabled')?.checked);
    const text = $('schedulerEnabledText');
    if (text) text.textContent = enabled ? '已启用' : '已停用';
    $('schedulerEnabledText')?.classList.toggle('is-off', !enabled);
  }

  function setFormError(message) {
    const node = $('schedulerFormError');
    if (!node) return;
    node.textContent = message || '';
    node.classList.toggle('hidden', !message);
  }

  async function openSchedulerDrawer(task) {
    const selector = $('schedulerSqlDb');
    try {
      const lists = await Promise.all(['scheduler', 'scheduler-write'].map(purpose =>
        api('/myai/apijson/manager/connections/data-source/options', {
          method: 'POST', body: JSON.stringify({purpose}),
        })));
      const sources = new Map(lists.flatMap(list => list.items.map(item => [item.id, item.name])));
      selector.replaceChildren(new Option('请选择业务数据源', ''),
        ...Array.from(sources, ([id, name]) => new Option(name, id)));
    } catch (error) {
      selector.replaceChildren(new Option('数据源加载失败', ''));
    }
    state.editingId = task ? Number(task.id) : 0;
    const title = $('schedulerDrawerTitle');
    if (title) title.textContent = task ? `编辑任务 · ${task.task_name}` : '新建定时任务';
    fillTaskForm(task || null);
    $('schedulerDrawer')?.classList.remove('hidden');
    updateSchedulePreview();
    $('schedulerTaskName')?.focus();
  }

  function closeSchedulerDrawer() {
    $('schedulerDrawer')?.classList.add('hidden');
    $('schedulerTimeMenu')?.classList.add('hidden');
    state.editingId = 0;
  }

  async function updateSchedulePreview() {
    const preview = $('schedulerPreviewTimes');
    if (!preview) return;
    const fields = readScheduleFields();
    try {
      const data = await api('/myai/apijson/manager/scheduler/preview', {
        method: 'POST',
        body: JSON.stringify({ schedule_type: fields.schedule_type, schedule: fields.schedule }),
      });
      const times = Array.isArray(data.next_run_times) ? data.next_run_times : [];
      preview.textContent = times.length ? times.map(item => formatDateTime(item, false)).join('　·　') : '—';
      preview.classList.remove('is-error');
    } catch (error) {
      preview.textContent = error.message;
      preview.classList.add('is-error');
    }
  }

  function queueSchedulePreview() {
    if (state.previewTimer) clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(updateSchedulePreview, 260);
  }

  async function saveSchedulerTask() {
    const payload = readTaskPayload();
    const problem = validateTaskPayload(payload);
    if (problem) { setFormError(problem); return; }
    setFormError('');
    const button = $('schedulerSaveBtn');
    if (button) { button.disabled = true; button.textContent = '保存中…'; }
    try {
      if (state.editingId) {
        await api(`/myai/apijson/manager/scheduler/tasks/${state.editingId}`, { method: 'PUT', body: JSON.stringify(payload) });
      } else {
        await api('/myai/apijson/manager/scheduler/tasks', { method: 'POST', body: JSON.stringify(payload) });
      }
      closeSchedulerDrawer();
      await loadSchedulerJobs();
    } catch (error) {
      setFormError(error.message);
    } finally {
      if (button) { button.disabled = false; button.textContent = '保存任务'; }
    }
  }

  // ---------------- 行操作 ----------------

  async function runTaskNow(taskId) {
    const task = taskById(taskId);
    const id = Number(taskId);
    if (!task || task.last_run_status === 'running' || submittingTasks.has(id)) return;
    submittingTasks.add(id);
    renderTasks();
    try {
      await api(`/myai/apijson/manager/scheduler/tasks/${taskId}/run`, { method: 'POST', body: '{}' });
      const current = taskById(taskId);
      if (current) current.last_run_status = 'running';
      await selectTask(taskId);
    } catch (error) {
      uiAlert(`执行失败：${error.message}`);
    } finally {
      submittingTasks.delete(id);
      await loadSchedulerJobs({ silent: true });
      renderTasks();
    }
  }

  async function toggleTask(taskId, enabled) {
    try {
      await api(`/myai/apijson/manager/scheduler/tasks/${taskId}/enabled`, { method: 'POST', body: JSON.stringify({ enabled }) });
      await loadSchedulerJobs();
    } catch (error) {
      uiAlert(`操作失败：${error.message}`);
      await loadSchedulerJobs();
    }
  }

  async function deleteTask(taskId) {
    const task = taskById(taskId);
    if (!task) return;
    const confirmed = await uiConfirm(`确定删除任务「${task.task_name}」及其运行记录吗？该操作不可恢复。`);
    if (!confirmed) return;
    try {
      await api(`/myai/apijson/manager/scheduler/tasks/${taskId}`, { method: 'DELETE' });
      if (selectedTask() === task) { state.selectedTaskId = 0; state.runs = []; }
      await loadSchedulerJobs();
    } catch (error) {
      uiAlert(`删除失败：${error.message}`);
    }
  }

  async function showRunDetail(runId) {
    const wrap = $('schedulerRunDetailWrap');
    try {
      const task = selectedTask();
      const run = strategyType(task)
        ? state.runs.find(item => String(item.id) === String(runId))
        : (await api(`/myai/apijson/manager/scheduler/runs/${runId}`)).run;
      if (!run || task !== selectedTask()) return;
      const status = statusOf(run.status);
      const meta = [
        `状态：${status.label}`,
        `触发：${triggerMeta[run.trigger_type] || run.trigger_type}${run.triggered_by ? ` · ${run.triggered_by}` : ''}`,
        `开始：${formatDateTime(run.started_at)}`,
        `结束：${formatDateTime(run.finished_at)}`,
        `耗时：${run.status === 'running' || run.duration_ms == null ? '—' : formatDuration(run.duration_ms)}`,
      ].join('　|　');
      const title = $('schedulerRunDetailTitle');
      if (title) title.textContent = `运行详情 · ${run.task_name || task?.task_name || ''}`;
      const metaNode = $('schedulerRunDetailMeta');
      if (metaNode) metaNode.textContent = meta;
      const body = $('schedulerRunDetail');
      if (body) body.textContent = `${run.message || ''}${run.detail ? `\n\n${run.detail}` : ''}`;
      wrap?.classList.remove('hidden');
      wrap?.scrollIntoView({ block: 'nearest' });
    } catch (error) {
      uiAlert(`读取详情失败：${error.message}`);
    }
  }

  function selectTask(taskId, sourceType = '') {
    stopRunPolling();
    state.selectedTaskId = Number(taskId);
    state.selectedStrategyType = sourceType;
    state.runs = [];
    state.runsHasMore = false;
    $('schedulerRunDetailWrap')?.classList.add('hidden');
    renderRuns();
    renderTasks();
    return loadRuns({ reset: true });
  }

  function bindEvents() {
    $('schedulerSqlText')?.addEventListener('input', syncSqlHighlight);
    $('schedulerSqlText')?.addEventListener('scroll', syncSqlHighlight);
    $('data-scheduler-panel')?.querySelectorAll('[data-scheduler-filter]').forEach(button => {
      button.addEventListener('click', () => {
        const filter = button.dataset.schedulerFilter;
        state.taskFilter = state.taskFilter === filter ? 'all' : filter;
        if (filter === 'all') {
          state.taskSearch = '';
          const search = $('schedulerTaskSearch');
          if (search) search.value = '';
        }
        syncFilteredTasks();
      });
    });
    $('schedulerTaskRows')?.addEventListener('click', event => {
      const target = event.target.closest('[data-scheduler-action]');
      if (!target) {
        if (event.target.closest('.scheduler-mini-switch')) return;
        const row = event.target.closest('[data-task-id]');
        if (row) selectTask(row.dataset.taskId, row.dataset.strategyType);
        return;
      }
      const action = target.dataset.schedulerAction;
      if (action === 'source') document.querySelector(`[data-data-management-tab="${target.dataset.sourceTab}"]`)?.click();
      if (action === 'run' && !target.disabled) return runTaskNow(target.dataset.taskId);
      if (action === 'edit') openSchedulerDrawer(taskById(target.dataset.taskId));
      if (action === 'delete') deleteTask(target.dataset.taskId);
    });
    $('schedulerTaskRows')?.addEventListener('change', event => {
      const toggle = event.target.closest('[data-scheduler-toggle]');
      if (toggle) toggleTask(toggle.dataset.schedulerToggle, toggle.checked);
    });
    $('schedulerRunRows')?.addEventListener('click', event => {
      const target = event.target.closest('[data-scheduler-action="run-detail"]');
      if (target) showRunDetail(target.dataset.runId);
    });
    $('schedulerRunDetailClose')?.addEventListener('click', () => $('schedulerRunDetailWrap')?.classList.add('hidden'));
    const runsScroll = $('schedulerRunsScroll');
    runsScroll?.addEventListener('scroll', () => {
      if (state.runsHasMore && runsScroll.scrollHeight - runsScroll.scrollTop - runsScroll.clientHeight <= 48) {
        loadRuns({ reset: false });
      }
    }, { passive: true });
    $('schedulerCreateTask')?.addEventListener('click', () => openSchedulerDrawer(null));
    $('schedulerTaskSearch')?.addEventListener('input', event => {
      applyTaskSearch(event.target.value);
    });
    $('schedulerSaveBtn')?.addEventListener('click', saveSchedulerTask);
    $('cancelSchedulerEdit')?.addEventListener('click', closeSchedulerDrawer);
    $('closeSchedulerDrawer')?.addEventListener('click', closeSchedulerDrawer);
    $('schedulerDrawer')?.addEventListener('click', event => { if (event.target === $('schedulerDrawer')) closeSchedulerDrawer(); });
    $('schedulerTaskType')?.addEventListener('change', applyTypeFields);
    $('schedulerPythonFile')?.addEventListener('change', async event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (!file) return;
      if (!file.name.toLowerCase().endsWith('.py')) { setFormError('请选择 .py格式的Python脚本'); return; }
      try {
        const code = await file.text();
        if (code.length > 50000) { setFormError('Python代码不能超过50000个字符'); return; }
        $('schedulerPythonText').value = code;
        setFormError('');
        const hint = $('schedulerPythonFileHint');
        if (hint) hint.textContent = `已读取${file.name}，脚本文件不会保存。`;
      } catch (error) { setFormError(`读取Python脚本失败：${error.message}`); }
    });
    $('schedulerScheduleType')?.addEventListener('change', () => { applyScheduleFields(); queueSchedulePreview(); });
    ['schedulerIntervalValue', 'schedulerIntervalUnit', 'schedulerWeekday', 'schedulerMonthDay', 'schedulerCron']
      .forEach(id => $(id)?.addEventListener('input', queueSchedulePreview));
    ['schedulerIntervalUnit', 'schedulerWeekday'].forEach(id => $(id)?.addEventListener('change', queueSchedulePreview));
    // 时间选择器直接改 value，不发 input 事件，这里补一次预览刷新。
    $('schedulerTimePicker')?.addEventListener('click', event => { if (event.target.closest('[data-time-value]')) queueSchedulePreview(); });
    // 时间菜单定位由 strategies.js 的 positionDataTimeMenu 统一处理（含翻转逻辑），此处不再重复。
    $('schedulerEnabled')?.addEventListener('change', syncEnabledText);
    document.querySelectorAll('[data-cron]').forEach(button => button.addEventListener('click', () => {
      const input = $('schedulerCron');
      if (input) { input.value = button.dataset.cron; queueSchedulePreview(); }
    }));
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      if (!$('schedulerDrawer')?.classList.contains('hidden')) closeSchedulerDrawer();
    });
  }

  bindEvents(); window.loadSchedulerJobs = loadSchedulerJobs;
  window.schedulerInternals = {
    state, describeSchedule, describeConfig, filteredTasks, applyTaskSearch, readScheduleFields, readTaskConfig, readTaskPayload, syncSqlHighlight,
    validateTaskPayload, formatDateTime, formatDuration, applyScheduleFields, typeMeta, statusMeta,
  };
})();
