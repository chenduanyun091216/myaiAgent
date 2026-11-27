(() => {
  const CHANNEL = 'myai-agent-studio-local-files';
  const APP_ORIGIN = location.origin;

  function post(message) {
    window.postMessage({ channel: CHANNEL, ...message }, APP_ORIGIN);
  }

  if (globalThis.__MYAI_AGENT_STUDIO_LOCAL_FILES_BRIDGE__) {
    post({ type: 'ready' });
    return;
  }
  globalThis.__MYAI_AGENT_STUDIO_LOCAL_FILES_BRIDGE__ = true;

  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== APP_ORIGIN) return;
    const message = event.data;
    if (!message || message.channel !== CHANNEL || message.type !== 'request') return;
    if (typeof message.requestId !== 'string' || typeof message.operation !== 'string') return;
    try {
      chrome.runtime.sendMessage({
        source: 'agent-studio-page',
        requestId: message.requestId,
        operation: message.operation,
        payload: message.payload || {},
      }, response => {
        const runtimeError = chrome.runtime.lastError;
        if (runtimeError) {
          post({ type: 'response', requestId: message.requestId, ok: false, error: { name: 'ExtensionUnavailableError', code: 'EXTENSION_UNAVAILABLE', message: '本地文件扩展未响应，请确认扩展已启用；刚安装或更新扩展后请刷新 Agent Studio 页面。' } });
          return;
        }
        if (response?.pending) {
          post({ type: 'pending', requestId: message.requestId });
          return;
        }
        post({ type: 'response', requestId: message.requestId, ...response });
      });
    } catch (error) {
      const contextInvalidated = /Extension context invalidated/i.test(error?.message || '');
      post({
        type: 'response',
        requestId: message.requestId,
        ok: false,
        error: {
          name: 'ExtensionUnavailableError',
          code: contextInvalidated ? 'EXTENSION_CONTEXT_INVALIDATED' : 'EXTENSION_MESSAGE_FAILED',
          message: contextInvalidated
            ? '本地文件扩展连接已失效，请刷新 Agent Studio 页面后重试。'
            : '本地文件扩展通信失败，请刷新 Agent Studio 页面后重试。',
        },
      });
    }
  });

  chrome.runtime.onMessage.addListener(message => {
    if (message?.source !== 'agent-studio-extension-event' || typeof message.requestId !== 'string') return;
    post({ type: 'response', requestId: message.requestId, ...message.response });
  });

  post({ type: 'ready' });
})();
