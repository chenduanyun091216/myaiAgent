const aiSqlConfigCard = document.createElement('article');
aiSqlConfigCard.className = 'template-card app-config-card ai-sql-config-card';
aiSqlConfigCard.dataset.noConfigRestore = 'true';
aiSqlConfigCard.innerHTML = '<h3>SQLAI提示词</h3><p class="hint">配置 MySQL 生成提示词；保留 {top_k} 变量。</p><button type="button" class="small-btn ai-sql-prompt-open">打开提示词配置</button><div class="query-prompts-log-setting"><label class="app-config-check data-switch-label ai-sql-prompt-log-toggle" data-app-config-autosave="true"><span>打印提示词</span><input type="checkbox" role="switch" disabled><i class="data-switch-control" aria-hidden="true"></i></label><p class="query-prompts-log-status ai-sql-prompt-log-status" aria-live="polite">开启后将完整模型消息（含问题、表结构和审核示例）写入应用日志。</p></div>';
appView.querySelector('.app-config-grid')?.append(aiSqlConfigCard);

const aiSqlPromptDialog = document.createElement('dialog');
aiSqlPromptDialog.className = 'query-prompts-dialog ai-sql-prompt-dialog';
aiSqlPromptDialog.setAttribute('aria-labelledby', 'aiSqlPromptTitle');
aiSqlPromptDialog.setAttribute('data-manager-select-dialog', '');
aiSqlPromptDialog.innerHTML = '<div class="query-prompts-shell"><header class="query-prompts-header"><div><span class="query-prompts-eyebrow">DATABASE WORKBENCH · SQLAI</span><h2 id="aiSqlPromptTitle"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg><span>SQLAI提示词</span></h2><p>MySQL 提示词须保留明细查询行数变量 {top_k}。</p></div><button type="button" class="query-prompts-close" aria-label="关闭 SQLAI 提示词配置">×</button></header><div class="query-prompts-body"><section class="query-prompts-editor"><div class="query-prompts-active-title"><div><strong class="ai-sql-prompt-dialect-title">MySQL 提示词</strong><span>最多 50000 字符</span></div><div class="query-prompts-restore-actions"><button type="button" class="small-btn secondary ai-sql-prompt-restore">恢复默认中文提示词</button><button type="button" class="small-btn secondary ai-sql-prompt-restore-en">恢复默认英文提示词</button><select class="ai-sql-prompt-dialect" aria-label="选择数据库方言"><option value="mysql">MySQL</option></select></div></div><textarea spellcheck="false" aria-label="SQLAI 生成提示词"></textarea></section></div><footer class="query-prompts-footer"><span class="query-prompts-status ai-sql-prompt-status" aria-live="polite"></span><div><button type="button" class="small-btn query-prompts-save ai-sql-prompt-save">保存提示词</button></div></footer></div>';
document.body.append(aiSqlPromptDialog);

const aiSqlPromptConfirmDialog = document.createElement('dialog');
aiSqlPromptConfirmDialog.className = 'query-prompts-confirm-dialog';
aiSqlPromptConfirmDialog.setAttribute('aria-labelledby', 'aiSqlPromptConfirmTitle');
aiSqlPromptConfirmDialog.innerHTML = '<div class="modal-card query-prompts-confirm-card"><h3 id="aiSqlPromptConfirmTitle">请确认</h3><p class="modal-message">SQLAI 提示词有未保存的修改，确定关闭并放弃吗？</p><div class="modal-actions"><button type="button" class="small-btn secondary query-prompts-confirm-cancel">取消</button><button type="button" class="small-btn query-prompts-confirm-accept">确定</button></div></div>';
document.body.append(aiSqlPromptConfirmDialog);

