(() => {
  const ALLOW_CUSTOM_ORIGIN = true;
  const DEFAULT_APP_ORIGIN = 'http://127.0.0.1:28091';
  const APP_PATH = '/myai/manager';
  const CUSTOM_SCRIPT_ID_PREFIX = 'myai-agent-studio-custom-';
  const form = document.getElementById('site-form');
  const input = document.getElementById('site-url');
  const saveButton = document.getElementById('save-site');
  const resetButton = document.getElementById('reset-site');
  const status = document.getElementById('status');

  function setStatus(message, isError = false) {
    status.textContent = message;
    status.dataset.error = String(isError);
  }

  function parseAppAddress(value) {
    let url;
    try { url = new URL(String(value || '').trim()); }
    catch (_) { throw new Error('请输入有效的 Agent Studio 页面地址。'); }
    const pathname = url.pathname.replace(/\/+$/, '') || '/';
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || pathname !== APP_PATH) {
      throw new Error('地址必须使用 HTTP 或 HTTPS，并指向 /myai/manager 页面。');
    }
    return {
      origin: url.origin,
      permissionPattern: `${url.origin}/*`,
      contentMatch: `${url.origin}${APP_PATH}*`,
    };
  }

  function scriptIdForOrigin(origin) {
    let hash = 2166136261;
    for (const character of origin) {
      hash ^= character.charCodeAt(0);
      hash = Math.imul(hash, 16777619);
    }
    return `${CUSTOM_SCRIPT_ID_PREFIX}${(hash >>> 0).toString(16)}`;
  }

  async function readSettings() {
    return chrome.storage.local.get(['customAppOrigin', 'customScriptId']);
  }

  async function registeredScript(id) {
    if (!id) return false;
    const scripts = await chrome.scripting.getRegisteredContentScripts({ ids: [id] });
    return scripts.length > 0;
  }

  async function removeScript(id) {
    if (await registeredScript(id)) await chrome.scripting.unregisterContentScripts({ ids: [id] });
  }

  async function removeOptionalPermission(origin) {
    if (origin && origin !== DEFAULT_APP_ORIGIN) {
      try { return await chrome.permissions.remove({ origins: [`${origin}/*`] }); }
      catch (_) { return false; }
    }
    return true;
  }

  async function loadSettings() {
    if (!ALLOW_CUSTOM_ORIGIN) {
      form.hidden = true;
      document.getElementById('fixed-address').hidden = false;
      setStatus('生产版地址固定，无法修改。');
      return;
    }
    form.hidden = false;
    try {
      const settings = await readSettings();
      if (settings.customAppOrigin) {
        input.value = `${settings.customAppOrigin}${APP_PATH}`;
        setStatus(`当前测试地址：${settings.customAppOrigin}${APP_PATH}`);
      } else {
        input.value = '';
        setStatus('当前使用生产默认地址。');
      }
    } catch (_) {
      setStatus('无法读取扩展设置，请重新打开此页面。', true);
    }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!ALLOW_CUSTOM_ORIGIN) { setStatus('生产版地址固定，无法修改。', true); return; }
    let address;
    try { address = parseAppAddress(input.value); }
    catch (error) { setStatus(error.message, true); return; }
    if (address.origin === DEFAULT_APP_ORIGIN) {
      resetButton.click();
      return;
    }

    saveButton.disabled = true;
    resetButton.disabled = true;
    setStatus('正在请求浏览器授予该测试站点访问权限…');
    try {
      // Keep the permission request directly in the submit gesture.
      const granted = await chrome.permissions.request({ origins: [address.permissionPattern] });
      if (!granted) {
        setStatus('未获得站点权限，测试地址没有更改。', true);
        return;
      }

      const previous = await readSettings();
      const scriptId = scriptIdForOrigin(address.origin);
      const exists = await registeredScript(scriptId);
      if (!exists) {
        await chrome.scripting.registerContentScripts([{
          id: scriptId,
          matches: [address.contentMatch],
          js: ['content-script.js'],
          runAt: 'document_start',
          persistAcrossSessions: true,
        }]);
      }
      try {
        await chrome.storage.local.set({ customAppOrigin: address.origin, customScriptId: scriptId });
      } catch (error) {
        if (!exists) await removeScript(scriptId).catch(() => {});
        throw error;
      }
      if (previous.customScriptId && previous.customScriptId !== scriptId) {
        await removeScript(previous.customScriptId).catch(() => {});
      }
      const oldPermissionRemoved = previous.customAppOrigin === address.origin
        ? true
        : await removeOptionalPermission(previous.customAppOrigin);
      if (!oldPermissionRemoved) {
        setStatus('新测试地址已保存；旧地址权限未能自动清理。请在扩展详情中检查站点访问权限。', true);
      } else {
        setStatus('测试地址已保存并授权。请刷新测试环境的 Agent Studio 页面后使用；新打开页面会自动启用。');
      }
    } catch (error) {
      setStatus(error.message || '保存测试地址失败，请重试。', true);
    } finally {
      saveButton.disabled = false;
      resetButton.disabled = false;
    }
  });

  resetButton.addEventListener('click', async () => {
    if (!ALLOW_CUSTOM_ORIGIN) { setStatus('生产版地址固定，无法修改。', true); return; }
    saveButton.disabled = true;
    resetButton.disabled = true;
    setStatus('正在恢复生产默认地址…');
    try {
      const previous = await readSettings();
      await chrome.storage.local.remove(['customAppOrigin', 'customScriptId']);
      if (previous.customScriptId) await removeScript(previous.customScriptId).catch(() => {});
      const permissionRemoved = await removeOptionalPermission(previous.customAppOrigin);
      input.value = '';
      setStatus(permissionRemoved
        ? '已恢复生产默认地址。请刷新 Agent Studio 页面。'
        : '已恢复生产默认地址，但测试站点权限未能自动清理。');
    } catch (error) {
      setStatus(error.message || '恢复生产默认地址失败，请重试。', true);
    } finally {
      saveButton.disabled = false;
      resetButton.disabled = false;
    }
  });

  loadSettings();
})();
