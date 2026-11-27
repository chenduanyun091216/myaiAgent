(() => {
  const pending = new Map();
  function load(name) {
    if (pending.has(name)) return pending.get(name);
    const reference = document.querySelector(`script[data-manager-asset="${name}"]`);
    if (!reference) return Promise.reject(new Error('未找到功能资源，请刷新页面后重试'));
    const promise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = reference.dataset.src;
      script.onload = () => resolve();
      script.onerror = () => { script.remove(); pending.delete(name); reject(new Error('功能资源加载失败，请重试')); };
      document.head.append(script);
    });
    pending.set(name, promise);
    return promise;
  }
  let workflowRequest = null, workflowGeneration = 0;
  window.loadManagerWorkflow = () => {
    if (!workflowRequest) {
      const root = document.getElementById('view-workflow');
      root?.setAttribute('aria-busy', 'true');
      const generation = workflowGeneration;
      workflowRequest = load('workflow').then(() => { if (generation === workflowGeneration) return window.loadWorkflows(); }).catch(error => {
        if (generation === workflowGeneration) { workflowRequest = null; throw error; }
      }).finally(() => { if (generation === workflowGeneration) root?.removeAttribute('aria-busy'); });
    }
    return workflowRequest;
  };
  window.addEventListener?.('manager-cache-reset', () => { workflowGeneration++; workflowRequest = null; });
  window.loadManagerAsset = load;
})();