const aiSqlPromptTextarea = aiSqlPromptDialog.querySelector('textarea');
const aiSqlPromptStatus = aiSqlPromptDialog.querySelector('.ai-sql-prompt-status');
const aiSqlPromptDialect = aiSqlPromptDialog.querySelector('.ai-sql-prompt-dialect');
const aiSqlPromptLogToggle = aiSqlConfigCard.querySelector('.ai-sql-prompt-log-toggle input');
const aiSqlPromptLogStatus = aiSqlConfigCard.querySelector('.ai-sql-prompt-log-status');
const aiSqlPromptDatabases = ['mysql'];
let aiSqlPromptDefaults = {};
let aiSqlPromptDefaultsEn = {};
let aiSqlPromptSaved = {};
let aiSqlPromptDraft = {};
let aiSqlPromptActiveDatabase = 'mysql';

const aiSqlPromptsChanged = () => aiSqlPromptDatabases.some(database =>
  (aiSqlPromptDraft[database] ?? aiSqlPromptDefaults[database]) !== (aiSqlPromptSaved[database] ?? aiSqlPromptDefaults[database])
);
const selectAiSqlPromptDatabase = database => {
  aiSqlPromptActiveDatabase = database;
  aiSqlPromptDialect.value = database;
  aiSqlPromptDialog.querySelector('.ai-sql-prompt-dialect-title').textContent = `${'MySQL'} 提示词`;
  aiSqlPromptTextarea.value = aiSqlPromptDraft[database] ?? aiSqlPromptDefaults[database] ?? '';
};
const saveAiSqlPromptDraft = () => { aiSqlPromptDraft[aiSqlPromptActiveDatabase] = aiSqlPromptTextarea.value; };
const openAiSqlPromptDialog = async () => {
  aiSqlPromptStatus.textContent = '正在读取配置…';
  aiSqlPromptDialog.showModal();
  try {
    const config = (await api('/myai/apijson/manager/app-config')).config || {};
    aiSqlPromptDefaults = config.database_workbench_ai_sql_prompt_defaults || {};
    aiSqlPromptDefaultsEn = config.database_workbench_ai_sql_prompt_defaults_en || {};
    aiSqlPromptSaved = config.database_workbench_ai_sql_prompts || {};
    aiSqlPromptDraft = {...aiSqlPromptSaved};
    selectAiSqlPromptDatabase(aiSqlPromptActiveDatabase);
    aiSqlPromptStatus.textContent = '';
  } catch (error) {
    aiSqlPromptStatus.textContent = `读取失败：${error.message}`;
  }
};
const closeAiSqlPromptDialog = async () => {
  if (aiSqlPromptDialog.dataset.closing === 'true') return;
  if (aiSqlPromptsChanged() && !await confirmAiSqlPromptDiscard()) return;
  closePromptConfigDialog(aiSqlPromptDialog);
};
const confirmAiSqlPromptDiscard = () => new Promise(resolve => {
  const finish = discard => {
    aiSqlPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = null;
    aiSqlPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = null;
    aiSqlPromptConfirmDialog.oncancel = null;
    aiSqlPromptConfirmDialog.close();
    resolve(discard);
  };
  aiSqlPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = () => finish(false);
  aiSqlPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = () => finish(true);
  aiSqlPromptConfirmDialog.oncancel = event => {
    event.preventDefault();
    finish(false);
  };
  aiSqlPromptConfirmDialog.showModal();
});

