const agentStudioConfigCard = document.createElement('article');
agentStudioConfigCard.className = 'template-card app-config-card agent-studio-config-card';
agentStudioConfigCard.dataset.noConfigRestore = 'true';
agentStudioConfigCard.innerHTML = '<h3>Chat引擎提示词</h3><p class="hint">设置新建智能体的默认执行引擎；已有智能体仍可在编辑时单独修改。</p><button type="button" class="small-btn agent-studio-prompt-open">打开提示词配置</button><div class="query-prompts-log-setting"><label class="app-config-check data-switch-label agent-studio-prompt-log-toggle" data-app-config-autosave="true"><span>打印提示词</span><input type="checkbox" role="switch" disabled><i class="data-switch-control" aria-hidden="true"></i></label><p class="query-prompts-log-status agent-studio-prompt-log-status" aria-live="polite"></p></div><div class="agent-studio-config-engine"><label for="appAgentStudioDefaultEngine">默认引擎</label><select id="appAgentStudioDefaultEngine"><option value="agent">Agent</option><option value="chat">Chat</option></select></div>';
appView.querySelector('.app-config-grid')?.append(agentStudioConfigCard);
const agentStudioPromptLogToggle = agentStudioConfigCard.querySelector('.agent-studio-prompt-log-toggle input');
const agentStudioPromptLogStatus = agentStudioConfigCard.querySelector('.agent-studio-prompt-log-status');

const agentStudioPromptDialog = document.createElement('dialog');
agentStudioPromptDialog.className = 'query-prompts-dialog agent-studio-chat-prompt-dialog';
agentStudioPromptDialog.setAttribute('aria-labelledby', 'agentStudioPromptTitle');
agentStudioPromptDialog.innerHTML = '<div class="query-prompts-shell"><header class="query-prompts-header"><div><span class="query-prompts-eyebrow">AGENT STUDIO · CHAT ENGINE</span><h2 id="agentStudioPromptTitle"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg><span>Chat引擎提示词</span></h2><p>编辑工坊工作模式纯Chat的完整全局提示词；服务端仍会执行路径、内容和冲突校验。</p></div><button type="button" class="query-prompts-close" aria-label="关闭提示词配置">×</button></header><div class="query-prompts-body"><section class="query-prompts-editor"><div class="query-prompts-active-title"><div><strong>Chat工作提示词</strong><span>最多16000字符</span><span class="query-prompts-character-count" aria-live="polite"></span></div><div class="query-prompts-restore-actions"><button type="button" class="small-btn secondary query-prompts-restore-zh">恢复默认中文提示词</button><button type="button" class="small-btn secondary query-prompts-restore-en">恢复默认英文提示词</button></div></div><textarea spellcheck="false" aria-label="Chat引擎提示词" maxlength="16000"></textarea></section></div><footer class="query-prompts-footer"><span class="query-prompts-status" aria-live="polite"></span><div><button type="button" class="small-btn query-prompts-save">保存提示词</button></div></footer></div>';
document.body.append(agentStudioPromptDialog);

const agentStudioPromptConfirmDialog = document.createElement('dialog');
agentStudioPromptConfirmDialog.className = 'query-prompts-confirm-dialog';
agentStudioPromptConfirmDialog.setAttribute('aria-labelledby', 'agentStudioPromptConfirmTitle');
agentStudioPromptConfirmDialog.innerHTML = '<div class="modal-card query-prompts-confirm-card"><h3 id="agentStudioPromptConfirmTitle">请确认</h3><p class="modal-message">提示词有未保存的修改，确定关闭并放弃吗？</p><div class="modal-actions"><button type="button" class="small-btn secondary query-prompts-confirm-cancel">取消</button><button type="button" class="small-btn query-prompts-confirm-accept">确定</button></div></div>';
document.body.append(agentStudioPromptConfirmDialog);

