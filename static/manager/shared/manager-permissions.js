(function () {
  let toastTimer;
  let toast;
  let toastPointerMoveHandler;
  let toastPointerX;
  let toastPointerY;
  let lastPointerX;
  let lastPointerY;
  let lastPointerAt = 0;
  function rememberPointer(event) {
    if (!['click', 'pointerdown'].includes(event.type)) return;
    const x = Number(event.clientX), y = Number(event.clientY);
    if (!Number.isFinite(x) || !Number.isFinite(y) || (x === 0 && y === 0)) return;
    lastPointerX = x;
    lastPointerY = y;
    lastPointerAt = Date.now();
  }
  window.showManagerPermissionToast = (message, event) => {
    toast = document.getElementById('managerPermissionToast');
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'managerPermissionToast';
      toast.setAttribute('role', 'status');
      toast.setAttribute('aria-live', 'polite');
      (document.getElementById('shell') || document.body).appendChild(toast);
    }
    toast.textContent = message || '无权执行该操作，仅创建者或管理员可操作';
    toast.hidden = false;
    document.removeEventListener?.('pointermove', toastPointerMoveHandler, true);
    toastPointerMoveHandler = null;
    const eventX = Number(event?.clientX), eventY = Number(event?.clientY);
    const eventHasPosition = event?.type !== 'keydown'
      && Number.isFinite(eventX) && Number.isFinite(eventY) && (eventX !== 0 || eventY !== 0);
    const useRecentPointer = !eventHasPosition && event?.type !== 'keydown'
      && lastPointerAt && Date.now() - lastPointerAt <= 1800;
    const point = eventHasPosition ? {x: eventX, y: eventY}
      : useRecentPointer ? {x: lastPointerX, y: lastPointerY} : null;
    if (point && window.innerWidth && window.innerHeight) {
      const {x, y} = point;
      toastPointerX = x;
      toastPointerY = y;
      const margin = 12;
      toast.style.left = `${x}px`;
      toast.style.top = `${y}px`;
      toast.style.transform = 'translate(-50%, calc(-100% - 10px))';
      const rect = toast.getBoundingClientRect();
      const left = Math.min(Math.max(x, margin + rect.width / 2), window.innerWidth - margin - rect.width / 2);
      const arrowLeft = Math.min(Math.max(x - (left - rect.width / 2), 14), rect.width - 14);
      const above = y - rect.height - 10 >= margin;
      toast.style.left = `${left}px`;
      toast.style.setProperty?.('--manager-permission-arrow-left', `${arrowLeft}px`);
      toast.style.transform = above ? 'translate(-50%, calc(-100% - 10px))' : 'translate(-50%, 10px)';
      toast.dataset.placement = above ? 'above' : 'below';
      toastPointerMoveHandler = (moveEvent) => {
        if (!toast || toast.hidden) return;
        const moveX = Number(moveEvent.clientX), moveY = Number(moveEvent.clientY);
        if (!Number.isFinite(moveX) || !Number.isFinite(moveY)) return;
        if (Math.abs(moveX - toastPointerX) > 6 || Math.abs(moveY - toastPointerY) > 6) {
          toast.hidden = true;
          clearTimeout(toastTimer);
          document.removeEventListener?.('pointermove', toastPointerMoveHandler, true);
          toastPointerMoveHandler = null;
        }
      };
      document.addEventListener('pointermove', toastPointerMoveHandler, true);
    } else {
      toast.style.left = '';
      toast.style.top = '';
      toast.style.transform = '';
      toast.style.setProperty?.('--manager-permission-arrow-left', '');
      delete toast.dataset.placement;
    }
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toast.hidden = true;
      document.removeEventListener?.('pointermove', toastPointerMoveHandler, true);
      toastPointerMoveHandler = null;
    }, 2200);
  };
  window.setManagerPermission = (control, allowed, message) => {
    if (!control) return;
    if (allowed) {
      delete control.dataset.managerPermission;
      control.removeAttribute('aria-disabled');
    } else {
      control.dataset.managerPermission = message || '无权执行该操作，仅创建者或管理员可操作';
      control.setAttribute('aria-disabled', 'true');
    }
    if (control.matches('button')) control.disabled = false;
    control.classList.toggle('manager-permission-denied', !allowed);
  };
  function blockDeniedAction(event) {
    rememberPointer(event);
    const control = event.target.closest?.('[data-manager-permission]');
    if (!control) return;
    if (event.type === 'keydown' && ['Tab', 'Escape'].includes(event.key)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (['click', 'pointerdown', 'keydown', 'drop', 'paste'].includes(event.type)) showManagerPermissionToast(control.dataset.managerPermission, event);
  }
  for (const type of ['click', 'pointerdown', 'keydown', 'drop', 'paste']) document.addEventListener(type, blockDeniedAction, true);
})();