const loadAiSqlPromptLogSetting = async (config = null) => {
  if (!config && !Boolean(managerCurrentUser?.is_admin || (typeof managerCanAccessPermission === 'function' && managerCanAccessPermission('system:app-config')))) return;
  try {
    const settings = config || ((await api('/myai/apijson/manager/app-config')).config || {});
    aiSqlPromptLogToggle.checked = settings.database_workbench_ai_sql_log_prompts === true;
    aiSqlPromptLogToggle.disabled = false;
  } catch (error) {
    aiSqlPromptLogStatus.textContent = '打印设置读取失败，请刷新页面重试。';
  }
};
const loadAiSqlConfigBase = loadAppConfig;
loadAppConfig = async (...args) => {
  const config = await loadAiSqlConfigBase(...args);
  if (config) loadAiSqlPromptLogSetting(config);
  return config;
};
aiSqlConfigCard.querySelector('.ai-sql-prompt-open').onclick = openAiSqlPromptDialog;
aiSqlPromptDialog.querySelector('.query-prompts-close').onclick = closeAiSqlPromptDialog;
aiSqlPromptDialog.addEventListener('cancel', event => {
  event.preventDefault();
  closeAiSqlPromptDialog();
});
aiSqlPromptDialect.addEventListener('change', () => {
  saveAiSqlPromptDraft();
  selectAiSqlPromptDatabase(aiSqlPromptDialect.value);
});
aiSqlPromptTextarea.addEventListener('input', () => {
  saveAiSqlPromptDraft();
  aiSqlPromptStatus.textContent = aiSqlPromptsChanged() ? '有未保存的修改' : '';
});
aiSqlPromptDialog.querySelector('.ai-sql-prompt-restore').onclick = () => {
  aiSqlPromptDraft[aiSqlPromptActiveDatabase] = aiSqlPromptDefaults[aiSqlPromptActiveDatabase] || '';
  selectAiSqlPromptDatabase(aiSqlPromptActiveDatabase);
  aiSqlPromptStatus.textContent = aiSqlPromptsChanged() ? '已恢复当前方言默认中文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认中文内容。';
};
aiSqlPromptDialog.querySelector('.ai-sql-prompt-restore-en').onclick = () => {
  aiSqlPromptDraft[aiSqlPromptActiveDatabase] = aiSqlPromptDefaultsEn[aiSqlPromptActiveDatabase] || '';
  selectAiSqlPromptDatabase(aiSqlPromptActiveDatabase);
  aiSqlPromptStatus.textContent = aiSqlPromptsChanged() ? '已恢复当前方言默认英文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认英文内容。';
};
aiSqlPromptDialog.querySelector('.ai-sql-prompt-save').onclick = async event => {
  const button = event.currentTarget;
  saveAiSqlPromptDraft();
  button.disabled = true;
  aiSqlPromptStatus.textContent = '正在保存…';
  const overrides = {};
  aiSqlPromptDatabases.forEach(database => {
    if ((aiSqlPromptDraft[database] ?? aiSqlPromptDefaults[database]) !== aiSqlPromptDefaults[database]) {
      overrides[database] = aiSqlPromptDraft[database];
    }
  });
  try {
    const result = await api('/myai/apijson/manager/app-config', {
      method: 'PUT', body: JSON.stringify({database_workbench_ai_sql_prompts: overrides}),
    });
    const config = result.config || {};
    aiSqlPromptDefaults = config.database_workbench_ai_sql_prompt_defaults || aiSqlPromptDefaults;
    aiSqlPromptSaved = config.database_workbench_ai_sql_prompts || aiSqlPromptDraft;
    aiSqlPromptDraft = {...aiSqlPromptSaved};
    aiSqlPromptStatus.textContent = '已保存；新请求会使用更新后的提示词。';
    selectAiSqlPromptDatabase(aiSqlPromptActiveDatabase);
  } catch (error) {
    aiSqlPromptStatus.textContent = `保存失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
};
aiSqlConfigCard.querySelector('.ai-sql-prompt-log-toggle').addEventListener('change', async () => {
  const enabled = aiSqlPromptLogToggle.checked;
  aiSqlPromptLogToggle.disabled = true;
  aiSqlPromptLogStatus.textContent = '正在更新打印设置…';
  try {
    const result = await api('/myai/apijson/manager/app-config', {
      method: 'PUT', body: JSON.stringify({database_workbench_ai_sql_log_prompts: enabled}),
    });
    aiSqlPromptLogToggle.checked = result.config?.database_workbench_ai_sql_log_prompts === true;
    aiSqlPromptLogStatus.textContent = aiSqlPromptLogToggle.checked ? '已开启提示词日志。' : '已关闭提示词日志。';
  } catch (error) {
    aiSqlPromptLogToggle.checked = !enabled;
    aiSqlPromptLogStatus.textContent = `更新失败：${error.message}`;
  } finally {
    aiSqlPromptLogToggle.disabled = false;
  }
});

loadAiSqlPromptLogSetting();