const agentStudioPromptTextarea = agentStudioPromptDialog.querySelector('textarea');
const agentStudioPromptStatus = agentStudioPromptDialog.querySelector('.query-prompts-status');
let agentStudioPromptSaved = '';
let agentStudioPromptDraft = '';
let agentStudioPromptDefault = '';
let agentStudioPromptDefaultEn = '';
let agentStudioPromptLanguage = 'zh';
let agentStudioPromptSavedLanguage = 'zh';
const updateAgentStudioPromptCount = () => {
  agentStudioPromptDialog.querySelector('.query-prompts-character-count').textContent = `字数：${[...agentStudioPromptTextarea.value].length}`;
};
const openAgentStudioPromptConfig = async () => {
  agentStudioPromptStatus.textContent = '正在读取配置…';
  agentStudioPromptDialog.showModal();
  try {
    const config = (await api('/myai/apijson/manager/app-config')).config || {};
    agentStudioPromptDefault = config.agent_studio_chat_prompt_default || '';
    agentStudioPromptDefaultEn = config.agent_studio_chat_prompt_default_en || '';
    agentStudioPromptLanguage = config.agent_studio_chat_prompt_language === 'en' ? 'en' : 'zh';
    agentStudioPromptSavedLanguage = agentStudioPromptLanguage;
    agentStudioPromptSaved = config.agent_studio_chat_prompt || agentStudioPromptDefault;
    agentStudioPromptDraft = agentStudioPromptSaved;
    agentStudioPromptTextarea.value = agentStudioPromptDraft;
    updateAgentStudioPromptCount();
    agentStudioPromptStatus.textContent = '';
  } catch (error) {
    agentStudioPromptStatus.textContent = `读取失败：${error.message}`;
  }
};
const closeAgentStudioPromptConfig = async () => {
  if (agentStudioPromptDialog.dataset.closing === 'true') return;
  if ((agentStudioPromptDraft !== agentStudioPromptSaved
      || agentStudioPromptLanguage !== agentStudioPromptSavedLanguage)
      && !await confirmAgentStudioPromptDiscard()) return;
  closePromptConfigDialog(agentStudioPromptDialog);
};
const confirmAgentStudioPromptDiscard = () => new Promise(resolve => {
  const finish = discard => {
    agentStudioPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = null;
    agentStudioPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = null;
    agentStudioPromptConfirmDialog.oncancel = null;
    agentStudioPromptConfirmDialog.close();
    resolve(discard);
  };
  agentStudioPromptConfirmDialog.querySelector('.query-prompts-confirm-cancel').onclick = () => finish(false);
  agentStudioPromptConfirmDialog.querySelector('.query-prompts-confirm-accept').onclick = () => finish(true);
  agentStudioPromptConfirmDialog.oncancel = event => {
    event.preventDefault();
    finish(false);
  };
  agentStudioPromptConfirmDialog.showModal();
});
const loadAgentStudioAppConfigBase = loadAppConfig;
const loadAgentStudioPromptLogSetting = async (config = null) => {
  if (!config && !Boolean(managerCurrentUser?.is_admin || (typeof managerCanAccessPermission === 'function' && managerCanAccessPermission('system:app-config')))) return;
  try {
    const settings = config || ((await api('/myai/apijson/manager/app-config')).config || {});
    agentStudioPromptLogToggle.checked = settings.agent_studio_chat_log_prompts === true;
    agentStudioPromptLogToggle.disabled = false;
  } catch (error) {
    agentStudioPromptLogStatus.textContent = '打印设置读取失败，请刷新页面重试。';
  }
};
loadAppConfig = async (...args) => {
  const config = await loadAgentStudioAppConfigBase(...args);
  const select = document.getElementById('appAgentStudioDefaultEngine');
  if (config && select) select.value = config.agent_studio_default_engine === 'chat' ? 'chat' : 'agent';
  if (config) loadAgentStudioPromptLogSetting(config);
  return config;
};
agentStudioConfigCard.querySelector('.agent-studio-prompt-log-toggle').addEventListener('change', async () => {
  const enabled = agentStudioPromptLogToggle.checked;
  agentStudioPromptLogToggle.disabled = true;
  agentStudioPromptLogStatus.textContent = '正在更新打印设置…';
  try {
    const result = await api('/myai/apijson/manager/app-config', {
      method: 'PUT', body: JSON.stringify({agent_studio_chat_log_prompts: enabled}),
    });
    agentStudioPromptLogToggle.checked = result.config?.agent_studio_chat_log_prompts === true;
    agentStudioPromptLogStatus.textContent = agentStudioPromptLogToggle.checked
      ? '已开启提示词日志。' : '已关闭提示词日志。';
  } catch (error) {
    agentStudioPromptLogToggle.checked = !enabled;
    agentStudioPromptLogStatus.textContent = `更新失败：${error.message}`;
  } finally {
    agentStudioPromptLogToggle.disabled = false;
  }
});

