function applyManagerAuthTheme() {
  let theme = 'light';
  try {
    if (localStorage.getItem('myai_manager_theme') === 'midnight') theme = 'midnight';
  } catch (_) {
    // Keep the login page usable when browser storage is unavailable.
  }
  document.documentElement.dataset.authTheme = theme;
}
applyManagerAuthTheme();

// Keep the initial markup hidden until Manager finishes configuring its surfaces.
document.documentElement.dataset.managerBooting = 'true';
if (typeof window !== 'undefined') {
  window.setTimeout(() => { delete document.documentElement.dataset.managerBooting; }, 4000);
}

// Resolve the existing session before painting the separate log window.
if (typeof location !== 'undefined') {
  const params = new URLSearchParams(location.search);
  if (params.get('view') === 'runtime-logs' && params.get('runtime_logs_auto') === '1') {
    document.documentElement.dataset.runtimeLogsPending = 'true';
  }
}
