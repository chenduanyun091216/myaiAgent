(() => {
  let hint = null;
  let activeField = null;
  let pendingField = null;
  let hintScheduled = false;

  function fieldLabel(field) {
    const label = field.labels?.[0];
    const text = label?.querySelector?.('span')?.textContent
      || Array.from(label?.childNodes || []).map(node => node.textContent || '').join(' ');
    return field.dataset?.validationLabel
      || field.getAttribute?.('aria-label')
      || text?.trim()
      || field.placeholder?.trim()
      || '此字段';
  }

  function validationMessage(field) {
    if (field.validity?.valueMissing) return `请填写${fieldLabel(field)}`;
    return field.validationMessage || '请检查输入内容';
  }

  function getHint() {
    if (hint) return hint;
    hint = document.getElementById('manager-validation-hint');
    if (!hint) {
      hint = document.createElement('div');
      hint.id = 'manager-validation-hint';
      hint.setAttribute('role', 'alert');
      hint.setAttribute('aria-live', 'assertive');
      if (typeof hint.showPopover === 'function') hint.setAttribute('popover', 'manual');
      document.body.append(hint);
    }
    return hint;
  }

  function hideHint() {
    if (!hint) return;
    if (typeof hint.hidePopover === 'function' && hint.matches(':popover-open')) hint.hidePopover();
    else hint.hidden = true;
    activeField = null;
  }

  function showHint(field) {
    if (!field || field.isConnected === false) return;
    const target = getHint();
    target.textContent = validationMessage(field);
    activeField = field;
    try { field.focus(); } catch (_) {}
    target.hidden = false;
    if (typeof target.showPopover === 'function') {
      if (!target.matches(':popover-open')) target.showPopover();
    }

    const fieldRect = field.getBoundingClientRect();
    const hintRect = target.getBoundingClientRect();
    const viewportWidth = window.innerWidth || document.documentElement.clientWidth;
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
    const left = Math.max(8, Math.min(fieldRect.left, viewportWidth - hintRect.width - 8));
    const below = fieldRect.bottom + 6;
    const top = below + hintRect.height <= viewportHeight - 8
      ? below
      : Math.max(8, fieldRect.top - hintRect.height - 6);
    target.style.left = `${left}px`;
    target.style.top = `${top}px`;
    target.style.right = 'auto';
    target.style.bottom = 'auto';
  }

  document.addEventListener('invalid', event => {
    event.preventDefault();
    if (!pendingField) pendingField = event.target;
    if (hintScheduled) return;
    hintScheduled = true;
    queueMicrotask(() => {
      const field = pendingField;
      pendingField = null;
      hintScheduled = false;
      showHint(field);
    });
  }, true);

  document.addEventListener('input', event => {
    if (event.target === activeField) hideHint();
  }, true);
  document.addEventListener('change', event => {
    if (event.target === activeField) hideHint();
  }, true);
  document.addEventListener('focusin', event => {
    if (activeField && event.target !== activeField) hideHint();
  }, true);
})();
