(() => {
  const el = id => document.getElementById('studioForecast' + id);
  const statusNames = {queued:'排队中', running:'训练中', succeeded:'训练成功', failed:'训练失败'};
  const models = {median:'常数基线', ridge_linear:'线性回归', ridge_quadratic:'含平方项的回归'};
  let current;

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(text, path, action) {
    const node = element('button');
    node.type = 'button';
    node.className = 'small-btn secondary';
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('class', 'manager-button-icon');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('aria-hidden', 'true');
    const shape = document.createElementNS(icon.namespaceURI, 'path');
    shape.setAttribute('d', path);
    icon.append(shape);
    node.append(icon, element('span', text));
    if (action) node.addEventListener('click', action);
    return node;
  }
  function requestId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
  }
  function alive(context) {
    return context === current && context.username === managerCurrentUser?.username;
  }
  function status(message, retry = false) {
    el('Status').textContent = message;
    el('Retry').hidden = !retry;
  }
  function showTab(selected, focus = false) {
    for (const tab of el('Tabs').querySelectorAll('[role=tab]')) {
      const active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
    }
    if (focus) selected.focus();
  }
  function showTrainingMethod(external) {
    el('InternalMethod').setAttribute('aria-pressed', String(!external));
    el('ExternalMethod').setAttribute('aria-pressed', String(external));
    el('Internal').hidden = external;
    el('External').hidden = !external;
  }
  function showPaste(open) {
    el('PasteToggle').setAttribute('aria-expanded', String(open));
    el('PasteDetails').hidden = !open;
  }
  function post(context, path, body = {}) {
    return context.api(context.url + path, {method:'POST', body:body instanceof FormData ? body : JSON.stringify(body)});
  }
  function format(value) {
    return new Intl.NumberFormat('zh-CN', {maximumFractionDigits:4}).format(value);
  }
  function versionLabel(version) {
    const label = version.source === 'external' ? '外网导入' : statusNames[version.status];
    return `v${version.version_no} · ${label}${version.active ? ' · 生效中' : ''}`;
  }
  function safe(context, control, action, feedback) {
    if (!context || !alive(context)) return;
    if (control?.disabled) return;
    if (control) control.disabled = true;
    if (feedback) delete feedback.dataset.state;
    Promise.resolve().then(action).catch(error => {
      if (!alive(context)) return;
      if (feedback) {
        feedback.dataset.state = 'error';
        feedback.textContent = error.message;
      } else status(error.message, true);
    }).finally(() => {
      if (control) control.disabled = control.form === el('Train') && Boolean(current?.state?.training_status);
    });
  }
  function pageButtons(id, page, total, action) {
    const root = el(id);
    root.replaceChildren();
    const max = Math.ceil(total / 20);
    if (max <= 1) return;
    const previous = button('上一页', 'm15 5-7 7 7 7', () => action(page - 1));
    const next = button('下一页', 'm9 5 7 7-7 7', () => action(page + 1));
    previous.disabled = page <= 1;
    next.disabled = page >= max;
    root.append(previous, element('span', `第 ${page} / ${max} 页`), next);
  }
  function table(headers, rows) {
    const node = element('table');
    node.className = 'studio-forecast-table';
    const head = node.createTHead().insertRow();
    headers.forEach(name => {
      const cell = element('th', name);
      cell.scope = 'col';
      head.append(cell);
    });
    const body = node.createTBody();
    rows.forEach(values => {
      const row = body.insertRow();
      values.forEach(value => { row.insertCell().textContent = value ?? '—'; });
    });
    return node;
  }
  function optionList(node, names, value, blank) {
    node.replaceChildren();
    if (blank) node.add(new Option(blank, ''));
    for (const name of names) node.add(new Option(name, name));
    if (names.includes(value)) node.value = value;
  }

  async function selectDataset(context, id, supplied) {
    const sequence = ++context.datasetSequence;
    el('Train').hidden = true;
    el('PreviewDetails').hidden = true;
    el('PreviewDetails').open = false;
    el('Preview').replaceChildren();
    if (!id) return;
    const dataset = supplied || await post(context, `/datasets/${id}/query`);
    if (!alive(context) || sequence !== context.datasetSequence) return;
    context.dataset = dataset;
    const schema = context.state?.latest_model?.schema;
    const numeric = dataset.columns.filter(column => column.numeric).map(column => column.name);
    optionList(el('Target'), numeric, schema?.target_column, '请选择目标列');
    optionList(el('Time'), dataset.headers, schema?.time_column, '请选择目标时间列');
    const form = el('Train');
    form.reset();
    if (schema) {
      for (const key of ['scope','target_unit','order_mode','timezone','frequency','lead_steps','label_delay_steps']) {
        form.elements[key].value = schema[key];
      }
    }
    el('Target').value = numeric.includes(schema?.target_column) ? schema.target_column : '';
    el('Time').value = dataset.headers.includes(schema?.time_column) ? schema.time_column : '';
    const chosen = new Map((schema?.features || []).map(field => [field.name, field]));
    const logicalOrder = [...chosen.keys()].filter(name => dataset.headers.includes(name));
    logicalOrder.push(...dataset.headers.filter(name => !chosen.has(name)));
    const columns = el('Columns');
    columns.replaceChildren();
    for (const name of logicalOrder) {
      const row = element('div');
      row.className = 'studio-forecast-field-row';
      row.dataset.column = name;
      row.dataset.numeric = numeric.includes(name) ? 'yes' : 'no';
      const label = element('label');
      const enabled = element('input');
      enabled.type = 'checkbox';
      enabled.checked = chosen.has(name);
      label.append(enabled, ' ', name);
      const unit = element('input');
      unit.placeholder = '单位（选填）';
      unit.maxLength = 40;
      unit.setAttribute('aria-label', name + '单位');
      unit.value = chosen.get(name)?.unit || '';
      const type = element('select');
      type.add(new Option('数值', 'number'));
      type.add(new Option('0 / 1', 'binary'));
      type.value = chosen.get(name)?.type || 'number';
      type.setAttribute('aria-label', name + '类型');
      row.append(label, unit, type);
      columns.append(row);
    }
    el('Preview').append(element('p', `${dataset.filename} · ${dataset.row_count} 行${dataset.sheet_name ? ' · ' + dataset.sheet_name : ''}`),
      table(dataset.headers, dataset.preview));
    el('PreviewDetails').hidden = false;
    form.hidden = false;
    updateColumns();
  }

  function updateColumns(pickAll = false) {
    const ordered = el('Train').elements.order_mode.value === 'file_order';
    el('Time').required = !ordered;
    el('Time').disabled = ordered;
    const feedback = el('Train').elements.include_feedback;
    feedback.disabled = ordered;
    if (ordered) feedback.checked = false;
    let count = 0;
    for (const row of el('Columns').children) {
      const name = row.dataset.column;
      const check = row.querySelector('input[type=checkbox]');
      row.hidden = name === el('Target').value || (!ordered && name === el('Time').value);
      if (row.hidden) check.checked = false;
      else if (pickAll && row.dataset.numeric === 'yes') check.checked = true;
      if (check.checked) count++;
    }
    el('Picked').textContent = `已选 ${count} 项`;
  }

  function renderInputs(context, model) {
    el('InferenceContent').hidden = !model;
    el('NoModel').hidden = Boolean(model);
    const modelId = model?.model_id || null;
    if (context.inputModel === modelId) return;
    el('Inputs').replaceChildren();
    el('Predict').reset();
    showPaste(false);
    el('PasteStatus').textContent = '';
    el('Result').replaceChildren();
    context.inputModel = modelId;
    context.predictRequest = null;
    if (!model) return;
    el('Active').textContent = `${model.schema.target_column}（${model.schema.target_unit}） · v${model.version_no}`;
    for (const field of model.schema.features) {
      const label = element('label', field.name + (field.unit ? `（${field.unit}）` : ''));
      label.className = 'agent-studio-field';
      const input = element('input');
      input.type = 'number';
      input.step = field.type === 'binary' ? '1' : 'any';
      if (field.type === 'binary') { input.min = '0'; input.max = '1'; }
      input.required = true;
      input.dataset.feature = field.name;
      label.append(input);
      el('Inputs').append(label);
    }
  }

  function renderReport(context, version) {
    const root = el('Report');
    root.replaceChildren();
    if (!version) return;
    for (const tab of el('Versions').querySelectorAll('button')) {
      tab.setAttribute('aria-pressed', String(tab.dataset.modelId === version.model_id));
    }
    root.append(element('strong', versionLabel(version)));
    if (version.error) root.append(element('p', version.error));
    const report = version.report;
    if (report && version.source === 'external') {
      const {backtest, filename, algorithm} = report;
      const unit = version.schema.target_unit;
      root.append(element('p', `${models[algorithm]} · ${filename}`),
        element('p', backtest
          ? `外网回测（文件提供） · ${backtest.test_rows} 行 · MAE ${format(backtest.mae)} ${unit} · RMSE ${format(backtest.rmse)} ${unit}`
          : '结果文件未附回测指标。'));
    } else if (report) {
      const span = range => range.join(' 至 ');
      root.append(
        element('p', models[report.algorithm]),
        element('p', `回测训练 ${report.evaluation_train_rows} 行，${span(report.evaluation_train_range)}。测试 ${report.test_rows} 行，${span(report.test_range)}。`),
        element('p', `平均绝对误差 ${format(report.mae)} ${report.unit}，均方根误差 ${format(report.rmse)} ${report.unit}，常数基线 ${format(report.baseline_mae)} ${report.unit}。`),
        element('p', report.weekly_baseline.rows
          ? `上周同时段基线 ${format(report.weekly_baseline.mae)} ${report.unit}，覆盖 ${report.weekly_baseline.rows} 个时段。`
          : '上周同时段基线无可比样本。'),
        element('p', `最终训练 ${report.final_train_rows} 行，${span(report.final_train_range)}。`)
      );
      if (report.algorithm === 'median') root.append(element('p', '本次验证中，输入指标未优于常数基线。'));
      else if (!report.better_than_baseline) root.append(element('p', '留出段误差未低于常数基线。'));
      if (report.small_sample) root.append(element('p', '训练样本较少，建议持续核对实测误差。'));
      const rules = element('details');
      rules.className = 'studio-forecast-disclosure';
      rules.append(element('summary', '查看指标规律'),
        element('p', '其他指标固定在训练中位数，比较各指标第25与第75百分位的模型估计。结果反映模型关系。'));
      const list = element('div');
      list.className = 'studio-forecast-scroll';
      list.append(table(['指标','第25百分位','第75百分位',`预测变化（${report.unit}）`],
        report.effects.map(item => [item.name, format(item.low), format(item.high), item.constant ? '常量列' : format(item.change)])));
      rules.append(list);
      root.append(rules);
    }
    if (!version.active && version.status === 'succeeded') {
      const activate = button('使用此版本', 'm5 12 4 4L19 6', () => safe(context, activate, async () => {
        await post(context, `/models/${version.model_id}/activate`, {expected_active_model_id:context.state.active_model?.model_id ?? null});
        await refresh(context);
      }));
      root.append(activate);
    }
  }

  async function refresh(context) {
    const sequence = ++context.stateSequence;
    clearTimeout(context.timer);
    const state = await post(context, '/state/query', {dataset_page:context.datasetPage, version_page:context.versionPage});
    if (!alive(context) || sequence !== context.stateSequence) return;
    context.state = state;
    const activeId = state.active_model?.model_id || null;
    if (context.agent.scenario_active_model_id !== activeId) {
      context.agent = {...context.agent, scenario_active_model_id:activeId};
      el('Body').closest('.studio-forecast').dispatchEvent(new CustomEvent('scenario:active', {
        detail:{id:context.agent.id, modelId:activeId}
      }));
    }
    renderInputs(context, state.active_model);
    if (!context.opened) {
      context.opened = true;
      showTab(el(state.active_model ? 'PredictTab' : 'TrainingTab'));
    }
    el('Body').hidden = false;
    const datasets = el('Datasets');
    datasets.replaceChildren(new Option('请选择历史数据集', ''));
    for (const item of state.datasets) datasets.add(new Option(item.filename, item.dataset_id));
    const chosen = context.dataset?.dataset_id || state.latest_model?.dataset_id || state.datasets[0]?.dataset_id;
    if (chosen && !state.datasets.some(item => item.dataset_id === chosen) && context.dataset) {
      datasets.add(new Option(context.dataset.filename, chosen));
    }
    if (chosen && [...datasets.options].some(option => option.value === chosen)) datasets.value = chosen;
    el('ExistingData').hidden = !state.dataset_total;
    pageButtons('DatasetPages', context.datasetPage, state.dataset_total, page => {
      context.datasetPage = page;
      safe(context, null, () => refresh(context));
    });
    const versions = el('Versions');
    versions.replaceChildren();
    for (const item of state.versions) {
      const show = button(versionLabel(item), 'M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6', () => {
        context.viewModel = item.model_id;
        safe(context, show, () => showVersion(context, item.model_id));
      });
      show.dataset.modelId = item.model_id;
      versions.append(show);
    }
    if (!state.versions.length) versions.append(element('p','暂无模型版本。'));
    pageButtons('VersionPages', context.versionPage, state.version_total, page => {
      context.versionPage = page;
      safe(context, null, () => refresh(context));
    });
    const busy = state.training_status;
    el('Train').querySelector('button[type=submit]').disabled = Boolean(busy);
    status(busy ? '内网训练' + statusNames[busy] : state.latest_model?.status === 'failed'
      ? '最近一次训练失败。请查看模型版本中的原因。' : '');
    if (busy && !context.paused) {
      context.timer = setTimeout(() => safe(context, null, () => refresh(context)), 1600);
    }
    if (context.viewModel) await showVersion(context, context.viewModel);
    else renderReport(context, state.latest_model || state.active_model);
    if (alive(context) && sequence === context.stateSequence && !context.dataset && datasets.value) {
      await selectDataset(context, datasets.value);
    }
  }

  async function showVersion(context, id) {
    const version = await post(context, `/models/${id}/query`);
    if (alive(context) && context.viewModel === id) renderReport(context, version);
  }

  function renderPrediction(context, record, root) {
    const block = element('div');
    block.className = 'studio-forecast-prediction';
    const meta = element('p', `${record.target_time || '未填写目标时段'} · 预测记录 ${record.prediction_id}`);
    meta.className = 'studio-forecast-note';
    block.append(element('strong', `${record.target} ${format(record.value)} ${record.unit} · v${record.version_no}`), meta);
    if (record.warnings?.length) block.append(element('p', record.warnings.join('、')));
    if (record.actual !== null) {
      block.append(element('p', `实测 ${format(record.actual)} ${record.unit}，误差（预测减实测） ${format(record.error)} ${record.unit}`));
    }
    const feedback = element('form');
    feedback.className = 'studio-forecast-feedback';
    const label = element('label', `实测值（${record.unit}）`);
    const actual = element('input');
    actual.type = 'number'; actual.step = 'any'; actual.required = true;
    if (record.actual !== null) actual.value = String(record.actual);
    label.className = 'agent-studio-field';
    label.append(actual);
    const save = record.actual === null
      ? button('保存实测', 'M5 3h12l4 4v14H3V3h2Zm2 0v6h10V3M7 21v-7h10v7')
      : button('更正实测', 'm5 16-.8 4.2L8.4 19 19 8.4a2.4 2.4 0 0 0-3.4-3.4L5 15.6Z');
    save.type = 'submit';
    feedback.append(label, save);
    feedback.addEventListener('submit', event => {
      event.preventDefault();
      safe(context, save, async () => {
        const updated = await post(context, `/predictions/${record.prediction_id}/actual`, {
          actual:Number(actual.value), expected_revision:record.actual_revision
        });
        if (!alive(context)) return;
        block.remove();
        renderPrediction(context, updated, root);
        if (root === el('Result')) await history(context);
      });
    });
    block.append(feedback);
    root.append(block);
  }

  async function history(context) {
    const sequence = ++context.historySequence;
    const result = await post(context, '/predictions/query', {page:context.historyPage});
    if (!alive(context) || sequence !== context.historySequence) return;
    const root = el('History');
    root.replaceChildren();
    result.predictions.forEach(item => renderPrediction(context, item, root));
    if (!result.predictions.length) root.append(element('p', '暂无预测记录。'));
    pageButtons('HistoryPages', context.historyPage, result.total, page => {
      context.historyPage = page;
      safe(context, null, () => history(context));
    });
  }

  function pasteValues(text, names) {
    const lines = text.trim().split(/\r?\n/);
    if (lines.length !== 2) throw Error('请粘贴 Excel 表头和一行指标值。');
    const headers = lines[0].split('\t').map(value => value.trim());
    const values = lines[1].split('\t').map(value => value.trim());
    const allowed = new Set(names);
    if (headers.length !== values.length || headers.length !== allowed.size
        || new Set(headers).size !== headers.length || headers.some(name => !allowed.has(name))) {
      throw Error('表头须与当前模型的指标一一对应。');
    }
    if (values.some(value => !value || !Number.isFinite(Number(value)))) throw Error('指标均须为有限数值。');
    return new Map(headers.map((name, index) => [name, values[index]]));
  }

  function updatePrompt() {
    const prompt = el('Prompt');
    const requirements = el('Requirements').value.trim();
    prompt.value = prompt.defaultValue.trim() + '\n\n训练要求\n' + (requirements || '请根据我提供的业务要求确定预测目标、时段和指标。');
  }

  function select(agent, api) {
    if (current) clearTimeout(current.timer);
    current = null;
    if (!el('Body')) return;
    el('Body').hidden = true;
    el('Upload').reset();
    el('Import').reset();
    showTrainingMethod(false);
    el('PreviewDetails').open = false;
    el('PreviewDetails').hidden = true;
    el('PromptDetails').open = false;
    el('Requirements').value = '';
    updatePrompt();
    el('PromptStatus').textContent = '';
    el('ImportStatus').textContent = '';
    for (const id of ['Inputs','Result','History','Report','Preview','Columns','Datasets','Versions','Target','Time']) {
      el(id).replaceChildren();
    }
    el('Predict').reset();
    el('Train').reset();
    status(agent ? '正在加载场景…' : '保存智能体后可训练或导入模型。');
    if (!agent) return;
    const context = current = {agent, api, username:managerCurrentUser?.username, url:`/myai/apijson/manager/agent-studio/agents/${agent.id}/scenario`,
      stateSequence:0, datasetSequence:0, historySequence:0, datasetPage:1, versionPage:1, historyPage:1};
    safe(context, null, async () => { await refresh(context); if (alive(context)) await history(context); });
  }

  function bind() {
    if (!el('Body')) return;
    const shell = document.getElementById('shell');
    const view = document.getElementById('view-agent-studio');
    const observer = new MutationObserver(() => {
      if (!current) return;
      if (!alive(current) || shell.style.display === 'none') {
        select(null);
        return;
      }
      const paused = !view.classList.contains('active');
      if (paused === Boolean(current.paused)) return;
      const context = current;
      context.paused = paused;
      if (paused) clearTimeout(context.timer);
      else safe(context, null, () => refresh(context));
    });
    observer.observe(view, {attributes:true, attributeFilter:['class']});
    observer.observe(shell, {attributes:true, attributeFilter:['style']});
    const tabs = el('Tabs');
    tabs.addEventListener('click', event => {
      const tab = event.target.closest('[role=tab]');
      if (tab) showTab(tab, true);
    });
    tabs.addEventListener('keydown', event => {
      const buttons = [...tabs.querySelectorAll('[role=tab]')];
      const index = buttons.indexOf(event.target);
      if (index < 0) return;
      const next = {ArrowLeft:(index + buttons.length - 1) % buttons.length,
        ArrowRight:(index + 1) % buttons.length, Home:0, End:buttons.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      showTab(buttons[next], true);
    });
    el('GoToTraining').onclick = () => showTab(el('TrainingTab'), true);
    el('InternalMethod').onclick = () => showTrainingMethod(false);
    el('ExternalMethod').onclick = () => showTrainingMethod(true);
    el('Retry').onclick = () => safe(current, el('Retry'), async () => {
      const context = current;
      await refresh(context);
      if (alive(context)) await history(context);
    });
    el('Requirements').oninput = updatePrompt;
    el('CopyPrompt').onclick = () => {
      const context = current;
      const feedback = el('PromptStatus');
      safe(context, el('CopyPrompt'), async () => {
        await copyManagerText(el('Prompt').value);
        if (alive(context)) feedback.textContent = '已复制训练提示词。';
      }, feedback);
    };
    el('Import').addEventListener('submit', event => {
      event.preventDefault();
      const context = current, form = event.currentTarget;
      const feedback = el('ImportStatus');
      safe(context, event.submitter, async () => {
        feedback.textContent = '正在校验训练结果…';
        const version = await post(context, '/models/import', new FormData(form));
        if (!alive(context)) return;
        form.reset();
        feedback.textContent = `v${version.version_no}已导入${version.active ? '并生效' : ''}。`;
        context.viewModel = version.model_id;
        context.versionPage = 1;
        await refresh(context);
        if (alive(context) && !context.paused && !el('Training').hidden && !el('External').hidden
            && context.viewModel === version.model_id) {
          showTab(el('ModelsTab'), true);
        }
      }, feedback);
    });
    el('Upload').addEventListener('submit', event => {
      event.preventDefault();
      const context = current;
      const form = event.currentTarget;
      safe(context, event.submitter, async () => {
        status('正在读取训练数据…');
        const dataset = await post(context, '/datasets', new FormData(form));
        if (!alive(context)) return;
        form.reset();
        context.dataset = dataset;
        context.datasetPage = 1;
        await refresh(context);
        if (alive(context)) await selectDataset(context, dataset.dataset_id, dataset);
      });
    });
    el('Datasets').onchange = () => {
      const context = current;
      const id = el('Datasets').value;
      safe(context, null, () => selectDataset(context, id));
    };
    el('PickAll').onclick = () => updateColumns(true);
    el('Train').addEventListener('change', () => updateColumns());
    el('Train').addEventListener('submit', event => {
      event.preventDefault();
      const context = current, form = event.currentTarget;
      safe(context, event.submitter, async () => {
        const fields = new FormData(form);
        const schema = Object.fromEntries(fields);
        delete schema.include_feedback;
        schema.time_column = el('Time').value;
        schema.target_column = el('Target').value;
        schema.lead_steps = Number(schema.lead_steps);
        schema.label_delay_steps = Number(schema.label_delay_steps);
        schema.features = [...el('Columns').children].flatMap(row => {
          const [pick, unit, type] = row.querySelectorAll('input,select');
          return !row.hidden && pick.checked ? [{name:row.dataset.column, unit:unit.value, type:type.value}] : [];
        });
        if (!schema.features.length || schema.features.length > 128) throw Error('请选择1至128个输入指标。');
        const params = {dataset_id:context.dataset.dataset_id, schema, include_feedback:fields.has('include_feedback')};
        const signature = JSON.stringify(params);
        if (context.trainRequest?.signature !== signature) context.trainRequest = {id:requestId(), signature};
        await post(context, '/models/train', {...params, request_id:context.trainRequest.id});
        if (!alive(context)) return;
        context.trainRequest = null;
        context.viewModel = null;
        await refresh(context);
      });
    });
    el('PasteToggle').onclick = () => showPaste(el('PasteDetails').hidden);
    el('ApplyPaste').onclick = () => {
      const inputs = [...el('Inputs').querySelectorAll('input')];
      const feedback = el('PasteStatus');
      feedback.textContent = '';
      try {
        const values = pasteValues(el('Paste').value, inputs.map(input => input.dataset.feature));
        inputs.forEach(input => { input.value = values.get(input.dataset.feature); });
        showPaste(false);
        if (el('Predict').reportValidity()) el('PasteToggle').focus();
      } catch (error) { feedback.textContent = error.message; }
    };
    el('Predict').addEventListener('submit', event => {
      event.preventDefault();
      const context = current;
      safe(context, event.submitter, async () => {
        const features = Object.fromEntries([...el('Inputs').querySelectorAll('input')].map(input =>
          [input.dataset.feature, Number(input.value)]));
        const targetTime = el('TargetTime').value.trim();
        const payload = {features, expected_model_id:context.inputModel};
        if (targetTime) payload.target_time = targetTime;
        const signature = JSON.stringify(payload);
        if (context.predictRequest?.signature !== signature) context.predictRequest = {id:requestId(), signature};
        const result = await post(context, '/predict', {...payload, request_id:context.predictRequest.id});
        if (!alive(context) || context.inputModel !== result.model_id) return;
        context.predictRequest = null;
        const root = el('Result');
        root.replaceChildren();
        renderPrediction(context, result, root);
        status('预测已保存。');
        await history(context);
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind, {once:true});
  else bind();
  window.studioScenario = {select, pasteValues};
})();
