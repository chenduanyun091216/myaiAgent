(function () {
  const PUBLISHED_API_PAGE_SIZE = 8;
  const labels = {
    start: '开始', end: '结束', llm: '大模型', parse_file: '解析文档', ocr: 'OCR识别',
    python: 'Python', database: '数据库操作', rag: '知识库检索', http: '请求API',
    document: '生成文件', condition: '条件分支', branch: '分支',
  };
  const icons = {
    start: '●', end: '■', llm: '✦', parse_file: '▤', ocr: 'OCR', python: 'Py', database: '▦',
    rag: '⌘', http: '↗', document: '▱', condition: '?', branch: '⑂',
  };
  const descriptions = {
    start: '定义工作流输入', end: '返回工作流结果', llm: '提示词与模型调用',
    parse_file: '提取文档文字，识别文档内图片和扫描PDF页面', ocr: '提取文档文字并OCR图片，可输入多个文件', python: '独立子进程执行', database: '授权数据源增删改查',
    rag: '召回知识库内容', http: '调用外部HTTP服务', document: 'Word / Excel / Markdown / 图表',
    condition: '根据条件选择路径', branch: '按路由选择路径',
  };
  const nodeDefaultName = type => labels[type] || type;
  function nextNodeName(type, nodes) {
    const base = nodeDefaultName(type);
    const used = new Set(nodes.map(node => node.name));
    let index = nodes.filter(node => node.type === type).length + 1;
    let name = index === 1 ? base : `${base}${index}`;
    while (used.has(name)) { index++; name = `${base}${index}`; }
    return name;
  }
  const clone = value => JSON.parse(JSON.stringify(value));
  const defaultStartConfig = {
    input_params: [{ name: 'user_input', type: 'text', required: true, description: '用户输入内容' }],
  };
  const defaultEndConfig = {
    response_mode: 'value',
    inputs: [{ name: 'end_input', type: 'Any', mode: 'constant', value: '' }],
    output_params: [{ name: 'end_output', type: 'String', source: '', description: '工作流最终输出' }],
  };
  const defaults = {
    start: clone(defaultStartConfig), end: clone(defaultEndConfig), llm: { inputs: [{ name: 'llm_input', type: 'Any', mode: 'constant', value: '' }], prompt: '{{ params.llm_input }}', output_format: 'text', output_params: [{ name: 'llm_output', type: 'Any', source: '{{ result.value }}', description: '模型回复' }] },
    parse_file: { inputs: [{ name: 'parse_file_input', type: 'Any', mode: 'constant', value: '' }], file: '{{ params.parse_file_input }}', mode: 'auto', prompt: '' },
    ocr: { inputs: [{ name: 'ocr_input', type: 'Any', mode: 'constant', value: '' }], file: '{{ params.ocr_input }}', mode: 'text' },
    python: { inputs: [], code: 'output = {"message": "hello"}' },
    database: { database: 'mysql', operation: 'query', procedure: '', sql: 'SELECT 1 AS value', params: [] },
    rag: { inputs: [{ name: 'rag_input', type: 'Any', mode: 'constant', value: '' }], query: '{{ params.rag_input }}', collections: ['default'], top_k: 5, rerank: true, llm_top_n: 5 },
    http: { method: 'GET', url: 'https://example.com', query_params: {}, headers: {}, body_type: 'json', body: '' },
    document: { inputs: [{ name: 'document_input', type: 'Any', mode: 'constant', value: '' }], format: 'markdown', filename: 'workflow-output', content: '{{ params.document_input }}', chart: {} },
    condition: { inputs: [{ name: 'condition_input', type: 'Any', mode: 'constant', value: '' }], left: '{{ params.condition_input }}', operator: 'truthy', right: '' },
    branch: { inputs: [{ name: 'branch_input', type: 'Any', mode: 'constant', value: '' }], route: '{{ params.branch_input }}' },
  };
  const state = {
    savedSnapshot: '', saving: false, selecting: false, templates: [],
    items: [], current: null, selectedId: null, selectedEdge: null, loading: false,
    publishedApis: [], publishedApiPage: 1, publishedApiQuery: '', publishedApisOpen: false,
    zoom: 1, panX: 0, panY: 0, history: [], future: [], spacePressed: false,
    moving: null, connecting: null, panning: null, outputCatalog: {}, collections: [],
    run: null, runDefinition: '', runBusy: false, runGeneration: 0, debugValues: {}, inspectorDirty: false, inspectorClosed: true,
    newNodeIds: new Set(), nodeParamTouched: new Set(), suppressNodeSelect: false, suppressCanvasClick: false,
    };
    const text = (id, value) => { const element = $(id); if (element) element.textContent = value; };
    const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
    // 指针移动超过这个像素才算拖动，否则按点击处理（手抖不该改变选中，也不该打开配置面板）。
    const dragStartDistance = 4;
  const itemById = id => state.current?.definition?.nodes?.find(node => node.id === id) || null;
  const nodePosition = node => {
    if (!node.position || !Number.isFinite(Number(node.position.x)) || !Number.isFinite(Number(node.position.y))) node.position = { x: 100, y: 100 };
    return node.position;
  };
  const fieldValue = (id, fallback = '') => $(id)?.value ?? fallback;
  const multiSelectValues = (id) => { const host = $(id); return host ? Array.from(host.querySelectorAll('input:checked')).map(input => input.value) : []; };
  function workflowFieldError(fieldId, message) { const error = new Error(message); error.fieldId = fieldId; return error; }
  const parseJsonField = (id, fallback, label) => {
    const raw = fieldValue(id).trim();
    if (!raw) return fallback;
    try { return JSON.parse(raw); } catch (error) { throw workflowFieldError(id, `${label}必须是合法JSON：${error.message}`); }
  };

  function defaultDefinition() {
    const definition = {
      version: 2,
      nodes: [
        { id: 'start', type: 'start', name: nodeDefaultName('start'), config: clone(defaultStartConfig), position: { x: 220, y: 330 } },
        { id: 'llm', type: 'llm', name: nodeDefaultName('llm'), config: clone(defaults.llm), position: { x: 610, y: 330 } },
        { id: 'end', type: 'end', name: nodeDefaultName('end'), config: clone(defaultEndConfig), position: { x: 1000, y: 330 } },
      ],
      edges: [{ source: 'start', target: 'llm' }, { source: 'llm', target: 'end' }],
    };
    definition.nodes[1].config.inputs = [{ name: 'llm_input', type: 'String', mode: 'reference', source: '{{ nodes.start.user_input }}' }];
    definition.nodes[1].config.output_params = prefixedNodeOutputParams('llm', state.outputCatalog.llm || [{ name: 'output', type: 'String' }, { name: 'content', type: 'String' }]);
    definition.nodes[2].config.inputs = [{ name: 'end_input', type: 'Any', mode: 'reference', source: '{{ nodes.llm.llm_output }}' }];
    definition.nodes[2].config.output_params = [{ name: 'end_output', type: 'String', source: '{{ nodes.llm.llm_output }}', description: '工作流最终输出' }];
    return definition;
  }

  function normalizeDefinition(definition) {
    const result = clone(definition || defaultDefinition());
    result.nodes = Array.isArray(result.nodes) ? result.nodes : [];
    result.edges = Array.isArray(result.edges) ? result.edges : [];
    result.nodes.forEach((node, index) => {
      node.config = node.config && typeof node.config === 'object' && !Array.isArray(node.config) ? node.config : {};
      node.name = node.name || nodeDefaultName(node.type) || node.id;
      if (!node.position || !Number.isFinite(Number(node.position.x)) || !Number.isFinite(Number(node.position.y))) node.position = { x: 160 + (index % 4) * 350, y: 180 + Math.floor(index / 4) * 170 };
      else node.position = { x: Number(node.position.x), y: Number(node.position.y) };
    });
    result.nodes.forEach(node => { migrateInputs(node, result); ensureParamBindings(node, result); });
    result.nodes.forEach(node => {
      if (node.type !== 'condition' || conditionLeftType(node.config, result) !== 'String') return;
      if (typeof node.config.right === 'number' || typeof node.config.right === 'boolean') node.config.right = String(node.config.right);
    });
    const endNode = result.nodes.find(node => node.type === 'end');
    if (endNode && !Array.isArray(endNode.config.output_params) && !Array.isArray(endNode.config.outputs) && !endNode.config.output) {
      const upstreamId = result.edges.find(edge => edge.target === endNode.id)?.source;
      const upstream = result.nodes.find(node => node.id === upstreamId);
      const field = upstream ? outputSchema(upstream)[0]?.name : '';
      if (field) endNode.config.output_params = [{ name: 'output', type: 'Any', source: `{{ nodes.${upstream.id}.${field} }}`, description: '工作流最终输出' }];
    }
    return result;
  }

  function currentSnapshot() { return state.current ? JSON.stringify(state.current.definition) : ''; }
  function remember(before) {
    if (!state.current || before === currentSnapshot()) return;
    state.history.push(before);
    if (state.history.length > 40) state.history.shift();
    state.future = [];
    markDirty();
  }
  function workflowSnapshot(workflow = state.current) {
    return workflow ? JSON.stringify({ name: workflow.name, description: workflow.description || '', definition: workflow.definition }) : '';
  }
  function hasUnsavedChanges() { return Boolean(state.current && (state.inspectorDirty || workflowSnapshot() !== state.savedSnapshot)); }
  async function canLeaveWorkflow() {
    if (state.saving || state.selecting) { text('workflowValidationHint', '请等待当前保存或加载完成'); return false; }
    if (!flushInspector()) return false;
    return !hasUnsavedChanges() || await uiConfirm('当前工作流有未保存修改，确认放弃修改并切换吗？');
  }
  function markDirty() {
    text('workflowValidationHint', '配置已修改 · 可检查配置后试运行');
    if (state.run && state.runDefinition !== currentSnapshot()) text('workflowRunState', `${statusLabel(state.run.status)}（配置已修改，需重新运行）`);
    if (state.current) { text('workflowSaveState', '有未保存修改'); text('workflowDraftStatus', state.current.id ? `工作流 #${state.current.id}` : '本地草稿'); }
  }
  function restoreSnapshot(snapshot) {
    if (!state.current) return;
    state.current.definition = normalizeDefinition(JSON.parse(snapshot)); state.selectedId = null; state.selectedEdge = null;
    renderEditor(); markDirty();
  }
  function undo() { if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权编辑该工作流，仅创建者或管理员可操作'); return; } if (!state.current || !state.history.length) return; state.future.push(currentSnapshot()); restoreSnapshot(state.history.pop()); }
  function redo() { if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权编辑该工作流，仅创建者或管理员可操作'); return; } if (!state.current || !state.future.length) return; state.history.push(currentSnapshot()); restoreSnapshot(state.future.pop()); }

  function renderWorkflowSelect() {
    renderCanvasMetadata();
    const select = $('workflowSelect'); if (!select) return;
    const currentId = state.current?.id == null ? '' : String(state.current.id);
    const currentOption = currentId ? '<option value="">选择工作流…</option>' : `<option value="" selected>${escapeHtml(state.current?.name || '选择工作流…')}</option>`;
    select.innerHTML = currentOption + state.items.map(item => {
      const label = escapeHtml(String(item.id) === currentId ? state.current.name : item.name);
      const ownerUsername = item.created_by || '__system__';
      const owner = escapeHtml(managerUserDisplayName(ownerUsername));
      return `<option value="${escapeHtml(item.id)}"${String(item.id) === currentId ? ' selected' : ''} data-manager-option-label="${label}" data-manager-option-badge="${owner}" data-manager-option-badge-key="${escapeHtml(ownerUsername)}">${label} · ${owner}</option>`;
    }).join('');
  }
  function renderCanvasMetadata() {
    const workflow = state.current;
    const description = String(workflow?.description || '').trim();
    const creator = workflow?.created_by ? managerUserDisplayName(workflow.created_by) : workflow ? '当前用户' : '—';
    const metadata = $('workflowCanvasMeta');
    if (metadata) metadata.hidden = !workflow;
    text('workflowCanvasName', workflow?.name || '未选择工作流');
    text('workflowCanvasId', workflow?.id ? `ID ${workflow.id}` : '本地草稿');
    text('workflowCanvasCreator', `创建人 · ${creator}`);
    const descriptionElement = $('workflowCanvasDescription');
    if (descriptionElement) {
      descriptionElement.textContent = description;
      descriptionElement.hidden = !description;
      descriptionElement.title = description;
    }
    if (metadata) metadata.title = [workflow?.name, creator !== '—' ? `创建人：${creator}` : '', description].filter(Boolean).join(' · ');
  }
  function summaryFor(node) {
    const cfg = node.config || {}; const firstLine = value => String(value ?? '').replace(/\s+/g, ' ').trim().split('\n')[0];
    if (node.type === 'llm') return firstLine(cfg.prompt) || '配置提示词后运行';
    if (node.type === 'parse_file') return `${cfg.mode || 'auto'} · ${firstLine(cfg.file) || '等待输入文件'}`;
    if (node.type === 'python') return firstLine(cfg.code) || '未配置Python代码';
    if (node.type === 'database') return `${String(cfg.database || 'mysql').toUpperCase()} · ${firstLine(cfg.operation === 'procedure' ? cfg.procedure : cfg.sql) || '未配置SQL'}`;
    if (node.type === 'rag') return `${firstLine(cfg.query) || '输入问题'} · Top ${cfg.top_k || 5}`;
    if (node.type === 'http') return `${cfg.method || 'GET'} · ${firstLine(cfg.url) || '未配置URL'}`;
    if (node.type === 'document') return `${String(cfg.format || 'markdown').toUpperCase()} · ${cfg.filename || 'workflow-output'}`;
    if (node.type === 'condition') return `${firstLine(cfg.left) || '条件值'} ${cfg.operator || 'truthy'}`;
    if (node.type === 'branch') return `路由：${firstLine(cfg.route) || 'default'}`;
    if (node.type === 'start') return `${(Array.isArray(cfg.input_params) ? cfg.input_params : defaultStartConfig.input_params).length}个输入参数`;
    if (node.type === 'end') return `${(Array.isArray(cfg.output_params) ? cfg.output_params : (Array.isArray(cfg.outputs) ? cfg.outputs : defaultEndConfig.output_params)).length}个输出参数`;
    return descriptions[node.type] || '';
  }
  function nodeMenuMarkup(node) {
    const deleteState = ['start', 'end'].includes(node.type) ? ' disabled' : '';
    return `<div class="workflow-node-menu-wrap"><button class="workflow-node-menu" type="button" data-node-action="toggle-menu" aria-label="编辑${escapeHtml(node.name)}">···</button><div class="workflow-node-popover hidden" role="menu"><button type="button" data-node-action="rename">重命名</button><button type="button" data-node-action="delete"${deleteState}>删除节点</button></div></div>`;
  }
  function portMarkup(node) {
    const input = node.type !== 'start' ? '<button class="workflow-node-port input" data-port="input" aria-label="输入端口"></button>' : '';
    if (node.type === 'end') return input;
    if (node.type === 'condition') return `${input}<button class="workflow-node-port output route-true" data-port="output" data-route="true" aria-label="true输出端口"></button><span class="workflow-port-label true">true</span><button class="workflow-node-port output route-false" data-port="output" data-route="false" aria-label="false输出端口"></button><span class="workflow-port-label false">false</span>`;
    return `${input}<button class="workflow-node-port output" data-port="output" aria-label="输出端口"></button>`;
  }
  function nodeIconMarkup(type) {
    const paletteType = type === 'branch' ? 'condition' : type;
    const svg = document.querySelector(`#workflowPalette [data-node-type="${paletteType}"] .workflow-node-icon svg`);
    return svg?.outerHTML || escapeHtml(icons[type] || '?');
  }
  function renderCanvas() {
    const nodesEl = $('workflowNodes'); const empty = $('workflowCanvasEmpty'); if (!nodesEl || !empty) return;
    finishMove();
    const nodes = state.current?.definition?.nodes || []; empty.classList.toggle('hidden', Boolean(nodes.length));
    nodesEl.innerHTML = nodes.map(node => {
      const position = nodePosition(node); const active = node.id === state.selectedId ? ' active' : '';
      return `<article class="workflow-node-card${active}" data-node-id="${escapeHtml(node.id)}" data-type="${escapeHtml(node.type)}" style="left:${position.x}px;top:${position.y}px"><div class="workflow-node-head"><i class="workflow-node-icon ${escapeHtml(node.type)}">${nodeIconMarkup(node.type)}</i><span><strong>${escapeHtml(node.name)}</strong><small>${escapeHtml(labels[node.type] || node.type)}</small></span>${nodeMenuMarkup(node)}</div>${nodeIoMarkup(node)}<div class="workflow-node-body">${escapeHtml(summaryFor(node))}</div>${portMarkup(node)}</article>`;
    }).join('');
    applyViewportTransform(); text('workflowNodeCount', `${nodes.length}个节点`); text('workflowEdgeCount', `${state.current?.definition?.edges?.length || 0}条连线`); renderEdges();
  }
  function portPosition(node, direction, route = '') {
    const card = document.querySelector(`.workflow-node-card[data-node-id="${CSS.escape(node.id)}"]`);
    const ports = [...(card?.querySelectorAll(`.workflow-node-port.${direction}`) || [])];
    const port = ports.find(item => !route || item.dataset.route === route) || ports[0];
    if (port) { const rect = port.getBoundingClientRect(); return stagePoint(rect.left + rect.width / 2, rect.top + rect.height / 2); }
    const position = nodePosition(node); return { x: position.x + (direction === 'output' ? 238 : 0), y: position.y + 41 };
  }
  function edgeCoordinates(edge) {
    const source = itemById(edge.source); const target = itemById(edge.target); if (!source || !target) return null;
    const from = portPosition(source, 'output', String(edge.when || '').toLowerCase()); const to = portPosition(target, 'input');
    return { sx: from.x, sy: from.y, tx: to.x, ty: to.y };
  }
  function edgePath(coords) {
    const bend = Math.max(70, Math.abs(coords.tx - coords.sx) * 0.45);
    return `M ${coords.sx} ${coords.sy} C ${coords.sx + bend} ${coords.sy}, ${coords.tx - bend} ${coords.ty}, ${coords.tx} ${coords.ty}`;
  }
  function renderEdges() {
    const svg = $('workflowEdges'); if (!svg) return;
    const edges = state.current?.definition?.edges || [];
    svg.innerHTML = '<defs><marker id="workflowArrow" markerWidth="5" markerHeight="5" refX="4.5" refY="2.5" orient="auto"><path d="M0,0 L5,2.5 L0,5 z" fill="#9aabbd"></path></marker><marker id="workflowArrowActive" markerWidth="5" markerHeight="5" refX="4.5" refY="2.5" orient="auto"><path d="M0,0 L5,2.5 L0,5 z" fill="#178b78"></path></marker></defs>' + edges.map((edge, index) => {
      const coordinates = edgeCoordinates(edge); if (!coordinates) return '';
      const active = index === state.selectedEdge ? ' active' : ''; const route = edge.when ? `<text class="workflow-edge-label" x="${(coordinates.sx + coordinates.tx) / 2}" y="${(coordinates.sy + coordinates.ty) / 2 - 7}">${escapeHtml(edge.when)}</text>` : '';
      const controlX = (coordinates.sx + coordinates.tx) / 2; const controlY = (coordinates.sy + coordinates.ty) / 2;
      return `<g class="workflow-edge-group${active}" data-edge-index="${index}"><path class="workflow-edge-path${active}" d="${edgePath(coordinates)}" marker-end="url(#workflowArrow${active ? 'Active' : ''})"></path>${route}<g class="workflow-edge-delete" data-edge-delete="${index}" role="button" tabindex="0" aria-label="删除连线" transform="translate(${controlX} ${controlY})"><circle r="10"></circle><path d="M-4.5 -4.5 L4.5 4.5 M4.5 -4.5 L-4.5 4.5"></path></g></g>`;
    }).join('');
    if (state.connecting) {
      const source = itemById(state.connecting.source); if (source) { const position = portPosition(source, 'output', state.connecting.route); const from = { sx: position.x, sy: position.y, tx: state.connecting.x, ty: state.connecting.y }; svg.insertAdjacentHTML('beforeend', `<path class="workflow-edge-path connecting" d="${edgePath(from)}"></path>`); }
    }
  }
  function applyViewportTransform() { nodeFlight?.cancel(); const stage = $('workflowStage'); if (stage) { const atDefaultZoom = state.zoom === 1; if (atDefaultZoom) { state.panX = Math.round(state.panX); state.panY = Math.round(state.panY); } stage.style.transform = atDefaultZoom && state.panX === 0 && state.panY === 0 ? 'none' : `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`; } text('workflowZoomValue', `${Math.round(state.zoom * 100)}%`); }

  function field(id, label, type, value, help = '', disabled = false) {
    const elementValue = escapeHtml(value == null ? '' : value); const disabledAttr = disabled ? ' disabled' : ''; const control = type === 'textarea' ? `<textarea id="${id}" data-workflow-field="1" spellcheck="false"${disabledAttr}>${elementValue}</textarea>` : `<input id="${id}" data-workflow-field="1" type="${type}" value="${elementValue}"${disabledAttr}>`;
    return `<label class="workflow-field"><span>${escapeHtml(label)}</span>${control}<small id="${id}Error" class="workflow-field-error" data-workflow-field-error role="alert"></small>${help ? `<small>${escapeHtml(help)}</small>` : ''}</label>`;
  }
  function selectField(id, label, value, options, help = '') { return `<label class="workflow-field"><span>${escapeHtml(label)}</span><select id="${id}" data-workflow-field="1">${options.map(option => `<option value="${escapeHtml(option[0])}"${String(option[0]) === String(value) ? ' selected' : ''}>${escapeHtml(option[1])}</option>`).join('')}</select><small id="${id}Error" class="workflow-field-error" data-workflow-field-error role="alert"></small>${help ? `<small>${escapeHtml(help)}</small>` : ''}</label>`; }
  function checkboxField(id, label, checked, help = '') { return `<label class="workflow-checkbox-field"><input id="${id}" data-workflow-field="1" type="checkbox"${checked ? ' checked' : ''}><span>${escapeHtml(label)}</span>${help ? `<small>${escapeHtml(help)}</small>` : ''}</label>`; }
  function switchField(id, label, checked, help = '') { return `<div class="workflow-switch-field"><label for="${id}">${escapeHtml(label)}</label><label class="workflow-switch-control"><input id="${id}" data-workflow-field="1" type="checkbox" role="switch"${checked ? ' checked' : ''}><span aria-hidden="true"></span></label>${help ? `<small>${escapeHtml(help)}</small>` : ''}</div>`; }
  // 多选下拉（知识库）：选项来自服务端 collection 列表，已选但已不存在的名字保留下来并标注，避免保存时被静默丢弃。
  function multiSelectField(id, label, selected, help = '') {
    const chosen = (Array.isArray(selected) ? selected : String(selected || '').split(',')).map(name => String(name).trim()).filter(Boolean);
    const names = [...state.collections.map(item => item.name), ...chosen.filter(name => !state.collections.some(item => item.name === name))];
    const options = names.map(name => {
      const item = state.collections.find(entry => entry.name === name);
      return `<label class="workflow-multi-option"><input data-workflow-field="1" type="checkbox" value="${escapeHtml(name)}"${chosen.includes(name) ? ' checked' : ''}><span>${escapeHtml(name)}</span><small>${item ? `${Number(item.count || 0)}篇` : '不在列表中'}</small></label>`;
    }).join('') || '<p class="workflow-multi-empty">暂无可选知识库，请先在「向量数据库」里创建。</p>';
    const summary = chosen.length ? chosen.join('、') : '未选择知识库';
    const search = names.length >= 8 ? '<input class="workflow-multi-search" type="search" placeholder="搜索知识库…" aria-label="搜索知识库">' : '';
    return `<div class="workflow-field"><span>${escapeHtml(label)}</span><div class="workflow-multi-select" id="${id}" data-empty="${chosen.length ? '0' : '1'}"><button type="button" class="workflow-multi-trigger" data-multi-toggle="1" aria-expanded="false"><span class="workflow-multi-summary">${escapeHtml(summary)}</span><i aria-hidden="true">▾</i></button><div class="workflow-multi-panel hidden">${search}<div class="workflow-multi-list">${options}</div></div></div>${help ? `<small>${escapeHtml(help)}</small>` : ''}</div>`;
  }
  const schemaTypes = [['String', 'String'], ['Integer', 'Integer'], ['Float', 'Float'], ['Boolean', 'Boolean'], ['Array<String>', 'Array<String>'], ['Object', 'Object']];
  const inputSchemaTypes = [['text', '文本'], ['image', '图片'], ['file', '文件'], ['number', '数字'], ['Integer', '整数'], ['boolean', '是 / 否'], ['array', '列表'], ['Array<String>', '文本列表'], ['object', '对象'], ['Any', '任意类型']];
  const inputTypeAliases = { String: 'text', Float: 'number', Boolean: 'boolean', Array: 'array', Object: 'object', File: 'file' };
  const templatePattern = /{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}/g;
  const typedOptions = [...schemaTypes, ['Array', 'Array'], ['File', 'File'], ['Any', 'Any']];
  const systemOutputs = [
    { name: 'rawQuery', type: 'String' }, { name: 'chatHistory', type: 'Array' },
    { name: 'files', type: 'Array' }, { name: 'fileNames', type: 'Array<String>' },
    { name: 'fileUrls', type: 'Array<String>' }, { name: 'request_id', type: 'String' },
    { name: 'conversation_id', type: 'String' }, { name: 'end_user_id', type: 'String' }, { name: 'fields', type: 'Array' },
  ];
  function outputSchema(node) {
    const cfg = node.config || {};
    if (node.type === 'start') return [...(cfg.input_params || defaultStartConfig.input_params), ...systemOutputs.filter(param => !(cfg.input_params || []).some(item => item.name === param.name))];
    if (Array.isArray(cfg.output_params)) return cfg.output_params;
    if (node.type === 'end') return cfg.outputs || [{ name: 'output', type: 'Any', source: cfg.output || '' }];
    return (state.outputCatalog[node.type] || []).map(param => ({ ...param, type: node.type === 'llm' && param.name === 'output' && cfg.output_format === 'json' ? 'Any' : param.type }));
  }
  function upstreamNodes(nodeId) {
    const seen = new Set();
    const visit = id => (state.current?.definition.edges || []).filter(edge => edge.target === id).forEach(edge => { if (!seen.has(edge.source) && edge.source !== nodeId) { seen.add(edge.source); visit(edge.source); } });
    visit(nodeId);
    return (state.current?.definition.nodes || []).filter(node => seen.has(node.id));
  }
  function referenceOptions(nodeId, selected = '', local = false) {
    const groups = upstreamNodes(nodeId).map(node => ({ name: node.name, fields: outputSchema(node).map(param => ({ label: `${node.name} ${param.name} ${param.type}`, value: `{{ nodes.${node.id}.${param.name} }}` })) }));
    if (local) {
      const node = itemById(nodeId);
      const params = node?.type === 'end'
        ? [...(node.config.inputs || []).map(param => ({ label: `输入 · ${param.name}`, value: `{{ params.${param.name} }}` })), ...(node.config.output_params || []).map(param => ({ label: `输出 · ${param.name}`, value: `{{ outputs.${param.name} }}` }))]
        : (node?.config.inputs || []).map(param => ({ label: param.name, value: `{{ params.${param.name} }}` }));
      groups.unshift({ name: '本节点参数', fields: params });
    }
    const known = groups.flatMap(group => group.fields).some(item => item.value === selected);
    return '<option value="">选择变量…</option>' + groups.map(group => `<optgroup label="${escapeHtml(group.name)}">${group.fields.map(item => `<option value="${escapeHtml(item.value)}"${item.value === selected ? ' selected' : ''}>${escapeHtml(item.label)}</option>`).join('')}</optgroup>`).join('') + (selected && !known ? `<option value="${escapeHtml(selected)}" selected>已有引用：${escapeHtml(selected)}</option>` : '');
  }
  function referenceLabel(source) {
    return String(source || '').replace(/{{\s*nodes\.([\w-]+)\.(.*?)\s*}}/g, (_, id, name) => {
      const node = itemById(id);
      const output = node && outputSchema(node).find(param => param.name === name);
      return `${node?.name || id} ${name}${output?.type ? ` ${output.type}` : ''}`;
    });
  }
  // 配置字段 key → 面板上的中文名，用于把「未声明参数」定位到具体输入框。
  const configFieldLabels = { inputs: '输入引用', template: '回复模板', prompt: '提示词', system_prompt: '系统提示词', sql: 'SQL', params: 'SQL参数', query: '检索问题', url: '请求URL', query_params: 'Query参数', headers: 'Headers', body: '请求体', file: '文件输入', content: '内容表达式', chart: '图表配置', filename: '文件名', left: '左值表达式', right: '右值', route: '路由表达式' };
  // 与后端 validate_definition 的 binding_names 一致：本节点声明的输入名（结束节点还含输出参数名）。
  function declaredParamNames(node) {
    const cfg = node.config || {};
    const names = new Set((Array.isArray(cfg.inputs) ? cfg.inputs : []).map(spec => String(spec?.name || '')));
    // 结束节点的模板可以直接用 params.输出名 引用本节点输出参数（等价于 outputs.输出名）。
    if (node.type === 'end') (Array.isArray(cfg.output_params) ? cfg.output_params : (Array.isArray(cfg.outputs) ? cfg.outputs : [])).forEach(spec => names.add(String(spec?.name || '')));
    names.delete('');
    return names;
  }
  // 找出节点配置里 {{ params.x }} 引用了但没声明的参数；跳过 code，输入只取 reference 的 source（与后端同口径）。
  function paramReferenceIssues(node) {
    const cfg = node.config || {}; const declared = declaredParamNames(node); const issues = []; const seen = new Set();
    const scan = (value, field) => {
      if (Array.isArray(value)) { value.forEach(item => scan(item, field)); return; }
      if (value && typeof value === 'object') { Object.values(value).forEach(item => scan(item, field)); return; }
      if (typeof value !== 'string') return;
      value.replace(templatePattern, (match, path) => {
        const parts = String(path).split('.');
        if (parts[0] === 'params' && (parts.length < 2 || !declared.has(parts[1]))) {
          const key = `${field}|${path}`;
          if (!seen.has(key)) { seen.add(key); issues.push({ field, path, name: parts[1] || '' }); }
        }
        return match;
      });
    };
    Object.keys(cfg).forEach(key => {
      if (key === 'code') return;
      if (key === 'inputs') { (Array.isArray(cfg.inputs) ? cfg.inputs : []).forEach(spec => { if ((spec?.mode || 'reference') === 'reference') scan(spec?.source, 'inputs'); }); return; }
      scan(cfg[key], key);
    });
    return issues;
  }
  function paramIssueMarkup(node) {
    const issues = paramReferenceIssues(node);
    if (!issues.length) return '';
    return `<div class="workflow-param-warning"><strong>引用了本节点没声明的参数</strong>${issues.map(issue => `<div class="workflow-param-issue"><code>{{ ${escapeHtml(issue.path)} }}</code><span>出现在「${escapeHtml(configFieldLabels[issue.field] || issue.field)}」</span>${issue.name ? `<button type="button" data-param-fix="${escapeHtml(issue.name)}">＋ 添加输入参数${escapeHtml(issue.name)}</button>` : ''}</div>`).join('')}<small>模板里的JSON key随便起名，只有 {{ params.名称 }}里的名称需要先在「输入」里声明；也可以直接引用上游，如 {{ nodes.节点id.字段 }}。</small></div>`;
  }
  // 「补输入参数」优先猜最靠近的、声明了同名字段的上游节点，猜不到就留空让用户自己选。
  function bestBindingSource(node, name) {
    const match = upstreamNodes(node.id).find(item => outputSchema(item).some(param => param.name === name));
    return match ? `{{ nodes.${match.id}.${name} }}` : '';
  }
  function firstUpstreamNode(node, definition) {
    const edge = (definition?.edges || []).find(item => item.target === node.id);
    return edge ? (definition.nodes || []).find(item => item.id === edge.source) : null;
  }
  function canonicalBindingType(type) {
    return ({ text: 'String', number: 'Float', boolean: 'Boolean', array: 'Array', object: 'Object', file: 'File', image: 'File' })[type] || type || 'Any';
  }
  function exactReference(source) {
    return String(source || '').match(/^\s*{{\s*nodes\.([\w-]+)\.([A-Za-z][A-Za-z0-9_]*)\s*}}$/);
  }
  function definitionReferenceType(definition, source) {
    const match = exactReference(source);
    const node = match && definition.nodes.find(item => item.id === match[1]);
    const output = node && outputSchema(node).find(param => param.name === match[2]);
    return output ? canonicalBindingType(output.type) : '';
  }
  function conditionLeftType(config, definition) {
    const source = String(config?.left || '');
    const local = source.match(/^\s*{{\s*params\.([A-Za-z][A-Za-z0-9_]*)\s*}}\s*$/);
    const input = local && (config.inputs || []).find(param => param.name === local[1]);
    return input ? canonicalBindingType(input.type) : definitionReferenceType(definition, source);
  }
  function parseConditionRight(raw, config, definition) {
    return parseTypedValue(raw, conditionLeftType(config, definition) || 'Any', '右值', 'nodeConditionRight');
  }
  function syncDefinitionReferenceTypes(definition) {
    const ancestors = nodeId => {
      const seen = new Set(); const pending = [nodeId];
      while (pending.length) {
        const id = pending.pop();
        for (const edge of definition.edges || []) {
          if (edge.target !== id || edge.source === nodeId || seen.has(edge.source)) continue;
          seen.add(edge.source); pending.push(edge.source);
        }
      }
      return seen;
    };
    for (const node of definition.nodes || []) {
      const upstream = ancestors(node.id); const cfg = node.config || {};
      for (const spec of cfg.inputs || []) {
        const match = exactReference(spec.source);
        if (spec.mode === 'constant' || !match || !upstream.has(match[1])) continue;
        const type = definitionReferenceType(definition, spec.source);
        if (type) spec.type = type;
      }
      if (node.type !== 'end') continue;
      for (const spec of cfg.output_params || cfg.outputs || []) {
        if (spec.mode === 'constant') continue;
        const match = exactReference(spec.source);
        const local = String(spec.source || '').match(/^\s*{{\s*params\.([A-Za-z][A-Za-z0-9_]*)\s*}}$/);
        const input = local && (cfg.inputs || []).find(param => param.name === local[1]);
        const type = input ? canonicalBindingType(input.type) : match && upstream.has(match[1]) ? definitionReferenceType(definition, spec.source) : '';
        if (type) spec.type = type;
      }
    }
  }
  function referenceType(source) {
    if (!state.current) return '';
    const local = String(source || '').match(/^\s*{{\s*params\.([A-Za-z][A-Za-z0-9_]*)\s*}}\s*$/);
    const input = local && itemById(state.selectedId)?.config.inputs?.find(param => param.name === local[1]);
    return input ? canonicalBindingType(input.type) : definitionReferenceType(state.current.definition, source);
  }
  function syncReferenceType(row, source) {
    const selectedType = referenceType(source);
    const typeField = row.querySelector('[data-schema-field="type"]');
    if (typeField && selectedType && [...typeField.options].some(option => option.value === selectedType)) typeField.value = selectedType;
    if (typeField) { typeField.disabled = Boolean(selectedType); typeField.title = selectedType ? '类型自动跟随所选上游变量' : ''; }
    return selectedType;
  }
  // 旧配置或新节点默认值里若已有 params.x，自动补齐一个合法绑定，避免用户先看到校验错误。
  // 有直接上游时优先引用它的第一个输出；尚未连线时使用空常量，连线后会被自动替换成引用。
  function ensureParamBindings(node, definition) {
    if (!node || node.type === 'start') return false;
    const issues = paramReferenceIssues(node); const names = [...new Set(issues.map(issue => issue.name).filter(Boolean))];
    if (!names.length) return false;
    const cfg = node.config || (node.config = {}); const inputs = Array.isArray(cfg.inputs) ? cfg.inputs : [];
    const upstream = firstUpstreamNode(node, definition);
    names.forEach(name => {
      if (inputs.some(spec => String(spec?.name || '') === name)) return;
      const outputs = upstream ? outputSchema(upstream) : [];
      const output = outputs.find(param => param?.name === name) || outputs[0];
      cfg.inputs = cfg.inputs || inputs;
      cfg.inputs.push(output ? { name, type: canonicalBindingType(output.type), mode: 'reference', source: `{{ nodes.${upstream.id}.${output.name} }}` } : { name, type: 'Any', mode: 'constant', value: '' });
    });
    return true;
  }
  function paramIssueBlocks() {
    return (state.current?.definition.nodes || []).map(node => ({ node, issues: paramReferenceIssues(node) })).filter(item => item.issues.length);
  }
  // 就地刷新提示块（applyNodeInspector(false) 不会重绘面板，需要手动补一次）。
  function syncParamWarning(node) {
    const host = $('workflowInspectorError'); if (!host || !node) return;
    const current = document.querySelector('#workflowInspectorFields .workflow-param-warning');
    const markup = paramIssueMarkup(node);
    if (!markup) { current?.remove(); return; }
    if (current) current.outerHTML = markup; else host.insertAdjacentHTML('beforebegin', markup);
  }
  // 运行 / 发布前先拦下这类问题：比后端「{节点名} 未定义输入参数」更早出现，且直接跳到出问题的节点。
  async function reportParamIssues() {
    const blocks = paramIssueBlocks();
    if (!blocks.length) return false;
    const detail = blocks.map(item => `${item.node.name}：${item.issues.map(issue => `${issue.path}（${configFieldLabels[issue.field] || issue.field}）`).join('、')}`).join('\n');
    closeRunPanel(); selectNode(blocks[0].node.id); fitCanvas();
    await uiAlert(`配置检查未通过，以下引用在本节点「输入」里没有对应参数：\n\n${detail}\n\n请点面板上的「＋ 添加输入参数」补一个同名输入，或把引用改成上游字段：{{ nodes.节点id.字段 }}。`);
    return true;
  }
  function migrateInputs(node, definition) {
    if (['start', 'end'].includes(node.type) || Array.isArray(node.config.inputs)) return;
    const bindings = [];
    const byPath = new Map();
    const convert = value => {
      if (Array.isArray(value)) return value.map(convert);
      if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, convert(item)]));
      if (typeof value !== 'string') return value;
      return value.replace(templatePattern, (match, path) => {
        if (!path.startsWith('input') && !path.startsWith('nodes.')) return match;
        if (!byPath.has(path)) {
          let name = path.split('.').pop().replace(/[^A-Za-z0-9_]/g, '_');
          if (!/^[A-Za-z]/.test(name)) name = 'input';
          if (bindings.some(spec => spec.name === name)) name += `_${bindings.length + 1}`;
          const start = definition.nodes.find(item => item.type === 'start');
          const source = path.startsWith('input.') && start ? `nodes.${start.id}.${path.slice(6)}` : path;
          bindings.push({ name, type: 'Any', mode: 'reference', source: `{{ ${source} }}` });
          byPath.set(path, name);
        }
        return `{{ params.${byPath.get(path)} }}`;
      });
    };
    Object.keys(node.config).filter(key => !['code', 'output_params'].includes(key)).forEach(key => { node.config[key] = convert(node.config[key]); });
    node.config.inputs = bindings;
  }
  function schemaRowMarkup(kind, param = {}) {
    const binding = kind === 'binding'; const output = kind === 'output'; const customOutput = kind === 'node-output';
    const typeOptions = kind === 'input' ? inputSchemaTypes : typedOptions;
    const mode = param.mode || 'reference'; const source = param.source || '';
    const inferredType = (binding || output) && mode !== 'constant' ? referenceType(source) : '';
    const type = kind === 'input' ? (inputTypeAliases[param.type] || param.type || 'text') : (inferredType || canonicalBindingType(param.type));
    const value = typeof param.value === 'string' ? param.value : JSON.stringify(param.value ?? '');
    return `<div class="workflow-schema-row" data-schema-row="1" data-schema-kind="${kind}">
      <div class="workflow-schema-row-top"><input aria-label="参数名" data-schema-field="name" type="text" value="${escapeHtml(param.name || '')}" placeholder="参数名"><select aria-label="参数类型" data-schema-field="type"${inferredType ? ' disabled title="类型跟随所选上游变量；固定值和子字段可自行设置类型"' : ''}>${typeOptions.map(option => `<option value="${escapeHtml(option[0])}"${option[0] === type ? ' selected' : ''}>${escapeHtml(option[1])}</option>`).join('')}</select><button type="button" class="workflow-schema-remove" data-schema-remove="1" aria-label="删除参数">×</button></div>
      ${binding || output ? `<div class="workflow-binding-value"><select aria-label="取值方式" data-schema-field="mode"><option value="reference"${mode === 'reference' ? ' selected' : ''}>引用</option><option value="constant"${mode === 'constant' ? ' selected' : ''}>常量</option></select><select aria-label="上游变量" data-schema-field="picker"${mode === 'constant' ? ' hidden' : ''}>${referenceOptions(state.selectedId, source)}</select><input aria-label="常量值" data-schema-field="value" value="${escapeHtml(value)}"${mode !== 'constant' ? ' hidden' : ''} placeholder="输入值；对象/数组用JSON"></div><details class="workflow-reference-advanced"${mode === 'constant' ? ' hidden' : ''}><summary>引用路径 / 子字段</summary><input aria-label="引用路径" data-schema-field="source" value="${escapeHtml(source)}" placeholder="选择变量后，可追加 .字段 或 .0"></details>` : ''}
      ${customOutput ? `<input aria-label="结果路径" data-schema-field="source" value="${escapeHtml(source || '{{ result.value }}')}" placeholder="{{ result.value.answer }}"><small>从节点执行结果中提取字段，嵌套字段使用 .字段名。</small>` : ''}
      <input aria-label="参数描述" data-schema-field="description" type="text" value="${escapeHtml(param.description || '')}" placeholder="参数描述">
      ${kind === 'input' ? `<label class="workflow-schema-required"><input data-schema-field="required" type="checkbox"${param.required ? ' checked' : ''}><span class="workflow-schema-toggle" aria-hidden="true"></span><span>必填</span></label>` : ''}
      <small class="workflow-schema-error" role="alert"></small>
    </div>`;
  }
  function schemaRows(kind, params, hintOverride = '') {
    const list = Array.isArray(params) ? params : (kind === 'input' ? defaultStartConfig.input_params : []);
    const title = { input: '用户输入', output: '输出', binding: '输入', 'node-output': '输出' }[kind];
    const hint = hintOverride || { input: '试运行时按这些参数填写内容，参数也会作为开始节点的输出。', output: '选择要返回的上游结果，类型自动跟随来源。', binding: '先连线，再选择上游结果；类型自动跟随。也可切换为固定值，无需填写引用代码。', 'node-output': '定义下游可引用的结果名称和类型。' }[kind];
    return `<section class="workflow-schema-section"><div class="workflow-schema-title"><strong>${title}</strong><button type="button" data-schema-add="${kind}">＋ 添加参数</button></div><small class="workflow-schema-hint">${hint}</small><div class="workflow-schema-list" data-schema-list="${kind}">${list.map(param => schemaRowMarkup(kind, param)).join('')}</div></section>`;
  }
  function nextSchemaParamName(kind, names, nodeType = 'node') {
    const prefix = kind === 'input' ? 'user_input' : `${nodeType}_${kind === 'binding' ? 'input' : 'output'}`;
    let name = prefix; let index = 1;
    while (names.includes(name)) name = `${prefix}${index++}`;
    return name;
  }
  function prefixedNodeOutputParams(nodeType, outputs = state.outputCatalog[nodeType] || [], config = {}) {
    return outputs.map(param => ({
      ...param,
      name: `${nodeType}_${param.name}`,
      type: nodeType === 'llm' && param.name === 'output' && config.output_format === 'json' ? 'Any' : param.type,
      source: `{{ result.${param.name === 'output' ? 'value' : param.name} }}`,
    }));
  }
  function parseTypedValue(raw, type, label, fieldId) {
    if (['String', 'text'].includes(type)) return raw;
    if (type === 'Any') { try { return JSON.parse(raw); } catch (_) { return raw; } }
    let value;
    try { value = JSON.parse(raw); } catch (_) { throw workflowFieldError(fieldId, `${label}请填写合法的${type}值`); }
    const valid = type === 'Integer' ? Number.isInteger(value) : ['Float', 'number'].includes(type) ? typeof value === 'number' : ['Boolean', 'boolean'].includes(type) ? typeof value === 'boolean' : ['Array', 'array', 'Array<String>'].includes(type) ? Array.isArray(value) && (type !== 'Array<String>' || value.every(item => typeof item === 'string')) : value !== null && typeof value === 'object' && !Array.isArray(value);
    if (!valid) throw workflowFieldError(fieldId, `${label}的类型必须是${type}`);
    return value;
  }
  function readSchemaRows(kind) {
    const names = new Set();
    return [...document.querySelectorAll(`[data-schema-row][data-schema-kind="${kind}"]`)].map(row => {
      const value = key => row.querySelector(`[data-schema-field="${key}"]`)?.value ?? '';
      const name = value('name').trim();
      if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(name)) { const error = new Error('参数名需以字母开头，仅包含字母、数字、下划线'); error.schemaRow = row; error.schemaField = 'name'; throw error; }
      if (names.has(name)) { const error = new Error(`参数名重复：${name}`); error.schemaRow = row; error.schemaField = 'name'; throw error; }
      names.add(name);
      const result = { name, type: value('type') || 'Any', description: value('description').trim() };
      if (['output', 'binding'].includes(kind)) {
        result.mode = value('mode') || 'reference';
        if (result.mode === 'constant') { try { result.value = parseTypedValue(value('value'), result.type, name); } catch (error) { error.schemaRow = row; error.schemaField = 'value'; throw error; } }
        else result.source = value('source').trim();
      } else if (kind === 'node-output') result.source = value('source').trim();
      else result.required = Boolean(row.querySelector('[data-schema-field="required"]')?.checked);
      return result;
    });
  }
  function handleSchemaClick(event) {
    const toggle = event.target.closest('[data-multi-toggle]');
    if (toggle) { event.preventDefault(); toggleMultiSelectPanel(toggle); return; }
    const fix = event.target.closest('[data-param-fix]');
    if (fix) {
      // 一键把引用的参数补成同名的本节点输入，再重绘面板（提示块随之消失）。
      event.preventDefault(); const node = itemById(state.selectedId); const list = $('workflowInspectorFields')?.querySelector('[data-schema-list="binding"]');
      const name = fix.dataset.paramFix;
      if (!node || !list || !name || declaredParamNames(node).has(name)) return;
      const source = bestBindingSource(node, name);
      list.insertAdjacentHTML('beforeend', schemaRowMarkup('binding', { name, type: referenceType(source) || 'Any', mode: 'reference', source }));
      state.nodeParamTouched.add(node.id);
      state.inspectorDirty = true; applyNodeInspector(true); return;
    }
    const add = event.target.closest('[data-schema-add]');
    if (add) {
      event.preventDefault(); const kind = add.dataset.schemaAdd; const list = $('workflowInspectorFields')?.querySelector(`[data-schema-list="${kind}"]`);
      const names = [...list.querySelectorAll('[data-schema-field="name"]')].map(input => input.value.trim());
      const node = itemById(state.selectedId);
      const name = nextSchemaParamName(kind, names, node?.type);
      list.insertAdjacentHTML('beforeend', schemaRowMarkup(kind, { name, type: kind === 'input' ? 'text' : 'Any' }));
      if (kind === 'binding' && state.selectedId) state.nodeParamTouched.add(state.selectedId);
      state.inspectorDirty = true; applyNodeInspector(false); return;
    }
    const template = event.target.closest('[data-python-template]');
    if (template) {
      event.preventDefault();
      const node = itemById(state.selectedId); const textarea = $('nodePythonCode');
      if (!node || !textarea) return;
      const fill = () => { textarea.value = pythonTemplate(node); textarea.dispatchEvent(new Event('input', { bubbles: true })); state.inspectorDirty = true; applyNodeInspector(false); textarea.focus(); };
      if (!textarea.value.trim()) { fill(); return; }
      uiConfirm('代码框里已有内容，确认用函数骨架覆盖吗？').then(ok => { if (ok) fill(); });
      return;
    }
    const remove = event.target.closest('[data-schema-remove]');
    if (remove) { event.preventDefault(); const row = remove.closest('[data-schema-row]'); if (row?.dataset.schemaKind === 'binding' && state.selectedId) state.nodeParamTouched.add(state.selectedId); row?.remove(); state.inspectorDirty = true; applyNodeInspector(false); }
  }
  function nodeOutputFields(node) {
    const cfg = node.config || {};
    const builtins = state.outputCatalog[node.type] || [];
    return schemaRows('node-output', cfg.output_params || builtins.map(param => ({ ...param, type: node.type === 'llm' && param.name === 'output' && cfg.output_format === 'json' ? 'Any' : param.type, source: `{{ result.${param.name === 'output' ? 'value' : param.name} }}` })));
  }
  function insertVariableControls(node) {
    document.querySelectorAll('#workflowInspectorFields [data-workflow-field]').forEach(control => {
      if (control.disabled || !['INPUT', 'TEXTAREA'].includes(control.tagName) || !['text', 'textarea'].includes(control.type) || ['nodeName', 'nodePythonCode', 'nodeSql', 'nodeProcedure'].includes(control.id)) return;
      const select = document.createElement('select'); select.className = 'workflow-insert-variable'; select.setAttribute('aria-label', `插入变量到${control.closest('label')?.querySelector('span')?.textContent || ''}`);
      select.innerHTML = referenceOptions(node.id, '', true); select.options[0].textContent = '＋ 插入变量';
      // 插入后补发 input：代码框（透明 textarea + 高亮层）只有收到 input 才会重绘，否则变量看不见。
      select.addEventListener('change', () => { if (!select.value) return; const from = control.selectionStart ?? control.value.length; const to = control.selectionEnd ?? from; control.setRangeText(select.value, from, to, 'end'); control.dispatchEvent(new Event('input', { bubbles: true })); select.value = ''; state.inspectorDirty = true; if (state.selectedId) state.nodeParamTouched.add(state.selectedId); applyNodeInspector(false); control.focus(); });
      control.insertAdjacentElement('afterend', select);
      if (node.type === 'http' && control.id === 'nodeHttpBody') {
        const hint = document.createElement('small'); hint.className = 'workflow-insert-variable-hint'; hint.textContent = '选择上游输出或开始参数，插入到光标位置。';
        select.insertAdjacentElement('afterend', hint);
      }
    });
  }
  // 多选下拉：勾选走 applyNodeInspector(false)（不重绘面板），所以摘要文字要自己跟着勾选更新。
  function enhanceMultiSelects() {
    document.querySelectorAll('#workflowInspectorFields .workflow-multi-select').forEach(host => {
      const search = host.querySelector('.workflow-multi-search');
      search?.addEventListener('input', () => {
        const query = search.value.trim().toLocaleLowerCase();
        host.querySelectorAll('.workflow-multi-option').forEach(option => { option.hidden = !option.textContent.toLocaleLowerCase().includes(query); });
        const empty = host.querySelector('.workflow-multi-empty');
        if (empty) empty.hidden = !!query;
        let noMatches = host.querySelector('.workflow-multi-no-matches');
        if (query && !host.querySelector('.workflow-multi-option:not([hidden])')) {
          if (!noMatches) { noMatches = document.createElement('p'); noMatches.className = 'workflow-multi-empty workflow-multi-no-matches'; noMatches.textContent = '没有匹配项'; host.querySelector('.workflow-multi-panel').appendChild(noMatches); }
          noMatches.hidden = false;
        } else if (noMatches) noMatches.hidden = true;
      });
      host.addEventListener('change', () => {
        const chosen = Array.from(host.querySelectorAll('input:checked')).map(input => input.value);
        host.dataset.empty = chosen.length ? '0' : '1';
        host.querySelector('.workflow-multi-summary').textContent = chosen.length ? chosen.join('、') : '未选择知识库';
      });
    });
  }
  function closeMultiSelectPanel(panel) {
    if (!panel || panel.classList.contains('hidden') || panel.classList.contains('manager-dropdown-closing')) return;
    panel.closest('.workflow-multi-select')?.querySelector('.workflow-multi-trigger')?.setAttribute('aria-expanded', 'false');
    const finish = () => { panel.classList.add('hidden'); panel.removeAttribute('aria-hidden'); };
    if (window.closeManagerDropdown) window.closeManagerDropdown(panel, finish);
    else finish();
  }
  function closeMultiSelectPanels(except = null) {
    document.querySelectorAll('.workflow-multi-panel').forEach(panel => {
      if (panel === except) return;
      closeMultiSelectPanel(panel);
    });
  }
  function toggleMultiSelectPanel(button) {
    const panel = button.closest('.workflow-multi-select')?.querySelector('.workflow-multi-panel'); if (!panel) return;
    const open = panel.classList.contains('hidden') || panel.classList.contains('manager-dropdown-closing');
    closeMultiSelectPanels(panel);
    if (open) {
      if (window.cancelManagerDropdownClose) window.cancelManagerDropdownClose(panel);
      panel.classList.remove('hidden'); panel.removeAttribute('aria-hidden');
      button.setAttribute('aria-expanded', 'true');
      panel.querySelector('.workflow-multi-search')?.focus();
    } else closeMultiSelectPanel(panel);
  }
  function workflowHighlight(source, language) {
    const tokenNames = { var: 'var', param: 'param', function: 'builtin' };
    return window.managerSyntaxHighlight
      ? window.managerSyntaxHighlight(source, language).replace(/syntax-token-(\w+)/g, (_, name) => `tok-${tokenNames[name] || name}`)
      : escapeHtml(source);
  }
  function highlightPython(code) { return workflowHighlight(code, 'python'); }
  function highlightSql(sql) { return workflowHighlight(sql, 'sql'); }
  function workflowTraceValueMarkup(value, emptyText = '') {
    const source = value == null ? null : typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    const content = source == null ? escapeHtml(emptyText) : window.managerSyntaxHighlightAuto ? window.managerSyntaxHighlightAuto(source) : escapeHtml(source);
    return `<pre>${content}</pre>`;
  }
  // 走原生 insertText 保留撤销栈，失败时退回 setRangeText。
  function insertCodeText(element, text) {
    if (typeof document.execCommand === 'function' && document.execCommand('insertText', false, text)) return;
    element.setRangeText(text, element.selectionStart ?? element.value.length, element.selectionEnd ?? element.value.length, 'end');
    element.dispatchEvent(new Event('input', { bubbles: true }));
  }
  function codeIndentAt(value, caret) {
    const lineStart = value.lastIndexOf('\n', caret - 1) + 1;
    const line = value.slice(lineStart, caret);
    const indent = (line.match(/^[ \t]*/) || [''])[0];
    return line.trimEnd().endsWith(':') ? `${indent}    ` : indent;
  }
  // 代码框：语法高亮（透明文字 textarea 叠在高亮层上）+ 换行继承缩进、冒号后自动缩进 4 空格。
  function enhanceCodeField(id, highlighter) {
    const textarea = $(id); if (!textarea || textarea.dataset.highlighted === '1') return;
    const wrapper = document.createElement('div'); wrapper.className = 'workflow-code-wrap';
    const view = document.createElement('pre'); view.className = 'workflow-code-view'; view.setAttribute('aria-hidden', 'true');
    textarea.parentNode.insertBefore(wrapper, textarea); wrapper.appendChild(view); wrapper.appendChild(textarea);
    textarea.dataset.highlighted = '1';
    const sync = () => { view.innerHTML = highlighter(`${textarea.value}\n`); view.scrollTop = textarea.scrollTop; view.scrollLeft = textarea.scrollLeft; };
    const syncScroll = () => { view.scrollTop = textarea.scrollTop; view.scrollLeft = textarea.scrollLeft; };
    textarea.addEventListener('input', sync);
    textarea.addEventListener('scroll', syncScroll);
    textarea.addEventListener('keydown', event => {
      if (event.isComposing || (event.key === 'Enter' && event.keyCode === 229) || (event.key !== 'Tab' && event.key !== 'Enter')) return;
      if (event.key === 'Tab') { event.preventDefault(); insertCodeText(textarea, '    '); return; }
      if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
      if ((textarea.selectionStart ?? 0) !== (textarea.selectionEnd ?? 0)) return;
      event.preventDefault();
      insertCodeText(textarea, `\n${codeIndentAt(textarea.value, textarea.selectionStart ?? textarea.value.length)}`);
    });
    sync();
  }
  function enhanceCodeFields() { enhanceCodeField('nodePythonCode', highlightPython); enhanceCodeField('nodeSql', highlightSql); }
  function nodeIoMarkup(node) {
    const cfg = node.config || {}; const inputs = node.type === 'start' ? (cfg.input_params || defaultStartConfig.input_params) : node.type === 'end' ? ((cfg.inputs || []).length ? cfg.inputs : (cfg.output_params || cfg.outputs || [{ name: 'output', type: 'Any', source: cfg.output || '' }])) : (cfg.inputs || []);
    const rows = inputs.slice(0, 4).map(param => `<div class="workflow-card-param"><code>${escapeHtml(param.name)}</code><span title="${escapeHtml(param.source || param.type || '')}">${escapeHtml(node.type === 'start' ? param.type : param.mode === 'constant' ? String(param.value) : referenceLabel(param.source) || '未绑定')}</span></div>`).join('');
    const outputs = outputSchema(node).slice(0, node.type === 'start' ? 0 : 4).map(param => `<div class="workflow-card-param"><code>${escapeHtml(param.name)}</code><span>${escapeHtml(param.type)}</span></div>`).join('');
    const entry = state.runDefinition === currentSnapshot() ? state.run?.output?.trace?.find(item => item.node_id === node.id) : null;
    return `<div class="workflow-card-io"><strong>${node.type === 'start' ? '用户输入 → 输出' : '输入'}</strong>${rows || '<small>无需输入参数</small>'}${inputs.length > 4 ? `<small>另有${inputs.length - 4}个参数</small>` : ''}</div>${node.type === 'start' ? '' : `<div class="workflow-card-io"><strong>输出</strong>${outputs || '<small>待配置</small>'}</div>`}${entry ? `<button type="button" class="workflow-node-run-status ${entry.status}" data-run-node="${escapeHtml(node.id)}">${statusLabel(entry.status)}${nodeRuntime(entry) ? ` · ${nodeRuntime(entry)}` : ''}</button>` : ''}`;
  }
  // 按参数类型给一个能直接跑通的占位值，生成的函数骨架不用改就能试运行。
  function pythonSampleValue(param) {
    const type = String(param?.type || 'Any');
    if (['String', 'text'].includes(type)) return '""';
    if (['Integer', 'Float', 'number'].includes(type)) return '0';
    if (['Boolean', 'boolean'].includes(type)) return 'False';
    if (['Array', 'array', 'Array<String>'].includes(type)) return '[]';
    if (['Object', 'object'].includes(type)) return '{}';
    return 'None';
  }
  // 按当前节点的「输入 / 输出」生成入口函数骨架：参数名 = 输入名，返回键名 = 输出名。
  function pythonTemplate(node) {
    const cfg = node?.config || {};
    const names = list => (Array.isArray(list) ? list : []).map(item => String(item?.name || '')).filter(name => /^[A-Za-z_][A-Za-z0-9_]*$/.test(name));
    const outputs = (Array.isArray(cfg.output_params) && cfg.output_params.length) ? cfg.output_params : [{ name: 'output', type: 'Any' }];
    const body = outputs.map(param => `        ${JSON.stringify(param.name)}: ${pythonSampleValue(param)},`).join('\n');
    return `def main(${names(cfg.inputs).join(', ')}):\n    # 参数名对应本节点「输入」，返回dict的键名对应本节点「输出」\n    return {\n${body}\n    }`;
  }
  function nodeFields(node) {
    const cfg = node.config || {}; let html = field('nodeName', '节点名称', 'text', node.name, '画布上显示的节点名称。'); html += '<div class="workflow-inspector-divider"></div>';
    if (node.type !== 'start') html += schemaRows('binding', cfg.inputs || [], node.type === 'end' ? '选择上游节点的输出作为本节点输入；回复模板里用 {{ params.参数名 }}引用。' : '');
    if (node.type === 'start') { html += schemaRows('input', cfg.input_params); html += '<details class="workflow-system-params"><summary>系统输出参数</summary>' + systemOutputs.map(param => `<div class="workflow-output-field"><code>${escapeHtml(param.name)}</code><span>${escapeHtml(param.type)}</span></div>`).join('') + '</details>'; }
    else if (node.type === 'end') { const legacyOutputs = cfg.output ? [{ name: 'output', type: 'String', source: cfg.output, description: '工作流最终输出' }] : defaultEndConfig.output_params; const templateMode = (cfg.response_mode || 'value') === 'template'; html += selectField('nodeResponseMode', '响应模式', cfg.response_mode || 'value', [['value', '直接返回参数值'], ['object', '返回参数对象'], ['template', '按模板返回文本']], '只有「按模板返回文本」会使用下面的回复模板。'); html += schemaRows('output', cfg.output_params || cfg.outputs || legacyOutputs); html += field('nodeResponseTemplate', '回复模板', 'textarea', cfg.template || '', templateMode ? '本节点参数直接用 {{ params.名称 }}（输入、输出都可以），输出也可写 {{ outputs.名称 }}。' : '当前响应模式不使用模板；把响应模式改成「按模板返回文本」后生效。', !templateMode); }
    else if (node.type === 'llm') { html += selectField('nodeModelConnection', '模型', cfg.model_config_id || '', [['', '默认 Chat 模型'], ...(state.models || []).map(item => [item.id, item.name]), ...((cfg.model_config_id && !(state.models || []).some(item=>item.id===cfg.model_config_id)) ? [[cfg.model_config_id, '已停用或不可用']] : [])]); html += selectField('nodePromptTemplate', '复用提示词模板', '', [['', '选择模板…'], ...state.templates.map(item => [item.identifier, item.identifier])], '选中后复制系统提示词、采样参数和输出格式，可继续编辑；模型使用应用配置。'); html += field('nodePrompt', '提示词', 'textarea', cfg.prompt || '', '从输入参数插入变量，模型收到的是替换后的实际内容。'); html += field('nodeSystemPrompt', '系统提示词', 'textarea', cfg.system_prompt || ''); html += selectField('nodeOutputFormat', '输出格式', cfg.output_format || 'text', [['text', '文本'], ['json', 'JSON']]); html += '<details class="workflow-advanced-settings"><summary>高级设置 · 采样与缓存</summary>'; html += `<div class="workflow-field-row">${field('nodeTemperature', 'Temperature', 'number', cfg.temperature ?? '', '范围0–1。')}</div>`; html += `<div class="workflow-field-row">${field('nodeTopP', 'Top P', 'number', cfg.top_p ?? '', '范围0–1。')}${checkboxField('nodeUseCache', '启用缓存', Boolean(cfg.use_cache))}</div>`; html += '</details>'; }
    else if (node.type === 'parse_file') { html += field('nodeFile', '文件输入', 'text', cfg.file ?? '', '支持单个文件或文件列表引用；扫描PDF页面会自动OCR。'); html += selectField('nodeFileMode', '解析模式', cfg.mode || 'auto', [['auto', '自动识别'], ['document', '文档'], ['image', '图片 / 多模态']]); html += field('nodeFilePrompt', '图片解析提示词', 'textarea', cfg.prompt || '', '图片文件请使用OCR识别节点。'); }
    else if (node.type === 'ocr') {
      html += field('nodeFile', '图片或文档输入', 'text', cfg.file ?? '', '支持图片、PDF、Word、PPT、Excel、文本及最多 20 个文件。');
      if (['auto','structured'].includes(cfg.mode)) {
        html += '<label class="workflow-field"><span>旧表格识别已退役，改用文字识别前请修改下游输出引用。</span><span><input type="checkbox" id="nodeConvertOcr"> 确认改用文字识别</span></label>';
      }
    }
    else if (node.type === 'python') {
      html += `<div class="workflow-code-guide"><strong>函数写法（推荐）</strong><small>在代码里定义一个函数：<b>参数名 = 本节点「输入」区里的参数名</b>，<b>返回dict的键名 = 本节点「输出」区里的参数名</b>。入口函数建议叫 <code>main</code>；整段代码只有一个顶层函数时，函数名随意。不写函数时按老脚本方式执行：直接给变量 <code>output</code> 赋值，仍可用 <code>inputs["参数名"]</code> 或 <code>input_data</code> 读输入、<code>print()</code> 打调试信息。</small><pre><code>${escapeHtml(pythonTemplate(node))}</code></pre><button type="button" data-python-template="1">把这段骨架写入代码框</button></div>`;
      html += field('nodePythonCode', 'Python代码', 'textarea', cfg.code || '', '运行于服务容器内的本地Python子进程，复用镜像依赖；文件读写、密钥访问、系统命令和网络访问代码会被拒绝。JSON中的file、filename等普通字段可正常处理。仅支持JSON入参/输出；安全校验不是完整沙箱，请只运行可信代码。');
    }
    else if (node.type === 'database') {
      const sources = (cfg.operation || 'query') === 'query' ? state.databaseSources?.read : state.databaseSources?.write;
      html += selectField('nodeDatabase', '业务数据源', cfg.data_source_id || '',
        [['', '请选择'], ...(sources || []).map(item => [item.id, item.name])]);
      html += selectField('nodeDatabaseOperation', '操作类型', cfg.operation || 'query', [['query', '查询'], ['insert', '新增'], ['update', '修改'], ['delete', '删除']]);
      html += field('nodeSql', 'SQL', 'textarea', cfg.sql || '', '多条 SQL 用分号分隔。查询模式仅支持 SELECT。');
      html += field('nodeParams', 'SQL 参数 JSON', 'textarea', JSON.stringify(cfg.params ?? [], null, 2), '使用 %s 绑定参数。多条 SQL 按语句顺序填入参数数组，例如 [[1], [2]]。');
      html += '<div class="workflow-schema-hint">事务内全部语句成功后提交。写入型节点的试跑也会写入所选库。</div>';
    }
    else if (node.type === 'rag') { html += field('nodeRagQuery', '检索问题', 'textarea', cfg.query || '', '支持模板表达式。'); html += multiSelectField('nodeCollections', '知识库', cfg.collections, '可多选；点开下拉勾选，一个都不选时该节点检索不到内容。'); html += `<div class="workflow-field-row">${field('nodeTopK', 'Top K', 'number', cfg.top_k ?? 5)}${field('nodeLlmTopN', '重排候选数', 'number', cfg.llm_top_n ?? 5)}</div>`; html += checkboxField('nodeRerank', '启用重排', cfg.rerank !== false); }
    else if (node.type === 'http') { html += selectField('nodeHttpMethod', '请求方法', cfg.method || 'GET', [['GET', 'GET'], ['POST', 'POST'], ['PUT', 'PUT'], ['PATCH', 'PATCH']]); html += field('nodeHttpUrl', '请求URL', 'text', cfg.url || '', '完整http/https地址，服务所在网络能访问即可。'); html += field('nodeHttpParams', 'Query参数JSON', 'textarea', JSON.stringify(cfg.query_params || {}, null, 2)); html += field('nodeHttpHeaders', 'Headers JSON', 'textarea', JSON.stringify(cfg.headers || {}, null, 2)); html += selectField('nodeHttpBodyType', '请求体类型', cfg.body_type || 'json', [['json', 'JSON'], ['multipart', 'multipart/form-data']]); html += field('nodeHttpBody', '请求体配置JSON', 'textarea', typeof cfg.body === 'string' ? cfg.body : JSON.stringify(cfg.body || {}, null, 2), 'JSON模式填写请求体；multipart模式使用 {"fields": {表单字段: 值}, "files": {文件字段: "{{ input.files }}"}}。'); }
    else if (node.type === 'document') { html += selectField('nodeDocumentFormat', '文件格式', cfg.format || 'markdown', [['markdown', 'Markdown'], ['word', 'Word'], ['excel', 'Excel'], ['image', '图片 / SVG图表']]); html += field('nodeDocumentFilename', '文件名', 'text', cfg.filename || 'workflow-output'); html += field('nodeDocumentContent', '内容表达式', 'textarea', cfg.content ?? '', 'Word、Excel、Markdown使用此内容生成文件。'); html += field('nodeDocumentChart', '图表配置JSON', 'textarea', JSON.stringify(cfg.chart || {}, null, 2), '图片格式使用labels、values、title生成SVG图表。'); }
    else if (node.type === 'condition') { html += field('nodeConditionLeft', '左值表达式', 'text', cfg.left ?? ''); html += selectField('nodeConditionOperator', '判断方式', cfg.operator || 'truthy', [['truthy', '有值 / 为真'], ['equals', '等于'], ['not_equals', '不等于'], ['contains', '包含'], ['gt', '大于'], ['gte', '大于等于'], ['lt', '小于'], ['lte', '小于等于']]); html += field('nodeConditionRight', '右值', 'text', cfg.right ?? '', '等于、包含和数值比较时使用。'); }
    else if (node.type === 'branch') html += field('nodeBranchRoute', '路由表达式', 'text', cfg.route || 'default', '下游连线的路由条件需填写相同值。');
    if (!['start', 'end'].includes(node.type)) html += nodeOutputFields(node);
    html += paramIssueMarkup(node);
    html += '<div id="workflowInspectorError" class="workflow-inline-error" role="alert"></div>';
    html += `<div class="workflow-field"><small>节点ID：${escapeHtml(node.id)}</small></div><button id="workflowApplyInspector" class="workflow-inspector-apply" type="button">应用节点配置</button>`;
    return html;
  }
  // 抽屉收起时保留内容，供退出动画显示。
  function setInspectorMode(mode) { const view = $('view-workflow'); if (view) view.dataset.inspector = mode; }
  function renderInspector() {
    const empty = $('workflowInspectorEmpty'); const fields = $('workflowInspectorFields'); const edgeFields = $('workflowEdgeFields'); const title = $('workflowInspectorTitle'); if (!empty || !fields || !edgeFields || !title) return;
    if (state.inspectorClosed) { setInspectorMode('closed'); return; }
    fields.classList.add('hidden'); edgeFields.classList.add('hidden'); empty.classList.add('hidden'); setInspectorMode('none');
    if (state.selectedEdge != null && state.current) {
      const edge = state.current.definition.edges[state.selectedEdge]; if (!edge) { state.selectedEdge = null; renderInspector(); return; }
      setInspectorMode('edge'); const source = itemById(edge.source); const target = itemById(edge.target); title.textContent = '连线配置'; edgeFields.classList.remove('hidden');
      edgeFields.innerHTML = `<div class="workflow-edge-title">${escapeHtml(source?.name || edge.source)} → ${escapeHtml(target?.name || edge.target)}</div><div class="workflow-edge-route">${source?.type === 'condition' ? '条件节点使用true/false路由；普通节点可留空。' : '普通连线无需配置路由。'}</div>${field('edgeWhen', '路由条件', 'text', edge.when || '', '例如：true、false或业务路由名。')}<button id="workflowApplyInspector" class="workflow-inspector-apply" type="button">应用连线配置</button>`;
      $('workflowApplyInspector').onclick = applyEdgeInspector; return;
    }
    const node = itemById(state.selectedId); if (!node) { empty.classList.remove('hidden'); title.textContent = '选择一个节点'; setInspectorMode(state.inspectorClosed ? 'closed' : 'none'); return; }
    let markup;
    try { markup = nodeFields(node); }
    catch (error) {
      fields.innerHTML = ''; fields.dataset.nodeId = ''; state.inspectorDirty = false;
      setInspectorMode('node'); title.textContent = '配置加载失败'; fields.textContent = `无法打开节点配置：${error.message}`; fields.classList.remove('hidden');
      return;
    }
    setInspectorMode('node'); title.textContent = node.name || labels[node.type] || node.type; fields.innerHTML = markup; fields.dataset.nodeId = node.id; fields.classList.remove('hidden'); $('workflowApplyInspector').onclick = () => applyNodeInspector(true); insertVariableControls(node); enhanceCodeFields(); enhanceMultiSelects(); state.inspectorDirty = false;
  }
  function clearWorkflowValidationErrors() {
    document.querySelectorAll('#workflowInspectorFields .workflow-field-error,#workflowInspectorFields .workflow-schema-error').forEach(error => { error.textContent = ''; });
    document.querySelectorAll('#workflowInspectorFields [aria-invalid="true"]').forEach(control => { control.removeAttribute('aria-invalid'); control.removeAttribute('aria-errormessage'); });
    text('workflowInspectorError', '');
  }
  function clearWorkflowValidationError(control) {
    const field = control.closest?.('.workflow-field'); const row = control.closest?.('[data-schema-row]');
    const error = field?.querySelector('[data-workflow-field-error]') || row?.querySelector('.workflow-schema-error');
    if (error) error.textContent = '';
    if (row) row.querySelectorAll('[aria-invalid="true"]').forEach(input => { input.removeAttribute('aria-invalid'); input.removeAttribute('aria-errormessage'); });
    else { control.removeAttribute?.('aria-invalid'); control.removeAttribute?.('aria-errormessage'); }
    const fallbackId = control.closest?.('#workflowInspectorFields') ? 'workflowInspectorError' : control.closest?.('#workflowRunPanel') ? 'workflowRunError' : control.closest?.('#workflowPublishDialog') ? 'workflowPublishError' : '';
    if (fallbackId) text(fallbackId, '');
  }
  function showWorkflowValidationError(error, fallbackId = 'workflowInspectorError') {
    const input = error.fieldId ? $(error.fieldId) : error.schemaRow?.querySelector(`[data-schema-field="${error.schemaField}"]`);
    const inline = input?.closest?.('.workflow-field')?.querySelector('[data-workflow-field-error]') || error.schemaRow?.querySelector('.workflow-schema-error');
    if (!inline) { text(fallbackId, error.message); return; }
    if (!inline.id) inline.id = 'workflowSchemaError';
    inline.textContent = error.message;
    input?.setAttribute('aria-invalid', 'true');
    input?.setAttribute('aria-errormessage', inline.id || 'workflowSchemaError');
    input?.focus?.(); input?.scrollIntoView?.({ block: 'nearest' });
    text(fallbackId, '');
  }
  function numberOrUndefined(value, fieldId) { if (String(value).trim() === '') return undefined; const number = Number(value); if (!Number.isFinite(number)) throw workflowFieldError(fieldId, '数值字段必须是数字'); return number; }
  function applyNodeInspector(refresh = true) {
    const node = itemById(state.selectedId); if (!node) return true;
    const panelNodeId = $('workflowInspectorFields')?.dataset?.nodeId;
    if (panelNodeId != null && panelNodeId !== node.id) { text('workflowValidationHint', '节点配置未正确加载，请重新选择节点后编辑'); return false; }
    if (!$('nodeName')) return true; const before = currentSnapshot(); const cfg = clone(node.config || {});
    try {
      const name = fieldValue('nodeName').trim() || node.id;
      if (node.type !== 'start') cfg.inputs = readSchemaRows('binding');
      if (document.querySelector('[data-schema-list="node-output"]')) cfg.output_params = readSchemaRows('node-output');
      if (node.type === 'start') { cfg.input_params = readSchemaRows('input'); }
      if (node.type === 'end') { cfg.response_mode = fieldValue('nodeResponseMode', 'value'); cfg.output_params = readSchemaRows('output'); cfg.template = fieldValue('nodeResponseTemplate').trim(); delete cfg.output; delete cfg.outputs; }
      if (node.type === 'llm') { cfg.model_config_id = fieldValue('nodeModelConnection', ''); cfg.prompt = fieldValue('nodePrompt'); cfg.system_prompt = fieldValue('nodeSystemPrompt'); cfg.output_format = fieldValue('nodeOutputFormat', 'text'); cfg.temperature = numberOrUndefined(fieldValue('nodeTemperature'), 'nodeTemperature'); cfg.top_p = numberOrUndefined(fieldValue('nodeTopP'), 'nodeTopP'); cfg.use_cache = Boolean($('nodeUseCache')?.checked); }
      else if (node.type === 'parse_file') { cfg.file = fieldValue('nodeFile'); cfg.mode = fieldValue('nodeFileMode', 'auto'); cfg.prompt = fieldValue('nodeFilePrompt'); }
      else if (node.type === 'ocr') { cfg.file = fieldValue('nodeFile'); if ($('nodeConvertOcr')?.checked || !cfg.mode) cfg.mode = 'text'; if (cfg.mode === 'text') delete cfg.merge_pages; }
      else if (node.type === 'python') cfg.code = fieldValue('nodePythonCode');
      else if (node.type === 'database') { cfg.database = 'mysql'; cfg.data_source_id = fieldValue('nodeDatabase', ''); cfg.operation = fieldValue('nodeDatabaseOperation', 'query'); if ($('nodeSql')) cfg.sql = fieldValue('nodeSql'); delete cfg.procedure; cfg.params = parseJsonField('nodeParams', [], 'SQL参数'); }
      else if (node.type === 'rag') { cfg.query = fieldValue('nodeRagQuery'); cfg.collections = multiSelectValues('nodeCollections'); cfg.top_k = Number(fieldValue('nodeTopK') || 5); cfg.llm_top_n = Number(fieldValue('nodeLlmTopN') || 5); cfg.rerank = Boolean($('nodeRerank')?.checked); }
      else if (node.type === 'http') { cfg.method = fieldValue('nodeHttpMethod', 'GET'); cfg.url = fieldValue('nodeHttpUrl'); cfg.query_params = parseJsonField('nodeHttpParams', {}, 'Query参数'); cfg.headers = parseJsonField('nodeHttpHeaders', {}, 'Headers'); cfg.body_type = fieldValue('nodeHttpBodyType', 'json'); const rawBody = fieldValue('nodeHttpBody').trim(); if (cfg.body_type === 'multipart') { cfg.body = parseJsonField('nodeHttpBody', {}, 'multipart请求体'); if (!cfg.body || typeof cfg.body !== 'object' || Array.isArray(cfg.body)) throw workflowFieldError('nodeHttpBody', 'multipart请求体必须是对象'); } else cfg.body = rawBody && /^[\[{]/.test(rawBody) ? parseJsonField('nodeHttpBody', rawBody, 'JSON Body') : rawBody; }
      else if (node.type === 'document') { cfg.format = fieldValue('nodeDocumentFormat', 'markdown'); cfg.filename = fieldValue('nodeDocumentFilename'); cfg.content = fieldValue('nodeDocumentContent'); cfg.chart = parseJsonField('nodeDocumentChart', {}, '图表配置'); }
      else if (node.type === 'condition') { cfg.left = fieldValue('nodeConditionLeft'); cfg.operator = fieldValue('nodeConditionOperator', 'truthy'); const raw = fieldValue('nodeConditionRight'); cfg.right = parseConditionRight(raw, cfg, state.current.definition); }
      else if (node.type === 'branch') cfg.route = fieldValue('nodeBranchRoute') || 'default';
      node.name = name; node.config = cfg; syncDefinitionReferenceTypes(state.current.definition); remember(before); state.inspectorDirty = false; clearWorkflowValidationErrors(); renderCanvas(); if (!refresh) syncParamWarning(node);
      if (refresh) renderInspector();
      else document.querySelectorAll('.workflow-insert-variable').forEach(select => { select.innerHTML = referenceOptions(node.id, '', true); select.options[0].textContent = '＋ 插入变量'; });
      return true;
    } catch (error) { showWorkflowValidationError(error); return false; }
  }
  function applyEdgeInspector() { if (state.selectedEdge == null || !state.current) return; const before = currentSnapshot(); const edge = state.current.definition.edges[state.selectedEdge]; const when = fieldValue('edgeWhen').trim(); if (when) edge.when = when; else delete edge.when; remember(before); renderCanvas(); renderInspector(); }
  function canEditCurrentWorkflow() { const user = typeof managerCurrentUser !== 'undefined' ? managerCurrentUser : null; return !state.current?.id || Boolean(user && (user.is_admin || state.current.created_by === user.username)); }
  function canRunCurrentWorkflow() { return Boolean(typeof managerCurrentUser !== 'undefined' && managerCurrentUser && state.current); }
  function applyWorkflowPermissions() {
    const editable = canEditCurrentWorkflow(), runnable = canRunCurrentWorkflow();
    for (const id of ['workflowRename', 'workflowDelete', 'workflowSave', 'workflowPublish', 'workflowUndo', 'workflowRedo']) { const control = $(id); if (control) setManagerPermission(control, editable, '无权修改该工作流，仅创建者或管理员可操作'); }
    for (const id of ['workflowRun', 'workflowInspectorRun']) { const control = $(id); if (control) setManagerPermission(control, runnable, '请先选择工作流并登录后试运行'); }
    const check = $('workflowCheck'); if (check) setManagerPermission(check, true);
    for (const id of ['workflowPalette', 'workflowNodes', 'workflowInspectorFields']) { const region = $(id); if (region) { region.inert = !editable; region.removeAttribute('data-manager-permission'); region.removeAttribute('aria-disabled'); region.classList.remove('manager-permission-denied'); } }
  }
  function renderEditor() { renderWorkflowSelect(); text('workflowDraftStatus', state.current ? (state.current.id ? `工作流 #${state.current.id} · 创建：${managerUserDisplayName(state.current.created_by || '__system__')}` : '本地草稿') : '未选择工作流'); if ($('workflowSaveState') && !state.current) text('workflowSaveState', '未保存'); renderCanvas(); renderInspector(); applyWorkflowPermissions(); }

  // 知识库下拉的选项来源；失败只清空列表，不能让工作流本身加载失败。
  async function loadCollectionNames() {
    try {
      const data = await api('/myai/apijson/chromadb/collections', { method: 'POST', body: '{}' });
      state.collections = (data.collections || []).map(item => ({ name: String(item.name || ''), count: Number(item.document_count ?? item.count ?? 0) })).filter(item => item.name);
    } catch (_) { state.collections = []; }
  }
  async function loadPromptTemplates() {
    try { state.templates = (await api('/myai/apijson/manager/templates')).templates || []; }
    catch (_) { state.templates = []; }
  }
  function applyPromptTemplate(identifier) {
    const node = itemById(state.selectedId); const template = state.templates.find(item => item.identifier === identifier);
    if (!node || node.type !== 'llm' || !template || !flushInspector()) return;
    const before = currentSnapshot();
    Object.assign(node.config, { system_prompt: template.prompt || '', temperature: template.temperature ?? undefined, top_p: template.top_p ?? undefined, output_format: template.expected_response_format === 'json' ? 'json' : 'text' });
    if (node.config.output_format === 'json') (node.config.output_params || []).forEach(spec => { if (spec.type === 'String' && /result\.(value|output)/.test(spec.source || '')) spec.type = 'Any'; });
    remember(before); renderInspector(); renderCanvas();
  }
  async function loadWorkflowDatabaseSources() {
    const [read, write] = await Promise.all(['workflow-read', 'workflow-write'].map(purpose =>
      api('/myai/apijson/manager/connections/data-source/options',
        {method: 'POST', body: JSON.stringify({purpose})})));
    state.databaseSources = {read: read.items, write: write.items};
  }
  async function loadWorkflowModels() {
    const result = await api('/myai/apijson/manager/connections/model/options', {method:'POST', body:'{}'});
    state.models = result.items;
  }
  async function loadWorkflows() {
    if (state.loading) return; state.loading = true;
    try { const [data, catalog] = await Promise.all([api('/myai/apijson/manager/workflows'), api('/myai/apijson/manager/workflows/node-types'), loadCollectionNames(), loadPromptTemplates(), loadWorkflowDatabaseSources(), loadWorkflowModels()]); state.outputCatalog = catalog.outputs || {}; state.items = data.workflows || []; await newWorkflow(); fitCanvas(); }
    catch (error) { text('workflowValidationHint', `工作流加载失败：${error.message}`); } finally { state.loading = false; }
  }
  async function selectWorkflow(id) {
    if (!id || String(id) === String(state.current?.id)) return;
    if (!await canLeaveWorkflow()) { renderWorkflowSelect(); return; }
    state.selecting = true;
    const current = state.current; const before = workflowSnapshot();
    try { const data = await api(`/myai/apijson/manager/workflows/${encodeURIComponent(id)}`); if (state.current !== current || state.inspectorDirty || workflowSnapshot() !== before) { renderWorkflowSelect(); text('workflowValidationHint', '加载期间发生了新修改，已保留当前工作流；请保存后再切换。'); return; } resetDebug(); state.current = data.workflow; state.current.definition = normalizeDefinition(state.current.definition); state.savedSnapshot = workflowSnapshot(); state.newNodeIds.clear(); state.nodeParamTouched.clear(); state.selectedId = null; state.selectedEdge = null; state.history = []; state.future = []; state.panX = 0; state.panY = 0; state.zoom = 1; renderEditor(); text('workflowSaveState', '已保存'); if (state.current.migration_issues?.length) text('workflowValidationHint', state.current.migration_issues.join('；')); }
    catch (error) { renderWorkflowSelect(); uiAlert(error.message); } finally { state.selecting = false; }
  }
  async function newWorkflow(requestName = false) {
    if (!await canLeaveWorkflow()) return;
    const defaultName = '未命名工作流';
    let name = defaultName;
    if (requestName) {
      const enteredName = await uiPrompt('请输入工作流名称', defaultName);
      if (enteredName === null || enteredName === false) return;
      name = enteredName.trim() || defaultName;
    }
    resetDebug(); state.newNodeIds.clear(); state.nodeParamTouched.clear(); state.current = { id: null, name, description: '', api_enabled: false, definition: defaultDefinition() }; state.savedSnapshot = workflowSnapshot(); state.selectedId = null; state.selectedEdge = null; state.inspectorClosed = true; state.history = []; state.future = []; state.panX = 0; state.panY = 0; state.zoom = 1; renderEditor(); text('workflowSaveState', '本地草稿');
  }
  // 复制以当前画布内容为源（含尚未保存的修改），立即创建一个归当前用户所有的新工作流。
  async function duplicateWorkflow() {
    if (state.saving || state.selecting || !state.current || !flushInspector()) return;
    const sourceName = String(state.current.name || '').trim() || '未命名工作流';
    const defaultName = `${sourceName} 副本`.slice(0, 120);
    const enteredName = await uiPrompt('请输入新工作流名称', defaultName);
    if (enteredName === null || enteredName === false) return;
    const name = String(enteredName).trim() || defaultName;
    const body = { name, description: state.current.description || '', definition: clone(state.current.definition) };
    try {
      const data = await api('/myai/apijson/manager/workflows', { method: 'POST', body: JSON.stringify(body) });
      const workflow = data.workflow; workflow.definition = normalizeDefinition(workflow.definition);
      const index = state.items.findIndex(item => String(item.id) === String(workflow.id));
      if (index >= 0) state.items[index] = workflow; else state.items.unshift(workflow);
      resetDebug(); state.newNodeIds.clear(); state.nodeParamTouched.clear(); state.current = workflow; state.savedSnapshot = workflowSnapshot(); state.selectedId = null; state.selectedEdge = null; state.inspectorClosed = true; state.history = []; state.future = []; state.panX = 0; state.panY = 0; state.zoom = 1; renderEditor(); text('workflowSaveState', '已保存');
    } catch (error) { uiAlert(`复制工作流失败：${error.message}`); }
  }
  function makeNodeId(type) { let index = 1; let id = type; while (itemById(id)) id = `${type}_${index++}`; return id; }
  // 一个节点可以连接多个下游节点：普通节点扇出到所有下游，条件/分支按路由匹配；
  // 同一路由也可以连接多条，未指定路由的连线按父节点的输出路由走。
  function addEdge(source, target, when = '') {
    if (!source || !target || source === target || !state.current) return false;
    const edges = state.current.definition.edges;
    if (edges.some(edge => edge.source === source && edge.target === target && String(edge.when || '') === when)) return false;
    const seen = new Set();
    const reachesSource = id => { if (id === source) return true; if (seen.has(id)) return false; seen.add(id); return edges.filter(edge => edge.source === id).some(edge => reachesSource(edge.target)); };
    if (reachesSource(target)) { uiAlert('这条连线会形成循环，请调整节点连接。'); return false; }
    const edge = { source, target }; if (when) edge.when = when; edges.push(edge); syncDefinitionReferenceTypes(state.current.definition); return true;
  }
  function isEmptyInputBinding(spec) {
    const mode = spec?.mode || 'reference';
    return mode === 'constant' && (spec.value === '' || spec.value == null)
      || mode === 'reference' && !String(spec.source || '').trim();
  }
  function isAutomaticInputBinding(spec, node) {
    return ['input', `${node?.type || 'node'}_input`].includes(spec?.name) && (isEmptyInputBinding(spec) || /^{{\s*nodes\.[A-Za-z_][A-Za-z0-9_-]*\.[^}]+\s*}}$/.test(String(spec.source || '').trim()));
  }
  function canAutoBindTarget(target, inputs) {
    if (state.nodeParamTouched.has(target.id)) return false;
    if (!inputs.length) return true;
    return inputs.length === 1 && isAutomaticInputBinding(inputs[0], target);
  }
  function canAutoBindEndOutput(spec) {
    return ['output', 'end_output'].includes(spec?.name) && (!String(spec.source || '').trim() || /^{{\s*nodes\.[A-Za-z_][A-Za-z0-9_-]*\.[^}]+\s*}}$/.test(String(spec.source || '').trim()));
  }
  // 连接本身就是数据流声明：目标节点没有明确手工绑定时，默认接收来源节点的第一个输出。
  function autoBindNewNode(target, source) {
    if (!target || !source || target.type === 'start') return false;
    const output = outputSchema(source).find(param => param && param.name) || { name: 'output', type: 'Any' };
    const sourceType = canonicalBindingType(output.type);
    target.config = target.config && typeof target.config === 'object' ? target.config : {};
    const inputs = Array.isArray(target.config.inputs) ? target.config.inputs : [];
    const connectedSources = new Set(upstreamNodes(target.id).map(node => node.id));
    if (inputs.some(spec => {
      const origin = String(spec.source || '').trim().match(/^{{\s*nodes\.([\w-]+)\./)?.[1];
      return spec.mode !== 'constant' && origin !== source.id && connectedSources.has(origin);
    })) return false;
    if (target.type === 'end') {
      if (!canAutoBindTarget(target, inputs)) return false;
      target.config.inputs = [{ name: 'end_input', type: sourceType, mode: 'reference', source: `{{ nodes.${source.id}.${output.name} }}` }];
      const outputParams = Array.isArray(target.config.output_params) ? target.config.output_params : [];
      if (!outputParams.length || (outputParams.length === 1 && canAutoBindEndOutput(outputParams[0]))) {
        target.config.output_params = [{ name: 'end_output', type: sourceType, mode: 'reference', source: `{{ nodes.${source.id}.${output.name} }}`, description: '工作流最终输出' }];
        delete target.config.output; delete target.config.outputs;
      }
      return true;
    }
    if (!canAutoBindTarget(target, inputs)) return false;
    const inputName = `${target.type}_input`;
    target.config.inputs = [{ name: inputName, type: sourceType, mode: 'reference', source: `{{ nodes.${source.id}.${output.name} }}` }];
    const primaryField = { llm: 'prompt', parse_file: 'file', ocr: 'file', rag: 'query', document: 'content', condition: 'left', branch: 'route' }[target.type];
    if (primaryField && (state.newNodeIds.has(target.id) || !String(target.config[primaryField] ?? '').trim() || String(target.config[primaryField]).trim() === '{{ params.input }}' || String(target.config[primaryField]).trim() === `{{ params.${inputName} }}`)) target.config[primaryField] = `{{ params.${inputName} }}`;
    return true;
  }
  let nodeFlight;
  function showAddedNode(node, button) {
    const card = document.querySelector(`#workflowNodes [data-node-id="${CSS.escape(node.id)}"]`);
    const viewport = $('workflowViewport').getBoundingClientRect();
    let target = card?.getBoundingClientRect();
    if (!target?.width || !target.height || !viewport.width || !viewport.height) return;
    const inset = 12;
    const left = clamp(target.left, viewport.left + inset, Math.max(viewport.left + inset, viewport.right - target.width - inset));
    const top = clamp(target.top, viewport.top + inset, Math.max(viewport.top + inset, viewport.bottom - target.height - inset));
    if (left !== target.left || top !== target.top) {
      state.panX += left - target.left;
      state.panY += top - target.top;
      applyViewportTransform();
      target = card.getBoundingClientRect();
    }
    if (!card.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const source = button.getBoundingClientRect();
    if (!source.width || !source.height) return;

    // The flight crosses the viewport's clipping boundary while the real card stays at its final coordinates.
    const ghost = card.cloneNode(true);
    ghost.removeAttribute('data-node-id');
    ghost.setAttribute('aria-hidden', 'true');
    ghost.inert = true;
    Object.assign(ghost.style, {
      position: 'fixed', left: `${target.left}px`, top: `${target.top}px`,
      width: `${card.offsetWidth}px`, height: `${card.offsetHeight}px`, boxSizing: 'border-box',
      transformOrigin: 'center', zIndex: '30', pointerEvents: 'none',
    });
    $('view-workflow').append(ghost);
    const scale = Math.min(source.width / target.width, source.height / target.height, 0.65) * state.zoom;
    const dx = source.left + source.width / 2 - target.left - card.offsetWidth / 2;
    const dy = source.top + source.height / 2 - target.top - card.offsetHeight / 2;
    const endX = (target.width - card.offsetWidth) / 2;
    const endY = (target.height - card.offsetHeight) / 2;
    const duration = 520;
    const hidden = card.animate([{ opacity: 0 }, { opacity: 0 }], { duration, fill: 'both' });
    const flight = ghost.animate([
      { transform: `translate(${dx}px, ${dy}px) scale(${scale})` },
      { transform: `translate(${endX}px, ${endY}px) scale(${state.zoom})` },
    ], { duration, easing: 'cubic-bezier(.32,.48,.32,1)', fill: 'both' });
    nodeFlight = flight;
    flight.onfinish = flight.oncancel = () => {
      ghost.remove();
      hidden.cancel();
      if (nodeFlight === flight) nodeFlight = null;
    };
  }
  function addNode(type, position = null, button = null) {
    if (!flushInspector()) return;
    if (!state.current) { newWorkflow().then(() => { if (state.current) addNode(type, position, button); }); return; } const existing = state.current.definition.nodes.find(node => node.type === type && ['start', 'end'].includes(type)); if (existing) { closeInspector(); return; }
    const before = currentSnapshot(); const nodes = state.current.definition.nodes; const selected = itemById(state.selectedId); const selectedPosition = selected ? nodePosition(selected) : { x: 450, y: 320 };
    const config = clone(defaults[type] || {});
    if (!['start', 'end'].includes(type)) config.output_params = prefixedNodeOutputParams(type, state.outputCatalog[type] || [], config);
    const node = { id: makeNodeId(type), type, name: nextNodeName(type, nodes), config, position: position || { x: selectedPosition.x + 310, y: selectedPosition.y } }; migrateInputs(node, state.current.definition); ensureParamBindings(node, state.current.definition); nodes.push(node);
    state.newNodeIds.add(node.id); state.nodeParamTouched.delete(node.id);
    state.selectedId = null; state.selectedEdge = null; state.inspectorClosed = true; remember(before); renderEditor();
    if (button) showAddedNode(node, button);
  }
  function deleteEdge(index) {
    if (!state.current) return;
    const edgeIndex = Number(index); if (!Number.isInteger(edgeIndex) || edgeIndex < 0 || edgeIndex >= state.current.definition.edges.length) return;
    const before = currentSnapshot(); state.current.definition.edges.splice(edgeIndex, 1); state.selectedEdge = null; remember(before); renderEditor();
  }
  function containsNodeReference(value, nodeId) {
    if (typeof value !== 'string') return false;
    let found = false;
    value.replace(templatePattern, (match, path) => { if (String(path).split('.')[0] === 'nodes' && String(path).split('.')[1] === nodeId) found = true; return match; });
    return found;
  }
  function removeNodeReferences(nodeId) {
    const nodes = state.current?.definition?.nodes || [];
    const cleanNode = value => {
      if (Array.isArray(value)) return value.map(cleanNode);
      if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, cleanNode(item)]));
      if (typeof value !== 'string') return value;
      return value.replace(templatePattern, (match, path) => { const parts = String(path).split('.'); return parts[0] === 'nodes' && parts[1] === nodeId ? '' : match; });
    };
    nodes.filter(node => node.id !== nodeId).forEach(node => {
      const cfg = node.config || {};
      const removedNames = new Set();
      if (Array.isArray(cfg.inputs)) {
        cfg.inputs = cfg.inputs.filter(spec => {
          const remove = spec?.mode !== 'constant' && containsNodeReference(spec?.source, nodeId);
          if (remove && spec.name) removedNames.add(spec.name);
          return !remove;
        }).map(cleanNode);
      }
      Object.keys(cfg).filter(key => key !== 'code' && key !== 'inputs').forEach(key => { cfg[key] = cleanNode(cfg[key]); });
      if (removedNames.size) {
        const cleanParams = value => {
          if (Array.isArray(value)) return value.map(cleanParams);
          if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, cleanParams(item)]));
          if (typeof value !== 'string') return value;
          return value.replace(templatePattern, (match, path) => removedNames.has(String(path).split('.')[1]) && String(path).split('.')[0] === 'params' ? '' : match);
        };
        Object.keys(cfg).filter(key => key !== 'code' && key !== 'inputs').forEach(key => { cfg[key] = cleanParams(cfg[key]); });
      }
    });
  }
  function deleteSelection() { if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权编辑该工作流，仅创建者或管理员可操作'); return; }
    if (!state.current) return;
    if (state.selectedEdge != null) { deleteEdge(state.selectedEdge); return; }
    const node = itemById(state.selectedId); if (!node || ['start', 'end'].includes(node.type)) return; const before = currentSnapshot();
    const card = document.querySelector(`.workflow-node-card[data-node-id="${CSS.escape(node.id)}"]`);
    if (card?.animate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const rect = card.getBoundingClientRect();
      if (rect.width && rect.height) {
        const ghost = card.cloneNode(true);
        ghost.removeAttribute('data-node-id'); ghost.setAttribute('aria-hidden', 'true'); ghost.inert = true;
        Object.assign(ghost.style, {position: 'fixed', left: `${rect.left}px`, top: `${rect.top}px`, width: `${card.offsetWidth}px`, height: `${card.offsetHeight}px`, margin: '0', boxSizing: 'border-box', transformOrigin: 'top left', transform: `scale(${rect.width / card.offsetWidth})`, zIndex: '1499', pointerEvents: 'none'});
        document.body.append(ghost);
        void animateManagerCardDelete(ghost, {collapse: false}).finally(() => ghost.remove());
      }
    }
    removeNodeReferences(node.id); state.current.definition.nodes = state.current.definition.nodes.filter(item => item.id !== node.id); state.current.definition.edges = state.current.definition.edges.filter(edge => edge.source !== node.id && edge.target !== node.id); state.newNodeIds.delete(node.id); state.nodeParamTouched.delete(node.id); state.selectedId = null; state.inspectorClosed = true; remember(before); renderEditor();
  }
  // 关闭配置面板：先提交未保存的改动，再取消选中并整块隐藏面板（画布吃掉这部分宽度）。
  function closeInspector() { if (!flushInspector()) return; state.inspectorClosed = true; state.selectedId = null; state.selectedEdge = null; renderCanvas(); renderInspector(); }
  function selectNode(id) { if (!flushInspector()) return; state.inspectorClosed = false; state.selectedId = id; state.selectedEdge = null; renderCanvas(); renderInspector(); }
  function selectEdge(index) { if (!flushInspector()) return; state.inspectorClosed = false; state.selectedEdge = Number(index); state.selectedId = null; renderCanvas(); renderInspector(); }
  function closeWorkflowMenus() { document.querySelectorAll('.workflow-node-popover').forEach(menu => menu.classList.add('hidden')); }
  function handleNodeAction(event) {
    const action = event.target.closest('[data-node-action]'); const card = event.target.closest('.workflow-node-card');
    if (!action || !card) return;
    event.preventDefault(); event.stopPropagation();
    const nodeId = card.dataset.nodeId;
    if (action.dataset.nodeAction === 'toggle-menu') {
      const menu = document.querySelector(`.workflow-node-card[data-node-id="${CSS.escape(nodeId)}"] .workflow-node-popover`);
      document.querySelectorAll('.workflow-node-popover').forEach(item => item.classList.add('hidden'));
      menu?.classList.toggle('hidden', false);
      return;
    }
    if (action.dataset.nodeAction === 'rename') {
      selectNode(nodeId);
      closeWorkflowMenus();
      requestAnimationFrame(() => { const input = $('nodeName'); input?.focus(); input?.select(); });
    } else if (action.dataset.nodeAction === 'delete') {
      if (!flushInspector()) return;
      state.selectedId = nodeId; state.selectedEdge = null;
      closeWorkflowMenus(); deleteSelection();
    }
  }
  async function handleWorkflowAction(event) {
    const action = event.target.closest('[data-workflow-action]')?.dataset.workflowAction; if (!action) return;
    if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权操作该工作流，仅创建者或管理员可操作'); return; }
    event.preventDefault(); event.stopPropagation(); closeWorkflowMenus();
    if (action === 'rename') { const name = await uiPrompt('请输入新的工作流名称', state.current?.name || '未命名工作流'); if (name === null || name === false) return; const nextName = name.trim() || '未命名工作流'; if (state.current && nextName !== state.current.name) { state.current.name = nextName; renderWorkflowSelect(); markDirty(); await saveWorkflow(); } return; }
    if (action !== 'delete' || !state.current?.id || !await uiConfirm(`确认删除工作流“${state.current.name || '未命名工作流'}”吗？`)) return;
    try { await api(`/myai/apijson/manager/workflows/${encodeURIComponent(state.current.id)}`, { method: 'DELETE' }); state.current = null; state.selectedId = null; state.selectedEdge = null; state.history = []; state.future = []; await loadWorkflows(); if (!state.current) await newWorkflow(); }
    catch (error) { uiAlert(`删除工作流失败：${error.message}`); }
  }
  function stagePoint(clientX, clientY) { const viewport = $('workflowViewport'); const rect = viewport.getBoundingClientRect(); return { x: (clientX - rect.left - state.panX) / state.zoom, y: (clientY - rect.top - state.panY) / state.zoom }; }
  // 按下节点先不改选中、也不打开配置面板：只有松开时判定为拖动才移动过，判定为点击才由 click 打开面板。
  function startMove(event, card) {
    if (state.moving || event.button > 0 || !flushInspector()) return;
    const node = itemById(card.dataset.nodeId);
    if (!node) return;
    state.moving = {
      node, card, pointerId: event.pointerId, definition: state.current.definition,
      startX: event.clientX, startY: event.clientY, zoom: state.zoom,
      original: nodePosition(node), before: currentSnapshot(), frame: null,
    };
    card.setPointerCapture?.(event.pointerId);
  }
  function movingEdges(drag) {
    const svg = $('workflowEdges');
    if (!svg) return [];
    const connected = [];
    drag.definition.edges.forEach((edge, index) => {
      const source = edge.source === drag.node.id;
      const target = edge.target === drag.node.id;
      if (!source && !target) return;
      const group = svg.querySelector(`[data-edge-index="${index}"]`);
      if (!group) return;
      const coordinates = edgeCoordinates(edge);
      if (!coordinates) return;
      connected.push({
        source, target, coordinates, path: group.querySelector('.workflow-edge-path'),
        label: group.querySelector('.workflow-edge-label'), control: group.querySelector('.workflow-edge-delete'),
      });
    });
    return connected;
  }
  function applyNodeMove(drag) {
    if (state.current?.definition !== drag.definition || !drag.card.isConnected) return;
    const dx = (drag.clientX - drag.startX) / drag.zoom;
    const dy = (drag.clientY - drag.startY) / drag.zoom;
    const x = drag.original.x + dx;
    const y = drag.original.y + dy;
    if (x === drag.node.position?.x && y === drag.node.position?.y) return;
    // Measure before the first layout write, then translate the cached endpoints in stage coordinates.
    drag.edges ??= movingEdges(drag);
    drag.node.position = { x, y };
    drag.card.style.left = `${x}px`;
    drag.card.style.top = `${y}px`;
    for (const { source, target, coordinates, path, label, control } of drag.edges) {
      const sx = coordinates.sx + (source ? dx : 0);
      const sy = coordinates.sy + (source ? dy : 0);
      const tx = coordinates.tx + (target ? dx : 0);
      const ty = coordinates.ty + (target ? dy : 0);
      const centerX = (sx + tx) / 2;
      const centerY = (sy + ty) / 2;
      path.setAttribute('d', edgePath({ sx, sy, tx, ty }));
      label?.setAttribute('x', centerX);
      label?.setAttribute('y', centerY - 7);
      control.setAttribute('transform', `translate(${centerX} ${centerY})`);
    }
  }
  function moveNode(event) {
    const drag = state.moving;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (!drag.active && Math.abs(event.clientX - drag.startX) < dragStartDistance
      && Math.abs(event.clientY - drag.startY) < dragStartDistance) return;
    drag.active = true;
    drag.clientX = event.clientX;
    drag.clientY = event.clientY;
    drag.frame ??= requestAnimationFrame(() => {
      drag.frame = null;
      applyNodeMove(drag);
    });
  }
  function finishMove(event) {
    const drag = state.moving;
    if (!drag || (event && drag.pointerId !== event.pointerId)) return;
    state.moving = null;
    if (drag.frame !== null) cancelAnimationFrame(drag.frame);
    if (!drag.active || state.current?.definition !== drag.definition) return;
    if (event?.type === 'pointerup') {
      drag.clientX = event.clientX;
      drag.clientY = event.clientY;
    }
    applyNodeMove(drag);
    remember(drag.before);
    state.suppressNodeSelect = true;
  }
  function startConnection(event, port) { const node = itemById(port.closest('[data-node-id]')?.dataset.nodeId); if (!node) return; const point = stagePoint(event.clientX, event.clientY); state.connecting = { source: node.id, route: port.dataset.route || '', x: point.x, y: point.y }; port.classList.add('connecting'); port.setPointerCapture?.(event.pointerId); renderEdges(); }
  function moveConnection(event) { if (!state.connecting) return; const point = stagePoint(event.clientX, event.clientY); state.connecting.x = point.x; state.connecting.y = point.y; renderEdges(); }
  function finishConnection(event) { if (!state.connecting) return; const connection = state.connecting; const targetPort = document.elementFromPoint(event.clientX, event.clientY)?.closest?.('.workflow-node-port.input'); const targetId = targetPort?.closest('[data-node-id]')?.dataset.nodeId; if (targetId && targetId !== connection.source && state.current) { const before = currentSnapshot(); if (addEdge(connection.source, targetId, connection.route)) { autoBindNewNode(itemById(targetId), itemById(connection.source)); remember(before); state.selectedEdge = state.current.definition.edges.length - 1; state.selectedId = null; } } document.querySelectorAll('.workflow-node-port.connecting').forEach(port => port.classList.remove('connecting')); state.connecting = null; renderEditor(); }
  function startPan(event) { state.suppressCanvasClick = false; state.panning = { x: event.clientX, y: event.clientY, panX: state.panX, panY: state.panY, moved: false }; $('workflowViewport')?.classList.add('is-panning'); }
  function movePan(event) { if (!state.panning) return; state.panX = state.panning.panX + event.clientX - state.panning.x; state.panY = state.panning.panY + event.clientY - state.panning.y; if (Math.abs(event.clientX - state.panning.x) >= dragStartDistance || Math.abs(event.clientY - state.panning.y) >= dragStartDistance) state.panning.moved = true; applyViewportTransform(); }
  function finishPan() { if (!state.panning) return; state.suppressCanvasClick = state.panning.moved; $('workflowViewport')?.classList.remove('is-panning'); state.panning = null; }
  function zoomAt(nextZoom, clientX, clientY) { finishMove(); const viewport = $('workflowViewport'); const rect = viewport.getBoundingClientRect(); const localX = clientX == null ? rect.width / 2 : clientX - rect.left; const localY = clientY == null ? rect.height / 2 : clientY - rect.top; const stageX = (localX - state.panX) / state.zoom; const stageY = (localY - state.panY) / state.zoom; state.zoom = clamp(nextZoom, 0.05, 1.6); state.panX = localX - stageX * state.zoom; state.panY = localY - stageY * state.zoom; applyViewportTransform(); }
  function fitCanvas() {
    const viewport = $('workflowViewport'); const nodes = state.current?.definition?.nodes || [];
    if (!viewport || !nodes.length) return;
    const cards = [...document.querySelectorAll('#workflowNodes .workflow-node-card')];
    const bounds = nodes.map(node => { const card = cards.find(item => item.dataset.nodeId === node.id); return { ...nodePosition(node), width: card?.offsetWidth || 300, height: card?.offsetHeight || 300 }; });
    const minX = Math.min(...bounds.map(item => item.x)); const minY = Math.min(...bounds.map(item => item.y));
    const width = Math.max(1, Math.max(...bounds.map(item => item.x + item.width)) - minX);
    const height = Math.max(1, Math.max(...bounds.map(item => item.y + item.height)) - minY);
    const boundsRect = viewport.getBoundingClientRect();
    const rect = {width: viewport.clientWidth || boundsRect.width, height: viewport.clientHeight || boundsRect.height};
    const panel = !state.inspectorClosed ? document.querySelector('.workflow-right-panel') : null;
    const availableWidth = Math.max(120, rect.width - (panel?.getBoundingClientRect?.().width || 0));
    state.zoom = clamp(Math.min((availableWidth - 60) / width, (rect.height - 60) / height), 0.05, 1.15);
    state.panX = (availableWidth - width * state.zoom) / 2 - minX * state.zoom;
    state.panY = (rect.height - height * state.zoom) / 2 - minY * state.zoom; applyViewportTransform();
  }
  function resetZoom() { zoomAt(1); }

  async function saveWorkflow() {
    if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权保存该工作流，仅创建者或管理员可操作'); return false; }
    if (state.saving || state.selecting || !state.current || !flushInspector()) return false;
    const current = state.current; const name = String(current.name || '').trim();
    if (!name) { uiAlert('工作流名称不能为空'); return false; }
    const submitted = workflowSnapshot(); const body = JSON.parse(submitted);
    state.saving = true; text('workflowSaveState', '保存中…');
    try {
      const url = current.id ? `/myai/apijson/manager/workflows/${current.id}` : '/myai/apijson/manager/workflows';
      const data = await api(url, { method: current.id ? 'PUT' : 'POST', body: JSON.stringify(body) });
      data.workflow.definition = normalizeDefinition(data.workflow.definition);
      const index = state.items.findIndex(item => String(item.id) === String(data.workflow.id));
      if (index >= 0) state.items[index] = data.workflow; else state.items.unshift(data.workflow);
      if (state.current !== current) return false;
      const changed = state.inspectorDirty || workflowSnapshot() !== submitted;
      current.id = data.workflow.id;
      state.savedSnapshot = workflowSnapshot(data.workflow);
      if (!changed) { state.current = data.workflow; renderEditor(); text('workflowSaveState', '已保存'); }
      else { renderWorkflowSelect(); markDirty(); }
      return !changed;
    } catch (error) { markDirty(); uiAlert(error.message); return false; }
    finally { state.saving = false; }
  }
  function openPublishDialog() {
    const start = state.current?.definition?.nodes?.find(node => node.type === 'start');
    const params = start?.config?.input_params || [];
    $('workflowApiName').value = state.current?.api_name || state.current?.name || '';
    $('workflowApiMethod').value = state.current?.api_method || 'POST';
    $('workflowApiDescription').value = state.current?.api_description ?? state.current?.description ?? '';
    const method = $('workflowApiMethod');
    method.disabled = params.some(param => ['file', 'image', 'File'].includes(param.type));
    if (method.disabled) method.value = 'POST';
    text('workflowPublishError', ''); $('workflowPublishDialog').classList.remove('hidden'); $('workflowApiName').focus();
  }
  function closePublishDialog() { $('workflowPublishDialog')?.classList.add('hidden'); }
  async function publishWorkflow() {
    if (!canEditCurrentWorkflow() || !state.current || !flushInspector() || (await reportParamIssues()) || !(await saveWorkflow())) return;
    openPublishDialog();
  }
  async function submitPublishWorkflow() {
    if (!canEditCurrentWorkflow()) { showManagerPermissionToast('无权操作该工作流，仅创建者或管理员可操作'); return; }
    const apiName = fieldValue('workflowApiName').trim();
    if (!apiName) { showWorkflowValidationError(workflowFieldError('workflowApiName', '接口名称不能为空'), 'workflowPublishError'); $('workflowApiName').focus(); return; }
    const payload = { api_name: apiName, api_method: fieldValue('workflowApiMethod'), api_description: fieldValue('workflowApiDescription').trim() };
    $('workflowPublishSubmit').disabled = true;
    try {
      await api(`/myai/apijson/manager/workflows/${state.current.id}/publish`, { method: 'POST', body: JSON.stringify(payload) });
      Object.assign(state.current, { api_enabled: true, api_name: payload.api_name, api_method: payload.api_method, api_description: payload.api_description });
      const item = state.items.find(workflow => String(workflow.id) === String(state.current.id)); if (item) Object.assign(item, state.current);
      closePublishDialog(); renderEditor();
      await openPublishedApis();
    } catch (error) { text('workflowPublishError', error.message); }
    finally { $('workflowPublishSubmit').disabled = false; }
  }
  function closeRunPanel() { $('workflowRunPanel')?.classList.add('hidden'); }
  function handleWorkflowCanvasClick(event) {
    if (state.suppressCanvasClick) { state.suppressCanvasClick = false; return; }
    if (event.target.closest?.('.workflow-node-card,.workflow-edge-path,.workflow-node-menu-wrap,[data-run-node]')) return;
    closeRunPanel(); closeInspector();
  }
  function renderPublishedApis() {
    const list = $('workflowApiList');
    if (!list) return;
    const allApis = state.publishedApis;
    if (!allApis.length) {
      state.publishedApiPage = 1;
      list.innerHTML = '<div class="workflow-api-empty">暂无已发布API。发布工作流后会显示在这里。</div>';
      return;
    }
    const query = state.publishedApiQuery.toLocaleLowerCase();
    const apis = allApis.filter(item => `${item.name || ''} ${location.origin}${item.url || ''}`.toLocaleLowerCase().includes(query));
    if (!apis.length) {
      state.publishedApiPage = 1;
      list.innerHTML = '<div class="workflow-api-empty">没有匹配的已发布API。</div>';
      return;
    }
    const totalPages = Math.ceil(apis.length / PUBLISHED_API_PAGE_SIZE);
    state.publishedApiPage = clamp(state.publishedApiPage, 1, totalPages);
    const start = (state.publishedApiPage - 1) * PUBLISHED_API_PAGE_SIZE;
    const cards = apis.slice(start, start + PUBLISHED_API_PAGE_SIZE).map(item => {
      const params = (item.input_params || []).map(param => `<div class="workflow-api-param"><strong>${escapeHtml(param.name || '')}</strong><span>${escapeHtml(param.type || 'Any')}${param.required ? ' · 必填' : ' · 可选'}</span><small>${escapeHtml(param.description || '')}</small></div>`).join('') || '<div class="workflow-api-no-params">无请求参数</div>';
      const url = `${location.origin}${item.url}`;
      const example = item.method === 'GET' ? new URLSearchParams((item.input_params || []).map(param => [param.name, `<${param.type || 'Any'}>`])).toString() : JSON.stringify({ input: Object.fromEntries((item.input_params || []).map(param => [param.name, `<${param.type || 'Any'}>`])) }, null, 2);
      const workflow = state.items?.find(value => String(value.id) === String(item.id));
      const user = typeof managerCurrentUser !== 'undefined' ? managerCurrentUser : null;
      const permission = user && (user.is_admin || workflow?.created_by === user.username) ? '' : 'data-manager-permission="无权修改该工作流API，仅创建者或管理员可操作" aria-disabled="true"';
      return `<article class="workflow-api-card" data-api-id="${escapeHtml(item.id)}"><div class="workflow-api-card-head"><div><h3>${escapeHtml(item.name || '未命名工作流')}</h3><p>${escapeHtml(item.description || '暂无描述')}</p></div><div class="workflow-api-actions"><button class="workflow-text-btn workflow-api-edit" ${permission} type="button">编辑接口</button><button class="workflow-text-btn workflow-api-workflow" type="button">编辑工作流</button><button class="workflow-text-btn workflow-api-delete" ${permission} type="button">删除</button></div></div><div class="workflow-api-url"><b>${escapeHtml(item.method || 'POST')}</b><code>${escapeHtml(url)}</code><button class="workflow-api-copy" type="button">复制</button></div><div class="workflow-api-auth">鉴权：管理台会话，或MyAIAgent 会话（系统策略默认允许）</div><h4>请求参数${item.method === 'GET' ? '（URL查询参数）' : '（JSON body的input对象）'}</h4><div class="workflow-api-params">${params}</div><pre class="workflow-api-example">${escapeHtml(example)}</pre></article>`;
    }).join('');
    const pagination = totalPages > 1 ? `<nav class="workflow-api-pagination" aria-label="已发布API分页"><button type="button" data-api-page="${state.publishedApiPage - 1}"${state.publishedApiPage <= 1 ? ' disabled' : ''}>上一页</button><span aria-live="polite">第${state.publishedApiPage} / ${totalPages}页，共${apis.length}个接口</span><button type="button" data-api-page="${state.publishedApiPage + 1}"${state.publishedApiPage >= totalPages ? ' disabled' : ''}>下一页</button></nav>` : '';
    list.innerHTML = cards + pagination;

  }
  async function openPublishedApis() {
    const panel = $('workflowApiPanel'); if (!panel) return;
    closeRunPanel();
    panel.classList.remove('hidden'); state.publishedApisOpen = true; $('view-workflow')?.setAttribute('data-api-panel', 'open');
    const list = $('workflowApiList'); list.innerHTML = '<div class="workflow-api-empty">正在加载已发布API…</div>';
    try {
      const data = await api('/myai/apijson/manager/workflows/published');
      state.publishedApis = Array.isArray(data.apis) ? data.apis : [];
      renderPublishedApis();
    } catch (error) { state.publishedApis = []; state.publishedApiPage = 1; list.innerHTML = `<div class="workflow-api-empty workflow-api-error">加载失败：${escapeHtml(error.message)}</div>`; }
  }
  function togglePublishedApis() {
    if (state.publishedApisOpen) closePublishedApis();
    else openPublishedApis();
  }
  function closePublishedApis() {
    state.publishedApisOpen = false; $('workflowApiPanel')?.classList.add?.('hidden'); $('view-workflow')?.removeAttribute?.('data-api-panel'); $('workflowMore')?.focus?.();
  }
  function updatePublishedApiSearch() {
    state.publishedApiQuery = $('workflowApiSearch')?.value.trim() || '';
    state.publishedApiPage = 1;
    renderPublishedApis();
  }
  async function handlePublishedApiAction(event) {
    const pageButton = event.target.closest('.workflow-api-pagination [data-api-page]');
    if (pageButton) {
      if (!pageButton.disabled) {
        state.publishedApiPage = Number(pageButton.dataset.apiPage) || 1;
        renderPublishedApis();
      }
      return;
    }
    const card = event.target.closest('.workflow-api-card'); if (!card) return;
    const id = card.dataset.apiId;
    if (event.target.closest('.workflow-api-copy')) {
      const code = card.querySelector('.workflow-api-url code')?.textContent || '';
      try { await copyManagerText(code); text('workflowApiTitle', '已复制API地址'); setTimeout(() => text('workflowApiTitle', '已发布API'), 1500); } catch (_) { uiAlert(`API地址：${code}`); }
    } else if (event.target.closest('.workflow-api-edit') || event.target.closest('.workflow-api-workflow')) {
      if (!await canLeaveWorkflow()) return;
      const editApi = Boolean(event.target.closest('.workflow-api-edit'));
      $('workflowApiPanel').classList.add('hidden'); $('view-workflow')?.removeAttribute('data-api-panel'); await selectWorkflow(id);
      if (editApi && String(state.current?.id) === String(id)) await publishWorkflow();
    } else if (event.target.closest('.workflow-api-delete')) {
      const name = card.querySelector('h3')?.textContent || '此工作流';
      if (!await uiConfirm(`确认撤销“${name}”的API发布吗？工作流本身会保留。`)) return;
      try { await api(`/myai/apijson/manager/workflows/${encodeURIComponent(id)}/publish`, { method: 'DELETE' }); const item = state.items.find(workflow => String(workflow.id) === String(id)); if (item) item.api_enabled = false; if (String(state.current?.id) === String(id)) state.current.api_enabled = false; await openPublishedApis(); }
      catch (error) { uiAlert(`撤销发布失败：${error.message}`); }
    }
  }
  function flushInspector() {
    if (state.inspectorDirty && !applyNodeInspector(false)) return false;
    if (state.selectedEdge != null && $('edgeWhen')) {
      const edge = state.current?.definition.edges[state.selectedEdge];
      if (edge) { const before = currentSnapshot(); const when = fieldValue('edgeWhen').trim(); if (when) edge.when = when; else delete edge.when; remember(before); }
    }
    return true;
  }
  function resetDebug() {
    text('workflowValidationHint', '先连线，再选上游变量 · 引用类型自动跟随');
    state.runGeneration += 1; state.run = null; state.runDefinition = ''; state.runBusy = false; state.debugValues = {};
    if ($('workflowRunUseJson')) $('workflowRunUseJson').checked = false;
    $('workflowRunJsonFields')?.classList?.add('hidden'); $('workflowRunForm')?.classList?.remove('hidden');
    if ($('workflowRunInput')) $('workflowRunInput').value = '{}';
    $('workflowRunPanel')?.classList?.add('hidden');
    updateRunButtons();
    if ($('workflowRunHistory')) $('workflowRunHistory').disabled = false;
    if ($('workflowRunForm')) $('workflowRunForm').dataset.workflow = '';
    text('workflowRunResult', '运行完成后将在此显示最终结果。'); text('workflowRunTrace', ''); text('workflowRunFiles', '');
  }
  function statusLabel(status) { return ({ queued: '排队中', running: '运行中', cancelling: '正在停止', cancelled: '已停止', succeeded: '成功', failed: '失败', skipped: '未执行' })[status] || status; }
  function updateRunButtons() {
    const submit = $('workflowRunSubmit'); if (submit) submit.disabled = state.runBusy;
    const stop = $('workflowRunStop');
    if (stop) {
      stop.disabled = !['queued', 'running'].includes(state.run?.status);
      const label = $('workflowRunStopLabel'); if (label) label.textContent = state.run?.status === 'cancelling' ? '正在停止…' : '停止';
    }
  }
  function runDuration(elapsedMs) {
    const duration = Number(elapsedMs); if (!Number.isFinite(duration)) return '';
    const seconds = Math.max(0, Math.floor(duration / 1000)); const hours = Math.floor(seconds / 3600); const minutes = Math.floor((seconds % 3600) / 60); const remainder = seconds % 60;
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}` : `${minutes}:${String(remainder).padStart(2, '0')}`;
  }
  function nodeRuntime(entry) {
    const elapsed = Number(entry.duration_ms ?? entry.elapsed_ms);
    if (!Number.isFinite(elapsed)) return '';
    return elapsed < 1000 ? `${Math.floor(elapsed)} ms` : `${(elapsed / 1000).toFixed(1)} s`;
  }
  function debugSpecs() { return state.current?.definition.nodes.find(node => node.type === 'start')?.config.input_params || defaultStartConfig.input_params; }
  function openRunPanel() {
    if (!canRunCurrentWorkflow() || !state.current || !flushInspector()) return;
    state.inspectorClosed = true; renderInspector();
    const opening = $('workflowRunPanel').classList.contains('hidden');
    $('workflowRunPanel').classList.remove('hidden');
    if (opening) loadRunHistory();
    const form = $('workflowRunForm');
    const signature = JSON.stringify([state.current.id, debugSpecs()]);
    if (form.dataset.workflow !== signature && !state.runBusy) {
      form.querySelectorAll('[data-run-input]').forEach(control => { if (control.type !== 'file') state.debugValues[control.dataset.runInput] = control.value; });
      form.dataset.workflow = signature;
      form.innerHTML = debugSpecs().map((param, index) => {
        const type = inputTypeAliases[param.type] || param.type; const id = `workflowDebugInput${index}`;
        const attrs = `id="${id}" data-run-input="${escapeHtml(param.name)}" data-run-type="${escapeHtml(type)}"${param.required ? ' required' : ''}`;
        const value = state.debugValues[param.name] ?? param.default ?? '';
        const raw = typeof value === 'object' ? JSON.stringify(value) : String(value);
        let control;
        if (['file', 'image', 'File'].includes(type)) control = `<input ${attrs} type="file" multiple${type === 'image' ? ' accept="image/*"' : ''}>`;
        else if (type === 'boolean') control = `<select ${attrs}><option value="">请选择</option><option value="true"${raw === 'true' ? ' selected' : ''}>是 / true</option><option value="false"${raw === 'false' ? ' selected' : ''}>否 / false</option></select>`;
        else if (type === 'number' || type === 'Integer') control = `<input ${attrs} type="number" step="${type === 'Integer' ? '1' : 'any'}" value="${escapeHtml(raw)}">`;
        else control = `<textarea ${attrs} rows="${['array', 'object'].includes(type) ? 3 : 4}" placeholder="${escapeHtml(['array', 'object'].includes(type) ? '输入JSON' + (type === 'array' ? '数组，例如[1, 2]' : '对象，例如{"key": "value"}') : param.description || '请输入' + param.name)}">${escapeHtml(raw)}</textarea>`;
        return `<label class="workflow-field" for="${id}"><span>${escapeHtml(param.description || param.name)} ${param.required ? '<b class="workflow-required">*</b>' : ''}<small>${escapeHtml(param.name)} · ${escapeHtml(param.type)}</small></span>${control}<small id="${id}Error" class="workflow-field-error" data-workflow-field-error role="alert"></small></label>`;
      }).join('') || '<p class="workflow-schema-hint">当前工作流无需用户输入，点击开始运行即可。</p>';
    }
    if (!state.run) { text('workflowRunState', '填写输入后开始运行'); text('workflowRunError', ''); }
  }
  function readRunInput() {
    if ($('workflowRunUseJson').checked) {
      const value = parseJsonField('workflowRunInput', {}, '调试输入');
      if (!value || typeof value !== 'object' || Array.isArray(value)) throw workflowFieldError('workflowRunInput', '调试输入必须是JSON对象');
      return { input: value, files: [] };
    }
    const input = {}; const files = [];
    for (const control of $('workflowRunForm').querySelectorAll('[data-run-input]')) {
      const name = control.dataset.runInput; const type = control.dataset.runType;
      if (control.type === 'file') {
        if (control.required && !control.files.length) throw workflowFieldError(control.id, `请上传${name}`);
        [...control.files].forEach(file => files.push({ name, file })); continue;
      }
      state.debugValues[name] = control.value;
      if (!control.value.trim()) { if (control.required) throw workflowFieldError(control.id, `请填写${name}`); continue; }
      input[name] = type === 'text' ? control.value : parseTypedValue(control.value, type, name, control.id);
    }
    return { input, files };
  }
  function renderRun(run) {
    state.run = run;
    const elapsed = runDuration(run.elapsed_ms);
    const elapsedLabel = elapsed ? ` · ${['queued', 'running', 'cancelling'].includes(run.status) ? '已运行' : '用时'} ${elapsed}` : '';
    text('workflowRunState', statusLabel(run.status) + elapsedLabel + (!state.runDefinition ? '（历史记录）' : state.runDefinition !== currentSnapshot() ? '（配置已修改）' : ''));
    updateRunButtons();
    const result = run.output;
    if ($('workflowRunFiles')) $('workflowRunFiles').innerHTML = workflowFileLinks(run);
    if (run.status === 'succeeded') $('workflowRunResult').innerHTML = workflowResultMarkup(result?.value ?? null);
    else text('workflowRunResult', run.status === 'failed' ? '运行失败，请查看节点详情。' : run.status === 'cancelled' ? '试运行已停止。' : run.status === 'cancelling' ? '停止信号已发出，正在结束当前节点并阻止后续节点。' : '正在执行，节点详情会自动更新…');
    text('workflowRunError', run.error || '');
    const trace = result?.trace || [];
    const expanded = new Set([...$('workflowRunTrace').querySelectorAll('details[open]')].map(element => element.dataset.traceNode));
    $('workflowRunTrace').innerHTML = trace.map(entry => `<details class="workflow-trace-node ${escapeHtml(entry.status)}" data-trace-node="${escapeHtml(entry.node_id)}"${expanded.has(entry.node_id) || entry.status === 'failed' ? ' open' : ''}><summary><span class="workflow-trace-dot"></span><strong>${escapeHtml(entry.name)}</strong><span>${statusLabel(entry.status)}</span><small>${nodeRuntime(entry) || '等待执行'}</small></summary><div class="workflow-trace-data"><b>输入</b>${workflowTraceValueMarkup(entry.inputs)}<b>输出</b>${workflowTraceValueMarkup(entry.outputs, '暂无输出')}${entry.error ? `<b>错误</b><pre class="workflow-inline-error">${escapeHtml(entry.error)}</pre>` : ''}<button type="button" data-locate-node="${escapeHtml(entry.node_id)}">定位节点</button></div></details>`).join('');
    if (['succeeded', 'failed', 'cancelled'].includes(run.status)) {
      const skipped = (state.runDefinition ? JSON.parse(state.runDefinition).nodes : []).filter(node => !trace.some(entry => entry.node_id === node.id));
      $('workflowRunTrace').insertAdjacentHTML('beforeend', skipped.map(node => `<div class="workflow-trace-skipped">${escapeHtml(node.name)} · 未执行${run.status === 'cancelled' ? '（运行已停止）' : run.status === 'failed' ? '（前序失败或未进入该分支）' : '（未进入该分支）'}</div>`).join(''));
    }
    renderCanvas();
  }
  function workflowResultMarkup(value) {
    const findMarkdownArtifact = item => {
      if (Array.isArray(item)) return item.map(findMarkdownArtifact).find(Boolean);
      if (!item || typeof item !== 'object') return null;
      if (item.kind === 'generated_file' && item.format === 'markdown') return item;
      return Object.values(item).map(findMarkdownArtifact).find(Boolean) || null;
    };
    const markdownArtifact = findMarkdownArtifact(value);
    if (markdownArtifact) {
      const content = typeof markdownArtifact.content === 'string' ? markdownArtifact.content : JSON.stringify(markdownArtifact.content, null, 2);
      const markdown = window.renderManagerMarkdown
        ? window.renderManagerMarkdown(content)
        : escapeHtml(content).replace(/\r?\n/g, '<br>');
      return `<div class="workflow-result-rendered workflow-result-markdown chat-markdown">${markdown}</div>`;
    }
    let jsonValue = value;
    let isJson = typeof value !== 'string';
    if (!isJson) {
      try { jsonValue = JSON.parse(value); isJson = true; } catch (_) {}
    }
    if (isJson) {
      const formatted = JSON.stringify(jsonValue, null, 2);
      const code = window.renderManagerCodeBlock
        ? window.renderManagerCodeBlock(formatted, 'json')
        : `<pre><code class="language-json">${window.managerSyntaxHighlight ? window.managerSyntaxHighlight(formatted, 'json') : escapeHtml(formatted)}</code></pre>`;
      return `<div class="workflow-result-rendered workflow-result-json chat-markdown">${code}</div>`;
    }
    const markdown = window.renderManagerMarkdown
      ? window.renderManagerMarkdown(value)
      : escapeHtml(value).replace(/\r?\n/g, '<br>');
    return `<div class="workflow-result-rendered workflow-result-markdown chat-markdown">${markdown}</div>`;
  }
  function workflowFileLinks(run) {
    const legacyPrefix = `/myai/apijson/workflows/${encodeURIComponent(run.workflow_id)}/runs/${encodeURIComponent(run.run_id)}/files/`;
    const files = new Map();
    for (const output of Object.values(run.output?.nodes || {})) {
      if (typeof output?.download_url !== 'string' || /[?#]/.test(output.download_url)) continue;
      if (output.download_url.startsWith('/myai/apijson/files/') || output.download_url.startsWith(legacyPrefix)) files.set(output.download_url, output.filename || '下载文件');
    }
    return [...files].map(([url, name]) => `<a href="${escapeHtml(url)}" download>${escapeHtml(name)}</a>`).join(' ');
  }
  async function loadRunHistory() {
    const workflowId = state.current?.id; const select = $('workflowRunHistory');
    if (!select) return;
    select.innerHTML = '<option value="">选择最近的运行记录…</option>';
    if (!workflowId) return;
    if (!canEditCurrentWorkflow()) { select.disabled = true; select.innerHTML = '<option value="">运行记录仅创建者和管理员可查看</option>'; $('workflowRunHistoryRefresh').disabled = true; return; }
    select.disabled = false; $('workflowRunHistoryRefresh').disabled = false;
    try {
      const data = await api(`/myai/apijson/manager/workflows/${workflowId}/runs`);
      if (String(state.current?.id) !== String(workflowId)) return;
      select.innerHTML += (data.runs || []).map(run => `<option value="${escapeHtml(run.run_id)}">${escapeHtml(run.created_at)} · ${statusLabel(run.status)} · ${escapeHtml(run.run_id.slice(0, 8))}</option>`).join('');
    } catch (error) { if (String(state.current?.id) === String(workflowId)) text('workflowRunError', `运行记录加载失败：${error.message}`); }
  }
  async function showHistoricalRun(runId) {
    if (!canEditCurrentWorkflow() || !runId || state.runBusy || !state.current?.id) return;
    const workflowId = state.current.id; const generation = ++state.runGeneration;
    state.runBusy = true; $('workflowRunSubmit').disabled = true; if ($('workflowRunHistory')) $('workflowRunHistory').disabled = true;
    state.runDefinition = '';
    try { await pollRun(workflowId, runId, generation); }
    catch (error) { if (generation === state.runGeneration) text('workflowRunError', error.message); }
    finally { if (generation === state.runGeneration) { state.runBusy = false; updateRunButtons(); if ($('workflowRunHistory')) $('workflowRunHistory').disabled = false; } }
  }
  async function pollRun(workflowId, runId, generation) {
    while (generation === state.runGeneration) {
      const status = await api(`/myai/apijson/manager/workflows/${workflowId}/runs/${runId}`, { headers: { 'X-Manager-Activity': '0' } });
      if (generation !== state.runGeneration) return;
      renderRun(status.run);
      if (['succeeded', 'failed', 'cancelled'].includes(status.run.status)) return;
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
  }
  async function runWorkflow() {
    if (!canRunCurrentWorkflow() || state.runBusy || !state.current) return;
    const generation = state.runGeneration;
    state.runBusy = true; $('workflowRunSubmit').disabled = true; if ($('workflowRunHistory')) $('workflowRunHistory').disabled = true; text('workflowRunError', '');
    try {
      if (state.run?.run_id && ['running', 'queued', 'cancelling'].includes(state.run.status)) {
        await pollRun(state.run.workflow_id, state.run.run_id, generation); return;
      }
      if (!flushInspector()) return;
      if (await reportParamIssues()) return;
      const { input, files } = readRunInput();
      if (canEditCurrentWorkflow() && !(await saveWorkflow())) return;
      const workflowId = state.current.id; state.runDefinition = currentSnapshot();
      text('workflowRunState', '正在提交'); text('workflowRunResult', '正在提交…'); text('workflowRunTrace', ''); text('workflowRunFiles', ''); state.run = null;
      let options;
      if (files.length) {
        const body = new FormData(); body.append('input', JSON.stringify(input)); files.forEach(item => body.append(item.name, item.file));
        options = { method: 'POST', body, headers: {},
          uploadProgress: {anchor: $('workflowRunResult'), label: files.length === 1 ? files[0].file.name : `${files.length} 个工作流附件`} };
      } else options = { method: 'POST', body: JSON.stringify({ input }) };
      const data = await api(`/myai/apijson/manager/workflows/${workflowId}/run`, options);
      if (generation !== state.runGeneration) return;
      if (data.run) { renderRun(data.run); return; }
      state.run = { run_id: data.run_id, workflow_id: workflowId, status: 'queued' };
      await pollRun(workflowId, data.run_id, generation);
    } catch (error) { if (generation === state.runGeneration) { showWorkflowValidationError(error, 'workflowRunError'); text('workflowRunState', state.run && ['queued', 'running', 'cancelling'].includes(state.run.status) ? '查询中断，可继续查询' : '未能开始运行'); } }
    finally { if (generation === state.runGeneration) { state.runBusy = false; updateRunButtons(); if ($('workflowRunHistory')) $('workflowRunHistory').disabled = !canEditCurrentWorkflow(); if ($('workflowRunHistoryRefresh')) $('workflowRunHistoryRefresh').disabled = !canEditCurrentWorkflow(); } }
  }
  async function cancelRun() {
    const run = state.run;
    if (!run?.run_id || !['queued', 'running'].includes(run.status)) return;
    const button = $('workflowRunStop'); if (button) { button.disabled = true; const label = $('workflowRunStopLabel'); if (label) label.textContent = '正在停止…'; }
    try {
      const data = await api(`/myai/apijson/manager/workflows/${run.workflow_id}/runs/${run.run_id}/cancel`, { method: 'POST', body: JSON.stringify({}) });
      renderRun(data.run);
    } catch (error) {
      if (button) { button.disabled = false; const label = $('workflowRunStopLabel'); if (label) label.textContent = '停止'; }
      text('workflowRunError', `停止试运行失败：${error.message}`);
    }
  }
  function bindEvents() {
    $('workflowSelect')?.addEventListener('change', event => selectWorkflow(event.target.value)); $('workflowNew')?.addEventListener('click', () => newWorkflow(true)); $('workflowDuplicate')?.addEventListener('click', duplicateWorkflow); $('workflowSwitchActions')?.addEventListener('click', handleWorkflowAction); $('workflowSave')?.addEventListener('click', saveWorkflow); $('workflowPublish')?.addEventListener('click', publishWorkflow); $('workflowPublishSubmit')?.addEventListener('click', submitPublishWorkflow); $('workflowPublishCancel')?.addEventListener('click', closePublishDialog); $('workflowPublishClose')?.addEventListener('click', closePublishDialog); $('workflowMore')?.addEventListener('click', togglePublishedApis); $('workflowApiClose')?.addEventListener('click', closePublishedApis); $('workflowApiList')?.addEventListener('click', handlePublishedApiAction); $('workflowApiSearch')?.addEventListener('input', updatePublishedApiSearch); $('workflowApiSearchButton')?.addEventListener('click', updatePublishedApiSearch); $('workflowRun')?.addEventListener('click', openRunPanel); $('workflowUndo')?.addEventListener('click', undo); $('workflowRedo')?.addEventListener('click', redo); $('workflowFit')?.addEventListener('click', fitCanvas); $('workflowZoomReset')?.addEventListener('click', resetZoom); $('workflowZoomOut')?.addEventListener('click', () => zoomAt(state.zoom - 0.1)); $('workflowZoomIn')?.addEventListener('click', () => zoomAt(state.zoom + 0.1)); $('workflowRunClose')?.addEventListener('click', () => $('workflowRunPanel')?.classList.add('hidden')); $('workflowInspectorClose')?.addEventListener('click', closeInspector);
    $('workflowCheck')?.addEventListener('click', async () => { if (state.current && flushInspector() && !(await reportParamIssues())) text('workflowValidationHint', '连线与参数引用检查通过 · 可试运行验证实际结果'); });
    $('workflowInspectorRun')?.addEventListener('click', openRunPanel);
    $('workflowRunSubmit')?.addEventListener('click', runWorkflow);
    $('workflowRunStop')?.addEventListener('click', cancelRun);
    $('workflowRunHistory')?.addEventListener('change', event => showHistoricalRun(event.target.value));
    $('workflowRunHistoryRefresh')?.addEventListener('click', loadRunHistory);
    $('workflowRunResult')?.addEventListener('click', async event => {
      const button = event.target.closest('.chat-code-copy');
      if (!button) return;
      const code = extractManagerCodeText(button.closest('.chat-code-block')?.querySelector('code'));
      try {
        await copyManagerText(code);
        button.textContent = '已复制';
      } catch (_) { button.textContent = '复制失败'; }
      setTimeout(() => { button.textContent = '复制'; }, 1200);
    });
    $('workflowRunUseJson')?.addEventListener('change', event => { $('workflowRunJsonFields').classList.toggle('hidden', !event.target.checked); $('workflowRunForm').classList.toggle('hidden', event.target.checked); });
    ['workflowRunForm', 'workflowRunJsonFields'].forEach(id => $(id)?.addEventListener('input', event => clearWorkflowValidationError(event.target)));
    $('workflowApiName')?.addEventListener('input', event => clearWorkflowValidationError(event.target));
    $('workflowInspectorFields')?.addEventListener('input', event => { clearWorkflowValidationError(event.target); state.inspectorDirty = true; if (state.selectedId && event.target.id !== 'nodeName') state.nodeParamTouched.add(state.selectedId); markDirty(); });
    $('workflowInspectorFields')?.addEventListener('change', event => {
      clearWorkflowValidationError(event.target);
      if (event.target.id === 'nodePromptTemplate') { applyPromptTemplate(event.target.value); return; }
      state.inspectorDirty = true;
      if (state.selectedId && event.target.id !== 'nodeName') state.nodeParamTouched.add(state.selectedId);
      const row = event.target.closest('[data-schema-row]');
      if (row && event.target.dataset.schemaField === 'picker') {
        row.querySelector('[data-schema-field="source"]').value = event.target.value;
        syncReferenceType(row, event.target.value);
        // 参数名还是自动生成的 paramN 时，用所选变量的末段命名，避免与模板里的 {{ params.x }} 对不上。
        const nameInput = row.querySelector('[data-schema-field="name"]');
        const picked = event.target.value.replace(/[{}]/g, '').trim().split('.').pop();
        const taken = [...(row.closest('[data-schema-list]')?.querySelectorAll('[data-schema-field="name"]') || [])].map(input => input.value.trim());
        if (nameInput && /^(param\d*)?$/.test(nameInput.value.trim()) && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(picked) && !taken.includes(picked)) nameInput.value = picked;
      }
      if (row && event.target.dataset.schemaField === 'source') syncReferenceType(row, event.target.value);
      if (row && event.target.dataset.schemaField === 'mode') {
        const constant = event.target.value === 'constant';
        row.querySelector('[data-schema-field="picker"]').hidden = constant;
        row.querySelector('[data-schema-field="value"]').hidden = !constant;
        row.querySelector('.workflow-reference-advanced').hidden = constant;
        syncReferenceType(row, constant ? '' : row.querySelector('[data-schema-field="source"]').value);
      }
      if (event.target.id === 'nodeOutputFormat' && event.target.value === 'json') { const type = document.querySelector('[data-schema-kind="node-output"] [data-schema-field="type"]'); if (type?.value === 'String') type.value = 'Any'; }
      applyNodeInspector(['nodeOutputFormat', 'nodeResponseMode', 'nodeDatabaseOperation', 'nodeDatabase'].includes(event.target.id));
    });
    $('workflowRunTrace')?.addEventListener('click', event => { const id = event.target.closest('[data-locate-node]')?.dataset.locateNode; if (id && itemById(id)) { selectNode(id); const point = nodePosition(itemById(id)); state.panX = 40 - point.x * state.zoom; state.panY = 40 - point.y * state.zoom; applyViewportTransform(); } });
    $('workflowNodes')?.addEventListener('click', event => { const id = event.target.closest('[data-run-node]')?.dataset.runNode; if (id) { openRunPanel(); const detail = [...$('workflowRunTrace').querySelectorAll('details')].find(item => item.dataset.traceNode === id); if (detail) { detail.open = true; detail.scrollIntoView({ block: 'nearest' }); } } });
    $('workflowViewport')?.addEventListener('click', handleWorkflowCanvasClick);
    $('view-workflow')?.addEventListener('click', event => { if (!event.target.closest('#workflowViewport,.workflow-right-panel,.workflow-run-drawer,.workflow-publish-dialog,.workflow-api-panel,button,input,select,textarea,a')) closeInspector(); });
    $('workflowViewport')?.addEventListener('wheel', event => { event.preventDefault(); zoomAt(state.zoom * (event.deltaY < 0 ? 1.1 : 0.9), event.clientX, event.clientY); }, { passive: false });
    $('workflowViewport')?.addEventListener('pointerdown', event => { if (event.target.closest('.workflow-node-card') || event.target.closest('.workflow-edge-path')) return; if (event.button === 1 || state.spacePressed || event.target === $('workflowViewport') || event.target === $('workflowStage') || event.target === $('workflowEdges')) startPan(event); });
    $('workflowNodes')?.addEventListener('pointerdown', event => { state.suppressNodeSelect = false; if (event.target.closest('.workflow-node-menu-wrap,[data-run-node]')) return; const port = event.target.closest('.workflow-node-port'); if (port?.classList.contains('output')) { event.stopPropagation(); startConnection(event, port); return; } const card = event.target.closest('.workflow-node-card'); if (card) { event.stopPropagation(); startMove(event, card); } });
    $('workflowNodes')?.addEventListener('click', handleNodeAction);
    $('workflowNodes')?.addEventListener('click', event => { if (state.suppressNodeSelect) { state.suppressNodeSelect = false; return; } if (event.target.closest('[data-node-action]')) return; const card = event.target.closest('.workflow-node-card'); if (card && !event.target.closest('.workflow-node-port')) { event.stopPropagation(); if (!state.inspectorClosed && state.selectedId === card.dataset.nodeId) closeInspector(); else selectNode(card.dataset.nodeId); } });
    $('workflowInspectorFields')?.addEventListener('click', handleSchemaClick);
    $('workflowEdges')?.addEventListener('click', event => { const remove = event.target.closest?.('[data-edge-delete]'); if (remove) { event.preventDefault(); event.stopPropagation(); deleteEdge(remove.dataset.edgeDelete); return; } const path = event.target.closest?.('.workflow-edge-path'); if (path) selectEdge(path.closest('[data-edge-index]')?.dataset.edgeIndex); });
    document.querySelectorAll('#workflowPalette [data-node-type]').forEach(button => { button.addEventListener('click', () => addNode(button.dataset.nodeType, null, button)); button.addEventListener('dragstart', event => event.dataTransfer.setData('text/workflow-node', button.dataset.nodeType)); });
    $('workflowViewport')?.addEventListener('dragover', event => { if (event.dataTransfer.types.includes('text/workflow-node')) event.preventDefault(); }); $('workflowViewport')?.addEventListener('drop', event => { event.preventDefault(); const type = event.dataTransfer.getData('text/workflow-node'); if (type) addNode(type, stagePoint(event.clientX, event.clientY)); });
    document.addEventListener('pointermove', event => { moveNode(event); moveConnection(event); movePan(event); }); document.addEventListener('pointerup', event => { finishMove(event); finishConnection(event); finishPan(); }); document.addEventListener('pointercancel', finishMove); document.addEventListener('lostpointercapture', finishMove); document.addEventListener('click', event => { if (!event.target.closest('.workflow-node-menu-wrap,.workflow-switcher-actions')) closeWorkflowMenus(); if (!event.target.closest('.workflow-multi-select')) closeMultiSelectPanels(); });
    document.addEventListener('keydown', event => { if (!$('view-workflow')?.classList.contains('active')) return; const tag = event.target.tagName; if ((event.key === 'Delete' || event.key === 'Backspace') && !['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(tag) && !event.target.isContentEditable) { event.preventDefault(); deleteSelection(); return; } if (event.code === 'Space' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) { state.spacePressed = true; event.preventDefault(); } if ((event.metaKey || event.ctrlKey) && event.key?.toLowerCase() === 's') { event.preventDefault(); saveWorkflow(); return; } if ((event.metaKey || event.ctrlKey) && event.key?.toLowerCase() === 'z' && !['INPUT', 'TEXTAREA'].includes(tag) && !event.target.isContentEditable) { event.preventDefault(); event.shiftKey ? redo() : undo(); } }); document.addEventListener('keyup', event => { if (event.code === 'Space') state.spacePressed = false; });
  }
  window.addEventListener('beforeunload', event => { if (hasUnsavedChanges()) { event.preventDefault(); event.returnValue = ''; } });
  bindEvents(); window.loadWorkflows = loadWorkflows;
})();
