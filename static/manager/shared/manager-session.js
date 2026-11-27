(() => {
  const originalFetch = window.fetch.bind(window);
  const messages = {
    MANAGER_SESSION_REQUIRED: '登录已过期或登录凭据缺失，请重新登录。',
    MANAGER_SESSION_EXPIRED: '登录已过期，请重新登录。',
    MANAGER_SESSION_INVALID: '登录状态无效，请重新登录。',
    MANAGER_SESSION_REPLACED: '账号已在其他地方登录，请重新登录。',
    MANAGER_ACCOUNT_UNAVAILABLE: '账号已停用或当前状态不允许登录。',
  };
  let statusRequest = null;
  let loginGeneration = 0;
  const pending = () => new Promise(() => {});
  const readError = response => response.clone().json().catch(() => ({}));

  window.showManagerSessionDialog = code => new Promise(resolve => {
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    backdrop.style.zIndex = '1400';
    backdrop.innerHTML = '<div class="modal-card" role="alertdialog" aria-modal="true" aria-labelledby="managerSessionTitle" aria-describedby="managerSessionMessage"><h3 id="managerSessionTitle">登录状态已失效</h3><p id="managerSessionMessage" class="modal-message"></p><div class="modal-actions"><button type="button" class="small-btn">确认</button></div></div>';
    backdrop.querySelector('p').textContent = messages[code] || messages.MANAGER_SESSION_INVALID;
    const button = backdrop.querySelector('button');
    button.onclick = () => { backdrop.remove(); resolve(); };
    backdrop.onkeydown = event => {
      if (event.key === 'Tab') { event.preventDefault(); button.focus(); }
      if (event.key === 'Escape') event.preventDefault();
    };
    document.body.appendChild(backdrop);
    button.focus();
  });

  async function sessionError(response) {
    const error = await readError(response);
    if (Object.hasOwn(messages, error.error_code)) return error.error_code;
    // An upstream 401 is not evidence that the Manager session has expired.
    if (!statusRequest) {
      statusRequest = originalFetch('/myai/apijson/manager/session-status', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}', credentials: 'same-origin', cache: 'no-store'})
        .then(async status => {
          if (status.status !== 401) return null;
          const result = await readError(status);
          return Object.hasOwn(messages, result.error_code) ? result.error_code : null;
        }).catch(() => null).finally(() => { statusRequest = null; });
    }
    return statusRequest;
  }

  window.fetch = async (input, options = {}) => {
    const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href);
    const managed = url.origin === location.origin && (url.pathname.startsWith('/myai/apijson/manager/') || url.pathname.startsWith('/myai/apijson/'));
    const sessionControlRequest = ['/myai/apijson/manager/login', '/myai/apijson/manager/register', '/myai/apijson/manager/logout', '/myai/apijson/manager/session-status', '/myai/apijson/manager/session-crypto-key'].includes(url.pathname);
    if (!managed) return originalFetch(input, options);
    if (sessionControlRequest) {
      if (url.pathname === '/myai/apijson/manager/logout') loginGeneration++;
      const response = await originalFetch(input, options);
      if (url.pathname === '/myai/apijson/manager/login' && response.ok) loginGeneration++;
      return response;
    }
    // Background telemetry must never open a session dialog or wait for user input.
    if (url.pathname === '/myai/apijson/manager/user-activity/record') return originalFetch(input, options);
    if (typeof managerAuthExpired !== 'undefined' && managerAuthExpired) return pending();
    const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
    if (!headers.has('X-Manager-Activity')) headers.set('X-Manager-Activity', '1');
    const generation = loginGeneration;
    const response = await originalFetch(input, {...options, headers});
    if (response.status === 401) {
      const code = await sessionError(response);
      if (code && generation === loginGeneration) { await handleManagerAuthExpired(code); return pending(); }
    }
    return response;
  };
})();
