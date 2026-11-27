/* Shared sliding underline; selection and panel loading remain owned by the workbench. */
(() => {
  document.querySelectorAll('#dbwObjectTabs, #dbwObjectSections').forEach(container => {
    let scheduled = false;
    const update = () => {
      scheduled = false;
      const active = container.querySelector('.is-active:not([hidden])');
      if (!active || !container.offsetWidth) return;
      container.style.setProperty('--dbw-tab-x', `${active.offsetLeft}px`);
      container.style.setProperty('--dbw-tab-y', `${active.offsetTop + active.offsetHeight - 2}px`);
      container.style.setProperty('--dbw-tab-width', `${active.offsetWidth}px`);
      container.dataset.indicatorReady = 'true';
    };
    const schedule = () => {
      if (scheduled) return;
      scheduled = true;
      requestAnimationFrame(update);
    };
    new MutationObserver(schedule).observe(container, {
      subtree: true, attributes: true, attributeFilter: ['class', 'hidden'],
    });
    new ResizeObserver(schedule).observe(container);
    schedule();
  });
})();
