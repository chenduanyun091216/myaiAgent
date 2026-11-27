(() => {
  const parameters = new URLSearchParams(location.search);
  const mode = parameters.get('mode') || 'select';
  const pendingId = parameters.get('pendingId') || '';
  const agentId = parameters.get('agentId') || '';
  const userKey = parameters.get('userKey') || '';
  const requestId = parameters.get('requestId') || '';
  const tabId = Number(parameters.get('tabId'));
  const button = document.getElementById('action');
  const status = document.getElementById('status');

  if (mode === 'permission') {
    document.getElementById('title').textContent = '恢复本地目录权限';
    document.getElementById('description').textContent = '浏览器需要你重新确认对已绑定项目文件夹的读写权限。';
    button.textContent = '重新授权';
  }

  async function finish(response) {
    await chrome.runtime.sendMessage({
      source: 'agent-studio-directory',
      operation: mode === 'permission' ? 'permission-complete' : 'selection-complete',
      requestId,
      tabId,
      pendingId,
      agentId,
      response,
    });
    status.textContent = response.ok
      ? (response.data?.name ? `已绑定文件夹“${response.data.name}”，请返回 Agent Studio。` : '本地目录权限已恢复，请返回 Agent Studio。')
      : (response.error?.message || '操作失败，请返回 Agent Studio 重试。');
    button.hidden = true;
  }

  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = mode === 'permission' ? '正在请求目录权限…' : '正在打开文件夹选择器…';
    try {
      if (mode === 'permission') {
        if (!userKey || userKey.length > 128 || userKey.trim() !== userKey || /[\u0000-\u001f\u007f]/.test(userKey) || !/^\d+$/.test(agentId)) throw new Error('Agent 或登录用户信息无效。');
        const binding = await JxaiLocalFileStorage.read(`agent:${encodeURIComponent(userKey)}:${agentId}`);
        if (!binding?.handle) throw new Error('找不到已绑定的本地目录，请重新选择项目文件夹。');
        const permission = await binding.handle.requestPermission({ mode: 'readwrite' });
        if (permission !== 'granted') throw new Error('没有获得本地项目读写权限。');
        await finish({ ok: true, data: { name: binding.name, permission } });
        return;
      }

      if (!pendingId || !requestId || !Number.isInteger(tabId) || !userKey || userKey.length > 128 || userKey.trim() !== userKey || /[\u0000-\u001f\u007f]/.test(userKey)) throw new Error('绑定请求已失效，请回到 Agent Studio 重新选择。');
      if (typeof window.showDirectoryPicker !== 'function') throw new Error('当前浏览器不支持目录授权，请使用较新的 Chrome 或 Edge。');
      const handle = await window.showDirectoryPicker({ mode: 'readwrite' });
      const permission = await handle.queryPermission({ mode: 'readwrite' });
      if (permission !== 'granted') throw new Error('没有获得本地项目读写权限。');
      await JxaiLocalFileStorage.write(`pending:${pendingId}`, { handle, name: handle.name, userKey, createdAt: Date.now() });
      await finish({ ok: true, data: { name: handle.name, bindingId: pendingId, permission } });
    } catch (error) {
      if (error.name === 'AbortError') {
        await finish({ ok: false, error: { name: 'AbortError', message: '已取消目录选择。' } });
        return;
      }
      await finish({ ok: false, error: { name: error.name || 'Error', message: error.message || '目录操作失败。' } });
    }
  });
})();
