const abaoPromptConfigCard = document.createElement('article');
abaoPromptConfigCard.className = 'template-card app-config-card abao-prompt-config-card';
abaoPromptConfigCard.dataset.noConfigRestore = 'true';
abaoPromptConfigCard.innerHTML = '<h3>A宝提示词</h3><p class="hint">编辑 A宝系统提示词；没有自定义内容时使用内置默认值。</p><button type="button" class="small-btn abao-prompt-open">打开提示词配置</button><div class="query-prompts-log-setting"><label class="app-config-check data-switch-label abao-prompt-log-toggle" data-app-config-autosave="true"><span>记录提示词摘要</span><input type="checkbox" role="switch" disabled><i class="data-switch-control" aria-hidden="true"></i></label><p class="query-prompts-log-status abao-prompt-log-status" aria-live="polite">开启后仅记录消息数量与总字符数。对话、记忆与附件等上下文仍会发送给当前配置的模型。</p></div>';
appView.querySelector('.app-config-grid')?.append(abaoPromptConfigCard);

const abaoPromptDialog = document.createElement('dialog');
abaoPromptDialog.className = 'query-prompts-dialog abao-prompt-dialog';
abaoPromptDialog.setAttribute('aria-labelledby', 'abaoPromptTitle');
abaoPromptDialog.innerHTML = '<div class="query-prompts-shell"><header class="query-prompts-header"><div><span class="query-prompts-eyebrow">WICHAT · A BAO</span><h2 id="abaoPromptTitle"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg><span>A宝提示词</span></h2><p>编辑 A宝完整系统提示词；画像、表达偏好、本轮知识资料、相关个人记忆和附件文字会继续作为独立上下文注入。</p></div><button type="button" class="query-prompts-close" aria-label="关闭 A宝提示词配置">×</button></header><div class="query-prompts-body"><section class="query-prompts-editor"><div class="query-prompts-active-title"><div><strong class="abao-prompt-language-title">中文系统提示词</strong><span>最多 16000 字符</span><span class="query-prompts-character-count" aria-live="polite"></span></div><div class="query-prompts-restore-actions"><button type="button" class="small-btn secondary abao-prompt-restore-zh">恢复默认中文提示词</button><button type="button" class="small-btn secondary abao-prompt-restore-en">恢复默认英文提示词</button></div></div><textarea spellcheck="false" aria-label="A宝系统提示词" maxlength="16000"></textarea></section></div><footer class="query-prompts-footer"><span class="query-prompts-status abao-prompt-status" aria-live="polite"></span><div><button type="button" class="small-btn query-prompts-save">保存提示词</button></div></footer></div>';
document.body.append(abaoPromptDialog);

const abaoPromptConfirmDialog = document.createElement('dialog');
abaoPromptConfirmDialog.className = 'query-prompts-confirm-dialog';
abaoPromptConfirmDialog.setAttribute('aria-labelledby', 'abaoPromptConfirmTitle');
abaoPromptConfirmDialog.innerHTML = '<div class="modal-card query-prompts-confirm-card"><h3 id="abaoPromptConfirmTitle">请确认</h3><p class="modal-message">A宝提示词有未保存的修改，确定关闭并放弃吗？</p><div class="modal-actions"><button type="button" class="small-btn secondary query-prompts-confirm-cancel">取消</button><button type="button" class="small-btn query-prompts-confirm-accept">确定</button></div></div>';
document.body.append(abaoPromptConfirmDialog);

const abaoPromptTextarea = abaoPromptDialog.querySelector('textarea');
const abaoPromptStatus = abaoPromptDialog.querySelector('.abao-prompt-status');
const abaoPromptLogToggle = abaoPromptConfigCard.querySelector('.abao-prompt-log-toggle input');
const abaoPromptLogStatus = abaoPromptConfigCard.querySelector('.abao-prompt-log-status');
const abaoPromptLanguages = ['zh', 'en'];
let abaoPromptDefaults = {};
let abaoPromptSaved = {};
let abaoPromptDraft = {};
let abaoPromptLanguage = 'zh';

