(() => {
  const view = document.getElementById('view-app-config');
  view.append(document.getElementById('managerAnnouncementsTemplate').content.cloneNode(true));
  const byId = id => document.getElementById(id);
  const panel = byId('managerAnnouncements');
  const history = byId('announcementHistory');
  const form = byId('announcementForm');
  let editor;
  const status = byId('announcementStatus');
  const rows = byId('announcementRows');
  const previous = byId('announcementPrevious');
  const next = byId('announcementNext');
  const add = byId('announcementNew');
  const publish = byId('announcementPublish');
  let offset = 0;
  let roles = [];
  let requestId = 0;
  let owner = null;

  function request(action, payload) {
    return api('/myai/apijson/manager/abao-inbox/announcements/' + action, {
      method: 'POST', body: JSON.stringify({...payload, expected_user: managerCurrentUser?.username}),
    });
  }

  function actionButton(row, action, label, group) {
    const button = document.createElement('button');
    button.type = 'button';
    const deleting = action === 'delete';
    button.className = `scheduler-mini-btn${deleting ? ' is-danger' : ''}`;
    const icon = {
      delete: '<path d="M5 7h14M10 11v6m4-6v6M8 7l1 12h6l1-12M9 7V4h6v3"/>',
      stop: '<path stroke-linecap="round" stroke-linejoin="round" d="m3 3 18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.2A10 10 0 0 1 12 5c6 0 10 7 10 7a16 16 0 0 1-2.3 2.9M6.3 6.3A18 18 0 0 0 2 12s4 7 10 7a10 10 0 0 0 4.8-1.4"/>',
      resume: '<path stroke-linejoin="round" d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    }[action];
    button.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true" focusable="false">${icon}</svg><span></span>`;
    button.lastElementChild.textContent = label;
    button.onclick = async () => {
      const user = managerCurrentUser;
      const question = {
        delete: `删除「${row.title}」？公告及其已读记录将永久删除。`,
        stop: `停止展示「${row.title}」？接收人将无法在首页看到，历史记录仍可查看。`,
        resume: `开启展示「${row.title}」？原接收角色中尚未读过的用户可在首页看到，失效时间保持不变。`,
      }[action];
      if (!await uiConfirm(question) || user !== managerCurrentUser || !group.isConnected) return;
      const buttons = [...group.querySelectorAll('button')];
      if (buttons.some(item => item.disabled)) return;
      buttons.forEach(item => { item.disabled = true; });
      try {
        await request(`${encodeURIComponent(row.id)}/${action}`, {});
        if (user !== managerCurrentUser) return;
        window.refreshAbaoInbox?.();
        const page = action === 'delete' && rows.childElementCount === 1 ? Math.max(0, offset - 20) : offset;
        await load(page);
      } catch (error) {
        if (user === managerCurrentUser) status.textContent = error.message;
      } finally {
        buttons.forEach(item => { item.disabled = false; });
      }
    };
    return button;
  }

  async function load(page = 0) {
    const user = managerCurrentUser;
    const id = ++requestId;
    add.disabled = previous.disabled = next.disabled = true;
    status.textContent = '正在加载公告…';
    try {
      const data = await request('history', {offset: page});
      if (id !== requestId || user !== managerCurrentUser || panel.hidden) return;
      roles = data.roles;
      offset = page;
      const fragment = document.createDocumentFragment();
      for (const row of data.announcements) {
        const tr = document.createElement('tr');
        const statusTone = {'展示中': 'active', '已停止展示': 'stopped', '已过展示期': 'expired'}[row.status];
        for (const [value, badge] of [
          [row.title], [row.role_names.join('、')], [row.published_by, 'publisher'],
          [row.published_at], [row.expires_at], [row.status, statusTone],
        ]) {
          const td = document.createElement('td');
          if (badge && value) {
            const chip = document.createElement('span');
            chip.className = `announcement-badge is-${badge}`;
            chip.textContent = value;
            td.append(chip);
          } else td.textContent = value ?? '—';
          tr.append(td);
        }
        const actions = document.createElement('td');
        const group = document.createElement('div');
        group.className = 'announcement-row-actions';
        if (row.status === '展示中') group.append(actionButton(row, 'stop', '停止展示', group));
        if (row.can_resume) group.append(actionButton(row, 'resume', '开启展示', group));
        group.append(actionButton(row, 'delete', '删除', group));
        actions.append(group);
        tr.append(actions);
        fragment.append(tr);
      }
      rows.replaceChildren(fragment);
      previous.disabled = offset === 0;
      next.disabled = data.next_offset == null;
      add.disabled = !roles.length;
      status.textContent = rows.childElementCount ? '' : '暂无人工发布的公告。';
    } catch (error) {
      if (id === requestId && user === managerCurrentUser) status.textContent = error.message;
    }
  }

  function updateDuration() {
    const custom = form.elements.duration.value === 'custom';
    byId('announcementCustomDuration').hidden = !custom;
    byId('announcementDays').disabled = !custom;
    byId('announcementDays').required = custom;
  }

  form.addEventListener('change', event => {
    if (event.target.name === 'duration') updateDuration();
  });

  function showHistory() {
    form.hidden = true;
    history.hidden = false;
    history.querySelector('footer').before(status);
    panel.scrollTop = 0;
    status.textContent = '';
  }

  window.loadManagerAnnouncements = () => {
    if (owner !== managerCurrentUser) {
      owner = managerCurrentUser;
      rows.replaceChildren();
      form.reset();
      updateDuration();
      editor?.setText('');
      editor?.history.clear();
      offset = 0;
      showHistory();
    }
    if (form.hidden) void load(offset);
  };

  add.onclick = () => {
    form.reset();
    updateDuration();
    if (!window.Quill) {
      status.textContent = '正文编辑器未加载，请刷新页面后重试。';
      return;
    }
    if (!editor) {
      editor = new window.Quill(byId('announcementBody'), {
        placeholder: '输入公告内容',
        theme: 'snow',
        formats: ['font', 'size', 'header', 'bold', 'italic', 'underline', 'strike', 'color', 'background', 'align', 'list', 'blockquote'],
        modules: {toolbar: '#announcementToolbar', history: {userOnly: true}},
      });
      const pickers = byId('announcementToolbar').querySelectorAll('.ql-picker');
      const pickerLabels = {font: '字体', size: '字号', header: '段落样式', color: '文字颜色',
        background: '背景颜色', align: '对齐方式'};
      for (const picker of pickers) {
        const format = Object.keys(pickerLabels).find(key => picker.classList.contains('ql-' + key));
        if (format) picker.querySelector('.ql-picker-label').setAttribute('aria-label', pickerLabels[format]);
      }
      editor.root.setAttribute('role', 'textbox');
      editor.root.setAttribute('aria-multiline', 'true');
      editor.root.setAttribute('aria-required', 'true');
      editor.root.setAttribute('aria-labelledby', 'announcementBodyLabel');
      // Quill can remain ql-blank until the IME commits its text.
      editor.root.addEventListener('compositionstart', () => { editor.root.dataset.composing = ''; });
      editor.root.addEventListener('compositionend', () => { delete editor.root.dataset.composing; });
      editor.root.addEventListener('pointerdown', () => { editor.root.dataset.pointerFocus = ''; });
      editor.root.addEventListener('blur', () => {
        delete editor.root.dataset.composing;
        delete editor.root.dataset.pointerFocus;
      });
    }
    editor.setText('');
    editor.history.clear();
    byId('announcementRoles').replaceChildren(...roles.map(role => {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.name = 'role';
      input.value = role.id;
      label.append(input, document.createTextNode(role.name));
      return label;
    }));
    form.querySelector('footer').before(status);
    history.hidden = true;
    form.hidden = false;
    panel.scrollTop = 0;
    status.textContent = '';
    byId('announcementTitle').focus();
  };
  byId('announcementCancel').addEventListener('click', () => {
    showHistory();
    add.focus();
  });
  byId('announcementRefresh').onclick = () => void load(offset);
  previous.onclick = () => void load(Math.max(0, offset - 20));
  next.onclick = () => void load(offset + 20);
  form.onsubmit = async event => {
    event.preventDefault();
    if (publish.disabled || !editor) return;
    const user = managerCurrentUser;
    const fields = new FormData(form);
    const roleIds = fields.getAll('role').map(Number);
    const duration = fields.get('duration');
    const durationDays = duration === 'custom' ? byId('announcementDays').valueAsNumber : Number(duration);
    if (!roleIds.length || !editor.getText().trim()) {
      status.textContent = roleIds.length ? '请输入公告正文。' : '至少选择一个接收角色。';
      (roleIds.length ? editor : form.querySelector('[name="role"]'))?.focus();
      return;
    }
    publish.disabled = true;
    byId('announcementCancel').disabled = true;
    status.textContent = '正在发布…';
    try {
      await request('publish', {title: byId('announcementTitle').value, rich_body: editor.getSemanticHTML(), role_ids: roleIds, duration_days: durationDays});
      if (user !== managerCurrentUser) return;
      showHistory();
      await load();
      if (user === managerCurrentUser && !panel.hidden) {
        status.textContent ||= '公告已发布。';
        add.focus();
      }
      window.refreshAbaoInbox?.();
    } catch (error) {
      if (user === managerCurrentUser) status.textContent = error.message;
    } finally {
      publish.disabled = false;
      byId('announcementCancel').disabled = false;
    }
  };
  if (byId('managerAnnouncementsTab').getAttribute('aria-selected') === 'true') {
    panel.hidden = false;
    window.loadManagerAnnouncements();
  }
})();