agentStudioConfigCard.querySelector('.agent-studio-prompt-open').addEventListener('click', openAgentStudioPromptConfig);
agentStudioPromptDialog.querySelector('.query-prompts-close').addEventListener('click', closeAgentStudioPromptConfig);
agentStudioPromptDialog.addEventListener('cancel', event => {
  event.preventDefault();
  closeAgentStudioPromptConfig();
});
agentStudioPromptTextarea.addEventListener('input', () => {
  agentStudioPromptDraft = agentStudioPromptTextarea.value;
  updateAgentStudioPromptCount();
  agentStudioPromptStatus.textContent = agentStudioPromptDraft !== agentStudioPromptSaved ? '有未保存的修改' : '';
});
agentStudioPromptDialog.querySelector('.query-prompts-restore-zh').addEventListener('click', () => {
  agentStudioPromptDraft = agentStudioPromptDefault;
  agentStudioPromptLanguage = 'zh';
  agentStudioPromptTextarea.value = agentStudioPromptDefault;
  updateAgentStudioPromptCount();
  agentStudioPromptStatus.textContent = agentStudioPromptSaved !== agentStudioPromptDefault || agentStudioPromptSavedLanguage !== 'zh' ? '已恢复默认中文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认中文提示词。';
});
agentStudioPromptDialog.querySelector('.query-prompts-restore-en').addEventListener('click', () => {
  agentStudioPromptDraft = agentStudioPromptDefaultEn;
  agentStudioPromptLanguage = 'en';
  agentStudioPromptTextarea.value = agentStudioPromptDefaultEn;
  updateAgentStudioPromptCount();
  agentStudioPromptStatus.textContent = agentStudioPromptSaved !== agentStudioPromptDefaultEn || agentStudioPromptSavedLanguage !== 'en' ? '已恢复默认英文提示词，点击“保存提示词”后生效。' : '当前提示词已是默认英文提示词。';
});
agentStudioPromptDialog.querySelector('.query-prompts-save').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  agentStudioPromptStatus.textContent = '正在保存…';
  try {
    const result = await api('/myai/apijson/manager/app-config', {
      method: 'PUT',
      body: JSON.stringify({
        agent_studio_chat_prompt: agentStudioPromptDraft === agentStudioPromptDefault ? '' : agentStudioPromptDraft,
        agent_studio_chat_prompt_language: agentStudioPromptLanguage,
      }),
    });
    agentStudioPromptSaved = result.config?.agent_studio_chat_prompt ?? agentStudioPromptDraft;
    agentStudioPromptSavedLanguage = result.config?.agent_studio_chat_prompt_language ?? agentStudioPromptLanguage;
    agentStudioPromptDraft = agentStudioPromptSaved;
    agentStudioPromptTextarea.value = agentStudioPromptSaved;
    updateAgentStudioPromptCount();
    agentStudioPromptStatus.textContent = '已保存；新工作请求会使用更新后的提示词。';
  } catch (error) {
    agentStudioPromptStatus.textContent = `保存失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
});

if (managerCurrentUser?.is_admin) loadAppConfig();
else loadAgentStudioPromptLogSetting();