const abaoPromptsChanged = () => abaoPromptLanguages.some(language =>
  (abaoPromptDraft[language] ?? abaoPromptDefaults[language]) !== (abaoPromptSaved[language] ?? abaoPromptDefaults[language])
);
const updateAbaoPromptCount = () => {
  const counter = abaoPromptDialog.querySelector('.query-prompts-character-count');
  if (counter) counter.textContent = `字数：${[...abaoPromptTextarea.value].length}`;
};
const selectAbaoPromptLanguage = language => {
  abaoPromptLanguage = language === 'en' ? 'en' : 'zh';
  abaoPromptDialog.querySelector('.abao-prompt-language-title').textContent =
    abaoPromptLanguage === 'en' ? 'English system prompt' : '中文系统提示词';
  abaoPromptTextarea.value = abaoPromptDraft[abaoPromptLanguage] ?? abaoPromptDefaults[abaoPromptLanguage] ?? '';
  updateAbaoPromptCount();
};
const loadAbaoPromptSettings = async (config = null) => {
  if (!config && !Boolean(managerCurrentUser?.is_admin || (typeof managerCanAccessPermission === 'function' && managerCanAccessPermission('system:app-config')))) return;
  try {
    const settings = config || ((await api('/myai/apijson/manager/app-config')).config || {});
    abaoPromptLogToggle.checked = settings.abao_log_prompts === true;
    abaoPromptLogToggle.disabled = false;
  } catch (error) {
    abaoPromptLogStatus.textContent = `打印设置读取失败：${error.message}`;
  }
};
const loadAbaoAppConfigBase = loadAppConfig;
loadAppConfig = async (...args) => {
  const config = await loadAbaoAppConfigBase(...args);
  if (config) loadAbaoPromptSettings(config);
  return config;
};
const openAbaoPromptConfig = async () => {
  abaoPromptStatus.textContent = '正在读取配置…';
  abaoPromptDialog.showModal();
  try {
    const config = (await api('/myai/apijson/manager/app-config')).config || {};
    abaoPromptDefaults = config.abao_prompt_defaults || {};
    abaoPromptSaved = config.abao_prompts || {...abaoPromptDefaults};
    abaoPromptDraft = {...abaoPromptSaved};
    abaoPromptLanguage = 'zh';
    selectAbaoPromptLanguage(abaoPromptLanguage);
    abaoPromptStatus.textContent = '';
  } catch (error) {
    abaoPromptStatus.textContent = `读取失败：${error.message}`;
  }
};
const confirmAbaoPromptDiscard = () => new Promise(resolve => {
  const finish = discard => {
    abaoPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = null;
    abaoPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = null;
    abaoPromptConfirmDialog.oncancel = null;
    abaoPromptConfirmDialog.close();
    resolve(discard);
  };
  abaoPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = () => finish(false);
  abaoPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = () => finish(true);
  abaoPromptConfirmDialog.oncancel = event => { event.preventDefault(); finish(false); };
  abaoPromptConfirmDialog.showModal();
});
const closeAbaoPromptConfig = async () => {
  if (abaoPromptDialog.dataset.closing === 'true') return;
  if (abaoPromptsChanged() && !await confirmAbaoPromptDiscard()) return;
  closePromptConfigDialog(abaoPromptDialog);
};

