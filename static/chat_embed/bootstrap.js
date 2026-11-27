(() => {
  const {chatAppId, namecode} = document.body.dataset;
  const page = new URL(window.location.href);
  const credential = page.searchParams.get('ticket');
  if (!credential) {
    uiAlert('请从宿主应用重新打开智能对话');
    return;
  }

  // Keep the time stamp in this document's memory. Send it only to the shared chat API.
  page.searchParams.delete('ticket');
  page.searchParams.delete('namecode');
  window.history.replaceState(window.history.state, '', page.href);
  const nativeFetch = window.fetch.bind(window);
  window.fetch = (input, options) => {
    const request = new Request(input, options);
    const url = new URL(request.url);
    if (url.origin !== window.location.origin || !url.pathname.startsWith('/myai/apijson/sessions/')) {
      return Promise.reject(new Error('嵌入式对话仅能调用智能对话接口'));
    }
    const headers = new Headers(request.headers);
    headers.set('X-MYAI-Chat-App', chatAppId);
    headers.set('X-MYAI-Chat-Namecode', namecode);
    headers.set('X-MYAI-Chat-Ticket', credential);
    return nativeFetch(new Request(request, {headers, credentials: 'omit', redirect: 'error', cache: 'no-store'}));
  };
  JxaiResponseCrypto.install(CryptoJS.SHA256(`myai-chat-embed-v1:${credential}`).toString().slice(0, 32));

  document.getElementById('view-chat').classList.add('active');
  applyManagerChatMode();
  initManagerChat(namecode).catch(error => uiAlert(error.message));
})();
