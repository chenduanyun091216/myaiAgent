(() => {
  const body = document.body;
  if (!body) return;

  document.addEventListener('pointerdown', () => {
    body.dataset.managerFocusModality = 'pointer';
  }, true);
  document.addEventListener('keydown', event => {
    if (event.key === 'Tab') body.dataset.managerFocusModality = 'keyboard';
  }, true);
})();