abaoPromptConfigCard.querySelector('.abao-prompt-open').onclick = openAbaoPromptConfig;
abaoPromptDialog.querySelector('.query-prompts-close').onclick = closeAbaoPromptConfig;
abaoPromptDialog.addEventListener('cancel', event => { event.preventDefault(); closeAbaoPromptConfig(); });
abaoPromptDialog.querySelectorAll('[data-language]').forEach(button => {
  button.onclick = () => {
    abaoPromptDraft[abaoPromptLanguage] = abaoPromptTextarea.value;
    selectAbaoPromptLanguage(button.dataset.language);
  };
});
abaoPromptDialog.querySelector('.abao-prompt-restore-zh').onclick = () => {
  abaoPromptDraft.zh = abaoPromptDefaults.zh || '';
  selectAbaoPromptLanguage('zh');
  abaoPromptStatus.textContent = abaoPromptsChanged() ? '已恢复默认中文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认中文提示词。';
};
abaoPromptDialog.querySelector('.abao-prompt-restore-en').onclick = () => {
  abaoPromptDraft.en = abaoPromptDefaults.en || '';
  selectAbaoPromptLanguage('en');
  abaoPromptStatus.textContent = abaoPromptsChanged() ? '已恢复默认英文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认英文提示词。';
};
abaoPromptTextarea.addEventListener('input', () => {
  abaoPromptDraft[abaoPromptLanguage] = abaoPromptTextarea.value;
  updateAbaoPromptCount();
  abaoPromptStatus.textContent = abaoPromptsChanged() ? '有未保存的修改' : '';
});
abaoPromptConfigCard.querySelector('.abao-prompt-log-toggle').addEventListener('change', async () => {
  const enabled = abaoPromptLogToggle.checked;
  abaoPromptLogToggle.disabled = true;
  abaoPromptLogStatus.textContent = '正在更新打印设置…';
  try {
    const result = await api('/myai/apijson/manager/app-config', {
      method: 'PUT', body: JSON.stringify({abao_log_prompts: enabled}),
    });
    abaoPromptLogToggle.checked = result.config?.abao_log_prompts === true;
    abaoPromptLogStatus.textContent = abaoPromptLogToggle.checked ? '已开启提示词日志。' : '已关闭提示词日志。';
  } catch (error) {
    abaoPromptLogToggle.checked = !enabled;
    abaoPromptLogStatus.textContent = `更新失败：${error.message}`;
  } finally {
    abaoPromptLogToggle.disabled = false;
  }
});
abaoPromptDialog.querySelector('.query-prompts-save').onclick = async event => {
  const button = event.currentTarget;
  abaoPromptDraft[abaoPromptLanguage] = abaoPromptTextarea.value;
  const overrides = {};
  abaoPromptLanguages.forEach(language => {
    const prompt = abaoPromptDraft[language] ?? abaoPromptDefaults[language] ?? '';
    if (prompt !== abaoPromptDefaults[language]) overrides[language] = prompt;
  });
  button.disabled = true;
  abaoPromptStatus.textContent = '正在保存…';
  try {
    const config = (await api('/myai/apijson/manager/app-config', {
      method: 'PUT', body: JSON.stringify({abao_prompts: overrides}),
    })).config || {};
    abaoPromptDefaults = config.abao_prompt_defaults || abaoPromptDefaults;
    abaoPromptSaved = config.abao_prompts || {...abaoPromptDefaults};
    abaoPromptDraft = {...abaoPromptSaved};
    abaoPromptStatus.textContent = '已保存；新的 A宝回复会使用更新后的提示词。';
    selectAbaoPromptLanguage(abaoPromptLanguage);
  } catch (error) {
    abaoPromptStatus.textContent = `保存失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
};

loadAbaoPromptSettings();

const groupAbaoCard = document.createElement('article');
groupAbaoCard.className = 'template-card app-config-card group-abao-config-card';
groupAbaoCard.dataset.noConfigRestore = 'true';
groupAbaoCard.dataset.appConfigAutosave = 'true';
groupAbaoCard.innerHTML = `
  <h3>群聊 A宝设置</h3>
  <p class="hint">自动时段（北京时间）<br>09:00–12:00、14:00–18:00</p>
  <label class="app-config-check data-switch-label"><span>无人回复时补答</span><input type="checkbox" role="switch" name="auto_answer"><i class="data-switch-control" aria-hidden="true"></i></label>
  <label for="groupAbaoOffwork">工作日下班时间</label>
  <div class="group-abao-time-field">
    <input id="groupAbaoOffwork" type="time" name="offwork_time">
    <button class="small-btn secondary" type="button" data-clear-offwork disabled><svg class="manager-button-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 19-5-5a2 2 0 0 1 0-3l8-8a2 2 0 0 1 3 0l5 5a2 2 0 0 1 0 3l-8 8H9Zm-2-11 9 8m-4 3h9"/></svg>清空</button>
  </div>
  <p class="hint">填时间启用打卡，留空关闭。</p>
  <p role="status" class="hint"></p>`;
appView.querySelector('.app-config-grid')?.append(groupAbaoCard);

const groupAbaoInputs = [...groupAbaoCard.querySelectorAll('input')];
const groupAbaoClear = groupAbaoCard.querySelector('[data-clear-offwork]');
const groupAbaoOffwork = groupAbaoCard.querySelector('[name=offwork_time]');
const groupAbaoStatus = groupAbaoCard.querySelector('[role=status]');
groupAbaoInputs.forEach(input => { input.disabled = true; });
const loadGroupAbaoConfigBase = loadAppConfig;
loadAppConfig = async (...args) => {
  const config = await loadGroupAbaoConfigBase(...args);
  if (config?.abao_group) {
    for (const input of groupAbaoInputs) {
      if (input.type === 'checkbox') input.checked = config.abao_group[input.name] === true;
      else input.value = config.abao_group[input.name] || '';
      input.disabled = false;
    }
    groupAbaoClear.disabled = false;
  }
  return config;
};
const saveGroupAbaoConfig = async () => {
  const values = Object.fromEntries(groupAbaoInputs.map(input => [
    input.name, input.type === 'checkbox' ? input.checked : input.value,
  ]));
  groupAbaoClear.disabled = true;
  groupAbaoInputs.forEach(input => { input.disabled = true; });
  groupAbaoStatus.textContent = '正在保存…';
  try {
    await api('/myai/apijson/manager/app-config', {method: 'PUT', body: JSON.stringify({abao_group: values})});
    groupAbaoStatus.textContent = '群聊 A宝设置已保存';
  } catch (error) {
    groupAbaoStatus.textContent = `保存失败：${error.message}`;
  } finally {
    groupAbaoClear.disabled = false;
    groupAbaoInputs.forEach(input => { input.disabled = false; });
  }
};
groupAbaoCard.addEventListener('change', saveGroupAbaoConfig);
groupAbaoClear.onclick = () => {
  groupAbaoOffwork.value = '';
  return saveGroupAbaoConfig();
};
