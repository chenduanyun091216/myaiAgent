window.renderManagerAnnouncementBody = (element, row) => {
  if (row.rich_body && window.DOMPurify) {
    element.innerHTML = window.DOMPurify.sanitize(row.rich_body, {
      ALLOWED_TAGS: ['p', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 'ul', 'ol', 'li', 'blockquote', 'span', 's', 'strike', 'del', 'h1', 'h2', 'h3'],
      ALLOWED_ATTR: ['class', 'style'], ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false,
    });
  }
  if (!element.textContent?.trim()) element.textContent = row.summary || '';
};
(() => {
  const trigger = document.getElementById('abaoInboxTrigger');
  const dialog = document.getElementById('abaoInbox');
  const list = document.getElementById('abaoInboxRows');
  const badge = document.getElementById('abaoInboxBadge');
  const ticker = document.getElementById('abaoInboxTicker');
  const overview = document.getElementById('abaoInboxOverview');
  const status = document.getElementById('abaoInboxStatus');
  const all = document.getElementById('abaoInboxReadAll');
  const more = document.getElementById('abaoInboxMore');
  const announcementPager = document.getElementById('abaoInboxAnnouncementPager');
  const announcementPrev = document.getElementById('abaoInboxAnnouncementPrev');
  const announcementNext = document.getElementById('abaoInboxAnnouncementNext');
  const announcementPage = document.getElementById('abaoInboxAnnouncementPage');
  let session = null;

  let boardMotion;
  let tickerMotion;
  let closing = false;
  let backdropPressed = false;

  function originTransform() {
    const source = trigger.getBoundingClientRect();
    const target = dialog.getBoundingClientRect();
    if (!source.width || !target.width || !target.height || source.bottom <= 0 || source.top >= window.innerHeight) return 'scale(.94)';
    return `translate(${source.left + source.width / 2 - target.left - target.width / 2}px, ${source.top + source.height / 2 - target.top - target.height / 2}px) scale(${source.width / target.width}, ${source.height / target.height})`;
  }

  function canAnimateBoard() {
    return typeof dialog.animate === 'function' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function openBoard() {
    if (dialog.open) return;
    clearBoardMotion();
    cancelTickerFade();
    dialog.showModal();
    if (!canAnimateBoard()) return;
    boardMotion = dialog.animate([
      {transform: originTransform()},
      {transform: 'scale(1.008)', offset: .86},
      {transform: 'none'},
    ], {duration: 900, easing: 'cubic-bezier(.32,.65,.28,1)'});
  }

  function closeBoard() {
    if (!dialog.open || closing) return;
    if (!canAnimateBoard()) {
      dismissBoard();
      return;
    }
    const {transform} = getComputedStyle(dialog);
    boardMotion?.cancel();
    const destination = originTransform();
    closing = true;
    dialog.classList.toggle('abao-inbox-closing', true);
    boardMotion = dialog.animate([
      {transform, opacity: 1},
      {opacity: .08, offset: .75},
      {transform: destination, opacity: 0},
    ], {duration: 800, easing: 'cubic-bezier(.42,0,.4,1)', fill: 'forwards'});
    const exit = boardMotion;
    void exit.finished.then(() => {
      if (boardMotion === exit) dismissBoard();
    }, () => {});
  }

  function dismissBoard() {
    dialog.close();
    const data = session?.snapshot;
    if (data && data.announcement_unread + data.message_unread === 0) fadeTicker();
  }

  function clearBoardMotion() {
    boardMotion?.cancel();
    boardMotion = null;
    closing = false;
    backdropPressed = false;
    dialog.classList.toggle('abao-inbox-closing', false);
  }

  function cancelTickerFade() {
    tickerMotion?.cancel();
    tickerMotion = null;
  }

  function fadeTicker() {
    if (trigger.hidden || tickerMotion) return;
    if (typeof trigger.animate !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      trigger.hidden = true;
      return;
    }
    const exit = trigger.animate([{opacity: 1}, {opacity: 0}], {
      duration: 360, easing: 'ease-out', fill: 'forwards',
    });
    tickerMotion = exit;
    void exit.finished.then(() => {
      if (tickerMotion !== exit) return;
      trigger.hidden = true;
      cancelTickerFade();
    }, () => {});
  }

  function updateCount(count) {
    if (count) {
      cancelTickerFade();
      trigger.hidden = false;
    } else if (!session) {
      cancelTickerFade();
      trigger.hidden = true;
    } else if (!dialog.open) {
      fadeTicker();
    }
    badge.hidden = !count;
    badge.textContent = count > 99 ? '99+' : String(count);
    trigger.setAttribute('aria-label', count ? `我的提醒，${count}条未读` : '我的提醒');
    overview.textContent = count ? `${count}条未读 · 消息提醒与公告` : '消息提醒与公告';
  }

  function stop() {
    if (session) {
      session.abort.abort();
      clearInterval(session.timer);
      session.channel?.close();
    }
    session = null;
    updateCount(0);
    ticker.textContent = '暂无未读消息';
    clearBoardMotion();
    dialog.close();
    list.replaceChildren();
    announcementPager.hidden = true;
    status.textContent = '';
  }

  async function request(active, action, payload) {
    const response = await fetch('/myai/apijson/manager/abao-inbox/' + action, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-Manager-Activity': '0'},
      body: JSON.stringify({...payload, expected_user: active.username}),
      signal: AbortSignal.any([active.abort.signal, AbortSignal.timeout(15000)]),
    });
    if (response.status === 401 && session === active) stop();
    if (!response.ok) throw new Error('我的提醒暂时无法连接，请重试。');
    return response.json();
  }

  function button(label, action) {
    const element = document.createElement('button');
    element.type = 'button';
    element.textContent = label;
    element.onclick = action;
    return element;
  }

  function render(active, data, updateTicker = true) {
    active.snapshot = data;
    const length = data.announcements.length;
    active.announcementIndex = Math.min(active.announcementIndex, Math.max(0, length - 1));
    const announcement = data.announcements[active.announcementIndex];
    announcementPager.hidden = length < 2;
    announcementPrev.disabled = active.announcementIndex === 0;
    announcementNext.disabled = active.announcementIndex >= length - 1;
    announcementPage.textContent = length ? `公告 ${active.announcementIndex + 1} / ${length}` : '';
    const count = data.announcement_unread + data.message_unread;
    updateCount(count);
    if (updateTicker) {
      const labels = [
        ...data.announcements.map(row => `公告：${row.title}`),
        ...data.messages.map(row => `消息：${row.title}（${row.unread}条未读）`),
        ...(data.scheduler_alerts || []).map(row => `调度提醒：${row.title}（${row.unread}条未读）`),
      ];
      ticker.textContent = labels.join('　　·　　') || '暂无未读消息';
      ticker.parentElement?.classList.toggle('is-scrolling', labels.length > 0);
    }
    list.replaceChildren();
    all.disabled = !(data.announcements.length || data.messages.length || data.scheduler_alerts?.length);
    more.hidden = data.next_offset == null;
    for (const [title, rows, icon] of [
      ['WiChat未读通知', data.messages, 'chat'],
      ['调度失败提醒', data.scheduler_alerts || [], 'scheduler'],
      ['人工公告', announcement ? [announcement] : [], 'announcement'],
    ]) {
      if (!rows.length) continue;
      const announcement = icon === 'announcement';
      const group = document.createElement('section');
      group.className = 'abao-inbox-group';
      if (announcement) group.classList.add('abao-inbox-publications');
      const heading = document.createElement('h3');
      const image = document.createElement('img');
      image.src = `/myai/manager/assets/manager/wichat/inbox-icons/${icon}.png`;
      image.alt = '';
      heading.append(image, document.createTextNode(title));
      group.append(heading);
      list.append(group);
      for (const row of rows) {
        const item = document.createElement('article');
        const name = document.createElement('strong');
        name.textContent = row.title;
        const identity = document.createElement('div');
        identity.className = 'abao-inbox-identity';
        identity.append(name);
        if (!announcement) {
          const unread = document.createElement('span');
          unread.className = 'abao-inbox-row-count';
          unread.textContent = `${row.unread}条未读`;
          identity.append(unread);
        }
        item.append(identity);
        const controls = document.createElement('div');
        controls.className = 'abao-inbox-row-actions';
        const read = button('不再显示', () => mark(active, announcement ? [row] : [], announcement ? [] : [row], result => {
          if (result.announcement_unread + result.message_unread === 0) closeBoard();
        }));
        read.className = 'abao-inbox-quiet';
        if (announcement) {
          const summary = document.createElement('div');
          summary.className = 'abao-inbox-announcement-body';
          window.renderManagerAnnouncementBody(summary, row);
          item.append(summary);
          if (row.detail_path) {
            const link = document.createElement('a');
            const url = new URL(row.detail_path, location.origin);
            if (url.origin === location.origin && url.pathname.startsWith('/myai/manager/')) {
              link.href = url.href;
              link.textContent = '查看详情';
              controls.append(link);
            }
          }
        } else {
          const open = button('查看消息', async () => {
            dialog.close();
            const opened = await window.openWiChatInboxMessage?.(row.conversation_id, row.through_message_id);
            if (opened) await mark(active, [], [row]);
          });
          controls.append(open);
        }
        controls.append(read);
        item.append(controls);
        group.append(item);
      }
    }
    if (!list.childElementCount && !status.textContent) status.textContent = '当前没有未读消息或公告。';
  }

  async function refresh(active, offset = 0) {
    if (active.busy || session !== active) return;
    active.busy = true;
    try {
      const data = await request(active, 'query', {offset});
      if (session !== active) return;
      status.textContent = '';
      if (offset !== active.offset) active.announcementIndex = 0;
      active.offset = offset;
      render(active, data, offset === 0);
    } catch (error) {
      if (session === active) status.textContent = error.message;
    } finally {
      finishRequest(active);
    }
  }

  function refreshCurrent(active) {
    if (!active || active !== session || document.hidden) return;
    if (active.busy || (dialog.open && (closing || active.offset !== 0))) {
      active.refreshPending = true;
      return;
    }
    active.refreshPending = false;
    void refresh(active);
  }

  function finishRequest(active) {
    active.busy = false;
    if (session !== active) return;
    const pending = active.pendingMarks.shift();
    if (pending) void mark(active, ...pending);
    else if (active.refreshPending) refreshCurrent(active);
  }

  async function mark(active, announcements, messages, onSuccess) {
    if (session !== active) return;
    if (active.busy) {
      active.pendingMarks.push([announcements, messages, onSuccess]);
      return;
    }
    active.busy = true;
    const controls = [...list.querySelectorAll('button'), all, more];
    controls.forEach(control => { control.disabled = true; });
    try {
      const result = await request(active, 'read', {
        announcement_ids: announcements.map(row => row.id),
        conversations: messages.map(({conversation_id, through_message_id, category}) => ({conversation_id, through_message_id, category})),
      });
      if (session !== active) return;
      status.textContent = '';
      if (active.offset !== 0) active.announcementIndex = 0;
      active.offset = 0;
      render(active, result);
      if ([...result.announcement_results, ...result.message_results].some(row => !row.success)) {
        status.textContent = '部分项目未能标记，可能已撤销或不可访问。';
      } else {
        onSuccess?.(result);
      }
      active.channel?.postMessage({changed: true});
      window.refreshWiChatInboxUnread?.();
    } catch (error) {
      if (session === active) status.textContent = error.message;
    } finally {
      controls.forEach(control => { control.disabled = false; });
      if (session === active) {
        const data = active.snapshot;
        all.disabled = !(data?.announcements.length || data?.messages.length || data?.scheduler_alerts?.length);
      }
      finishRequest(active);
    }
  }

  trigger.onclick = () => {
    if (!session) return;
    openBoard();
    void refresh(session);
  };
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    clearBoardMotion();
    if (!session) return;
    const data = session.snapshot;
    if (data && data.announcement_unread + data.message_unread === 0) fadeTicker();
    else if (trigger.getClientRects().length) trigger.focus();
    if (session.refreshPending) refreshCurrent(session);
  });
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    closeBoard();
  });
  dialog.addEventListener('pointerdown', event => { backdropPressed = event.target === dialog; });
  dialog.addEventListener('click', event => {
    if (backdropPressed && event.target === dialog) closeBoard();
    backdropPressed = false;
  });
  document.getElementById('abaoInboxClose').onclick = closeBoard;
  all.onclick = () => {
    if (!session?.snapshot) return;
    const data = session.snapshot;
    const conversations = new Map();
    for (const row of [...data.messages, ...(data.scheduler_alerts || [])]) {
      const key = `${row.conversation_id}:${row.category || ''}`;
      const previous = conversations.get(key);
      if (!previous || previous.through_message_id < row.through_message_id) conversations.set(key, row);
    }
    const announcement = data.announcements[session.announcementIndex];
    void mark(session, announcement ? [announcement] : [], [...conversations.values()], closeBoard);
  };
  function turnAnnouncement(step) {
    if (!session?.snapshot || session.busy) return;
    const index = session.announcementIndex + step;
    if (index < 0 || index >= session.snapshot.announcements.length) return;
    session.announcementIndex = index;
    render(session, session.snapshot, false);
  }

  announcementPrev.onclick = () => turnAnnouncement(-1);
  announcementNext.onclick = () => turnAnnouncement(1);
  more.onclick = () => {
    if (session?.snapshot?.next_offset != null) void refresh(session, session.snapshot.next_offset);
  };
  window.addEventListener('focus', () => { if (!dialog.open) refreshCurrent(session); });
  document.addEventListener('visibilitychange', () => { if (!dialog.open) refreshCurrent(session); });
  window.initAbaoInbox = user => {
    stop();
    const active = {username: user.username, abort: new AbortController(), busy: false, refreshPending: false, pendingMarks: [], offset: 0, announcementIndex: 0};
    session = active;
    if (typeof BroadcastChannel === 'function') {
      active.channel = new BroadcastChannel('jxai-abao-inbox:' + user.username);
      active.channel.onmessage = () => refreshCurrent(active);
    }
    active.timer = setInterval(() => { if (!dialog.open) refreshCurrent(active); }, 30000);
    refreshCurrent(active);
  };
  window.refreshAbaoInbox = () => refreshCurrent(session);
  window.stopAbaoInbox = stop;
})();
