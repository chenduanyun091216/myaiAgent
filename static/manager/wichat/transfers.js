(() => {
  const isId = id => typeof id === 'string' && /^[a-f0-9]{32}$/.test(id);

  window.mountWiChatTransfers = ({ panel, container, context, exchange, inbox, notify, onUnread }) => {
    let current = '', signature = '', timer, generation = 0, session;
    let inboxTimer, inboxBusy = false;
    const unread = new Map(), seen = new Set(), attempted = new Set();

    function supported() {
      return typeof window.RTCPeerConnection === 'function' &&
        WiChatTransferStorage.available() && Boolean(crypto.subtle || window.CryptoJS?.SHA256);
    }

    function start(conversation, file, invitation) {
      if (session) return notify('请先结束或关闭当前直传');
      if (!supported()) return notify('当前浏览器不支持在线直连，请使用支持本地临时文件的 Chrome 或 Edge');
      const username = context().username;
      session = window.createWiChatTransferSession({
        panel, file, invitation, notify,
        exchange: async payload => {
          if (username !== context().username) throw new Error('登录已变更，请重新发起');
          const result = await exchange(conversation, payload);
          if (conversation === context().conversation &&
              ['create', 'claim', 'reset', 'release'].includes(payload.action)) refresh(true);
          return result;
        },
        onClose() { session = null; },
      });
      void session.start();
    }

    async function pollInbox() {
      const { username } = context();
      if (!username || document.hidden || inboxBusy || !supported()) return;
      inboxBusy = true;
      try {
        const { items } = await inbox(!session);
        if (username !== context().username) return;
        const ids = new Set(items.map(item => item.id));
        for (const set of [seen, attempted]) for (const id of set) if (!ids.has(id)) set.delete(id);
        let changed = false;
        for (const item of items) {
          if (seen.has(item.id)) continue;
          seen.add(item.id);
          unread.set(item.conversation, item.id);
          changed = true;
        }
        if (changed) onUnread();
        const next = items.find(item => !item.busy && !attempted.has(item.id));
        if (next && !session && !document.hidden) {
          attempted.add(next.id);
          notify('正在接收 ' + next.name);
          start(next.conversation, null, next);
        }
      } catch (_) {
        // The next heartbeat retries discovery.
      } finally {
        inboxBusy = false;
      }
    }

    function render(items, conversation, username) {
      items = items.filter(item => !item.automatic);
      const next = JSON.stringify(items);
      if (next === signature) return;
      signature = next;
      const focused = document.activeElement?.dataset?.transferId;
      const rows = items.map(item => {
        const row = document.createElement('div');
        row.className = 'wichat-transfer-row';
        const detail = document.createElement('div');
        const name = document.createElement('b');
        name.textContent = item.name;
        name.title = item.name;
        const meta = document.createElement('small');
        meta.textContent = item.sender + ' · ' + (item.size / 1024 ** 2).toFixed(1) + ' MiB · 直连邀请';
        detail.append(name, meta);
        const action = document.createElement(item.sender === username ? 'span' : 'button');
        action.textContent = item.busy ? '已领取' : item.sender === username ? '等待领取' : '领取';
        if (item.sender !== username) {
          action.type = 'button';
          action.disabled = item.busy;
          action.dataset.transferId = item.id;
          action.addEventListener('click', () => start(conversation, null, item));
        }
        row.append(detail, action);
        return row;
      });
      container.replaceChildren(...rows);
      container.hidden = !rows.length;
      if (focused && isId(focused)) container.querySelector('[data-transfer-id="' + focused + '"]')?.focus();
    }

    async function poll(ticket) {
      const { conversation, username } = context();
      if (ticket !== generation || !conversation || document.hidden) return;
      try {
        const result = await exchange(conversation, { action: 'list' });
        if (ticket === generation && context().conversation === conversation && context().username === username) {
          render(result.items, conversation, username);
        }
      } catch (_) {
        if (ticket === generation) render([], conversation, username);
      } finally {
        if (ticket === generation) timer = setTimeout(() => void poll(ticket), 5000);
      }
    }

    function refresh(force = false) {
      const { conversation, username } = context();
      if (username && !document.hidden && !inboxTimer) {
        inboxTimer = setInterval(pollInbox, 3000);
        void pollInbox();
      } else if ((!username || document.hidden) && inboxTimer) {
        clearInterval(inboxTimer);
        inboxTimer = null;
      }
      const next = conversation && !document.hidden ? username + '/' + conversation : '';
      if (current === next && !force) return;
      if (current !== next) render([], '', '');
      current = next;
      clearTimeout(timer);
      const ticket = ++generation;
      if (next) void poll(ticket);
    }

    document.addEventListener('visibilitychange', () => refresh());
    window.addEventListener('pagehide', () => { if (session) void session.stop('直传已结束'); });
    if (WiChatTransferStorage.available()) void WiChatTransferStorage.sweep().catch(() => {});
    return { refresh, supported, send: (conversation, file) => start(conversation, file),
      close() {
        unread.clear();
        seen.clear();
        attempted.clear();
        return session?.close();
      },
      markSeen(conversation) { if (unread.delete(conversation)) onUnread(); },
      unread: conversation => conversation ? Number(unread.has(conversation)) : unread.size,
      busy: () => Boolean(session) };
  };
})();
