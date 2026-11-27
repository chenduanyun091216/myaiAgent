(() => {
  const root = document.documentElement;
  if (!root.classList.contains('manager-scrollbars') || !document.body) return;

  root.classList.add('manager-scrollbar-overlay-mode');

  const layer = document.createElement('div');
  layer.className = 'manager-scrollbar-overlay-layer';
  document.body.appendChild(layer);

  const records = new Set();
  const modalLayers = new WeakMap();
  const recordByElement = new WeakMap();
  const visibleByElement = new WeakMap();
  const pendingTargetClassChanges = new WeakMap();
  const observedScrollCandidates = new Set();
  let nextId = 1;
  let frame = 0;
  let activeDrag = null;
  let candidateResizeObserver = null;

  function isLayoutVisible(element) {
    return !!element?.isConnected && element.getClientRects().length > 0;
  }

  function needsSubtreeScan(element, name) {
    // Body/documentElement classes describe page-wide state (theme, drawer open,
    // etc.). Treating them as a subtree change makes every drawer toggle rescan
    // the entire Manager DOM synchronously and holds the first animation frame.
    if (element === document.body || element === document.documentElement) return false;
    return name === 'class' || name === 'open' || name === 'aria-expanded' || name === 'aria-hidden' || name.startsWith('data-');
  }

  function setTargetClass(element, enabled) {
    if (element.classList.contains('manager-scrollbar-target') === enabled) return;
    pendingTargetClassChanges.set(element, (pendingTargetClassChanges.get(element) || 0) + 1);
    element.classList.toggle('manager-scrollbar-target', enabled);
  }

  function consumeTargetClassChange(element) {
    const pending = pendingTargetClassChanges.get(element) || 0;
    if (!pending) return false;
    if (pending === 1) pendingTargetClassChanges.delete(element);
    else pendingTargetClassChanges.set(element, pending - 1);
    return true;
  }

  function scrollAxes(element) {
    if (!element || element.nodeType !== 1) return {};
    const style = getComputedStyle(element);
    const watchY = ['auto', 'scroll', 'overlay'].includes(style.overflowY);
    const watchX = ['auto', 'scroll', 'overlay'].includes(style.overflowX);
    const canY = watchY && element.scrollHeight > element.clientHeight + 1;
    const canX = watchX && element.scrollWidth > element.clientWidth + 1;
    return {x:canX, y:canY, watchX, watchY};
  }

  function observeScrollCandidate(element) {
    if (!candidateResizeObserver || observedScrollCandidates.has(element)) return;
    observedScrollCandidates.add(element);
    candidateResizeObserver.observe(element);
  }

  function unobserveScrollCandidate(element) {
    if (!observedScrollCandidates.delete(element)) return;
    candidateResizeObserver?.unobserve(element);
  }

  function unobserveScrollCandidates(node) {
    if (!node || node.nodeType !== 1) return;
    unobserveScrollCandidate(node);
    node.querySelectorAll?.('*').forEach(unobserveScrollCandidate);
  }

  function rightPaddingLane(element, scrollportRight) {
    let ancestor = element.parentElement;
    while (ancestor && ancestor !== root) {
      const style = getComputedStyle(ancestor);
      const paddingRight = parseFloat(style.paddingRight) || 0;
      if (paddingRight >= 8) {
        const rect = ancestor.getBoundingClientRect();
        const innerRight = rect.left + (parseFloat(style.borderLeftWidth) || 0) + ancestor.clientWidth;
        if (Math.abs(innerRight - paddingRight - scrollportRight) <= 2) {
          return Math.max(0, innerRight - scrollportRight);
        }
      }
      if (['hidden', 'clip', 'auto', 'scroll', 'overlay'].includes(style.overflowX)) break;
      ancestor = ancestor.parentElement;
    }
    return 0;
  }

  function targetId(record) {
    const element = record.element;
    if (!element.id) {
      let id = '';
      do { id = `manager-scroll-target-${nextId++}`; } while (document.getElementById(id));
      element.id = id;
      element.dataset.managerScrollbarId = 'true';
      record.generatedId = id;
    }
    return element.id;
  }

  function layerFor(element) {
    const modal = element.closest('dialog:modal');
    if (!modal) return layer;
    let modalLayer = modalLayers.get(modal);
    if (!modalLayer) {
      // A body-level overlay sits underneath a modal dialog's top layer.
      modalLayer = document.createElement('div');
      modalLayer.className = 'manager-scrollbar-overlay-layer';
      modal.appendChild(modalLayer);
      modalLayers.set(modal, modalLayer);
    }
    return modalLayer;
  }

  function makeBar(record, axis) {
    const bar = document.createElement('div');
    bar.className = 'manager-scrollbar-overlay';
    bar.dataset.axis = axis === 'y' ? 'vertical' : 'horizontal';
    if (axis === 'x' && record.element.matches('#managerChatMessages .chat-table-scroll')) {
      bar.dataset.scrollbarContext = 'chat-table';
    }
    bar.setAttribute('role', 'scrollbar');
    bar.setAttribute('aria-orientation', axis === 'y' ? 'vertical' : 'horizontal');
    bar.setAttribute('aria-controls', targetId(record));
    bar.setAttribute('aria-label', `${record.element.getAttribute('aria-label') || '滚动内容'}${axis === 'y' ? '垂直' : '水平'}滚动条`);
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    bar.setAttribute('aria-valuenow', '0');
    bar.setAttribute('aria-valuetext', '0%');
    bar.tabIndex = -1;
    bar.addEventListener('pointerenter', () => { record.hovered = true; show(record); });
    bar.addEventListener('pointerleave', () => { record.hovered = false; hideSoon(record); });
    bar.addEventListener('blur', () => hideSoon(record));

    const thumb = document.createElement('div');
    thumb.className = 'manager-scrollbar-overlay-thumb';
    bar.appendChild(thumb);
    layerFor(record.element).appendChild(bar);

    bar.addEventListener('keydown', event => {
      const element = record.element;
      const max = axis === 'y' ? element.scrollHeight - element.clientHeight : element.scrollWidth - element.clientWidth;
      let step = 0;
      if (axis === 'y' && event.key === 'ArrowUp') step = -40;
      else if (axis === 'y' && event.key === 'ArrowDown') step = 40;
      else if (axis === 'x' && event.key === 'ArrowLeft') step = -40;
      else if (axis === 'x' && event.key === 'ArrowRight') step = 40;
      else if (event.key === 'PageUp') step = -Math.max(40, axis === 'y' ? element.clientHeight : element.clientWidth);
      else if (event.key === 'PageDown') step = Math.max(40, axis === 'y' ? element.clientHeight : element.clientWidth);
      else if (event.key === 'Home') step = -max;
      else if (event.key === 'End') step = max;
      else return;
      event.preventDefault();
      if (axis === 'y') element.scrollTop = Math.max(0, Math.min(max, element.scrollTop + step));
      else element.scrollLeft = Math.max(0, Math.min(max, element.scrollLeft + step));
      show(record);
      scheduleUpdate();
    });

    thumb.addEventListener('pointerdown', event => {
      event.preventDefault();
      bar.focus({preventScroll:true});
      activeDrag = {record, axis, start:axis === 'y' ? event.clientY : event.clientX, scroll:axis === 'y' ? record.element.scrollTop : record.element.scrollLeft, pointerId:event.pointerId};
      try { thumb.setPointerCapture(event.pointerId); } catch (_) {}
      show(record);
    });
    thumb.addEventListener('pointermove', event => {
      if (!activeDrag || activeDrag.record !== record || activeDrag.axis !== axis || activeDrag.pointerId !== event.pointerId) return;
      const element = record.element;
      const scrollMax = axis === 'y' ? element.scrollHeight - element.clientHeight : element.scrollWidth - element.clientWidth;
      const trackLength = axis === 'y' ? element.clientHeight : element.clientWidth;
      const contentLength = axis === 'y' ? element.scrollHeight : element.scrollWidth;
      const thumbLength = Math.max(18, trackLength * trackLength / contentLength);
      const travel = Math.max(1, trackLength - thumbLength);
      const delta = (axis === 'y' ? event.clientY : event.clientX) - activeDrag.start;
      const value = activeDrag.scroll + delta * scrollMax / travel;
      if (axis === 'y') element.scrollTop = Math.max(0, Math.min(scrollMax, value));
      else element.scrollLeft = Math.max(0, Math.min(scrollMax, value));
      scheduleUpdate();
    });
    const stopDrag = event => {
      if (activeDrag?.record === record && activeDrag.axis === axis && activeDrag.pointerId === event.pointerId) activeDrag = null;
    };
    thumb.addEventListener('pointerup', stopDrag);
    thumb.addEventListener('pointercancel', stopDrag);
    return {bar, thumb};
  }

  function removeRecord(record) {
    clearTimeout(record.hideTimer);
    for (const item of Object.values(record.bars)) item?.bar.remove();
    setTargetClass(record.element, false);
    if (record.generatedId && record.element.id === record.generatedId) {
      record.element.removeAttribute('id');
    }
    if (record.generatedId) {
      delete record.element.dataset.managerScrollbarId;
    }
    recordByElement.delete(record.element);
    records.delete(record);
  }

  function ensureTarget(element) {
    if (!element || element.nodeType !== 1 || !element.isConnected) return null;
    if (element.closest('[data-manager-native-scrollbar], .manager-scrollbar-overlay-layer')) return null;
    const visible = isLayoutVisible(element);
    visibleByElement.set(element, visible);
    // Hidden views still contain thousands of nodes. Resolving their computed
    // overflow styles was the dominant cost of a menu switch; they are scanned
    // again as soon as their ancestor becomes the active view.
    if (!visible) {
      const hiddenRecord = recordByElement.get(element);
      if (hiddenRecord) removeRecord(hiddenRecord);
      return null;
    }
    const axes = scrollAxes(element);
    if (axes.watchX || axes.watchY) observeScrollCandidate(element);
    else unobserveScrollCandidate(element);
    let record = recordByElement.get(element);
    if (!axes.x && !axes.y) {
      if (record) removeRecord(record);
      return null;
    }
    if (!record) {
      record = {element, bars:{}, hovered:element.matches(':hover'), hideTimer:0};
      recordByElement.set(element, record);
      records.add(record);
      setTargetClass(element, true);
      element.addEventListener('pointerenter', () => { record.hovered = true; show(record); });
      element.addEventListener('pointerleave', () => { record.hovered = false; hideSoon(record); });
    }
    for (const axis of ['x','y']) {
      if (axes[axis] && !record.bars[axis]) record.bars[axis] = makeBar(record, axis);
      else if (!axes[axis] && record.bars[axis]) { record.bars[axis].bar.remove(); delete record.bars[axis]; }
    }
    if (record.hovered) show(record);
    return record;
  }

  function show(record) {
    clearTimeout(record.hideTimer);
    for (const item of Object.values(record.bars)) item.bar.classList.add('is-visible');
    record.hideTimer = setTimeout(() => hideSoon(record), 900);
  }

  function hideSoon(record) {
    clearTimeout(record.hideTimer);
    record.hideTimer = setTimeout(() => {
      if (record.hovered || activeDrag?.record === record || record.bars.y?.bar === document.activeElement || record.bars.x?.bar === document.activeElement) return;
      for (const item of Object.values(record.bars)) item.bar.classList.remove('is-visible');
    }, 260);
  }

  function updateBar(record, axis, rect, borderLeft, borderTop, innerWidth, innerHeight, hasX, hasY, clip, rightLane) {
    const item = record.bars[axis];
    if (!item) return;
    const element = record.element;
    const host = layerFor(element);
    if (item.bar.parentElement !== host) host.appendChild(item.bar);
    const origin = host === layer ? {left: 0, top: 0} : host.getBoundingClientRect();
    const vertical = axis === 'y';
    const visibleLength = vertical ? Math.max(0, innerHeight - (hasX ? 8 : 0)) : Math.max(0, innerWidth - (hasY ? 8 : 0));
    const scrollLength = vertical ? element.scrollHeight : element.scrollWidth;
    const clientLength = vertical ? element.clientHeight : element.clientWidth;
    const maxScroll = Math.max(0, scrollLength - clientLength);
    if (visibleLength <= 0 || maxScroll <= 0) { item.bar.classList.remove('is-visible'); return; }
    const thumbLength = Math.min(visibleLength, Math.max(18, visibleLength * clientLength / scrollLength));
    const travel = Math.max(0, visibleLength - thumbLength);
    const position = maxScroll ? (vertical ? element.scrollTop : element.scrollLeft) / maxScroll * travel : 0;
    const accent = getComputedStyle(element).getPropertyValue('--manager-dropdown-accent').trim() || getComputedStyle(element).getPropertyValue('--brand').trim() || '#0b7273';
    item.bar.style.setProperty('--manager-scrollbar-accent', accent);
    if (vertical) {
      const barWidth = 8;
      const rightOffset = rightLane >= barWidth ? Math.max(0, (rightLane - barWidth) / 2) : 0;
      const scrollportRight = rect.left + borderLeft + innerWidth;
      const barLeft = rightLane >= barWidth ? scrollportRight + rightOffset : scrollportRight - barWidth;
      item.bar.style.left = `${barLeft - origin.left}px`;
      item.bar.style.top = `${rect.top + borderTop - origin.top}px`;
      item.bar.style.height = `${visibleLength}px`;
      item.bar.style.clipPath = `inset(${Math.max(0, clip.top - (rect.top + borderTop))}px ${Math.max(0, barLeft + barWidth - clip.right)}px ${Math.max(0, rect.top + borderTop + visibleLength - clip.bottom)}px ${Math.max(0, clip.left - barLeft)}px)`;
      item.thumb.style.width = '';
      item.thumb.style.height = `${thumbLength}px`;
      item.thumb.style.transform = `translateY(${position}px)`;
    } else {
      item.bar.style.left = `${rect.left + borderLeft - origin.left}px`;
      item.bar.style.top = `${rect.top + borderTop + innerHeight - 8 - origin.top}px`;
      item.bar.style.width = `${visibleLength}px`;
      item.bar.style.clipPath = `inset(${Math.max(0, clip.top - (rect.top + borderTop + innerHeight - 8))}px ${Math.max(0, rect.left + borderLeft + visibleLength - clip.right)}px ${Math.max(0, rect.top + borderTop + innerHeight - clip.bottom)}px ${Math.max(0, clip.left - (rect.left + borderLeft))}px)`;
      item.thumb.style.height = '';
      item.thumb.style.width = `${thumbLength}px`;
      item.thumb.style.transform = `translateX(${position}px)`;
    }
    const value = Math.round(Math.max(0, Math.min(1, maxScroll ? (vertical ? element.scrollTop : element.scrollLeft) / maxScroll : 0)) * 100);
    item.bar.setAttribute('aria-valuenow', String(value));
    item.bar.setAttribute('aria-valuetext', `${value}%`);
  }

  function updateRecord(record) {
    const element = record.element;
    if (!isLayoutVisible(element)) { removeRecord(record); return; }
    const axes = scrollAxes(element);
    if (!axes.x && !axes.y) { removeRecord(record); return; }
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    const borderLeft = parseFloat(style.borderLeftWidth) || 0;
    const borderTop = parseFloat(style.borderTopWidth) || 0;
    const innerWidth = element.clientWidth;
    const innerHeight = element.clientHeight;
    const scrollportRight = rect.left + borderLeft + innerWidth;
    const rightLane = rightPaddingLane(element, scrollportRight);
    const clip = {
      left:Math.max(0, rect.left + borderLeft),
      top:Math.max(0, rect.top + borderTop),
      right:Math.min(window.innerWidth, scrollportRight + rightLane),
      bottom:Math.min(window.innerHeight, rect.top + borderTop + innerHeight)
    };
    let ancestor = element.parentElement;
    while (ancestor && ancestor !== root) {
      const ancestorStyle = getComputedStyle(ancestor);
      const ancestorRect = ancestor.getBoundingClientRect();
      const clipX = ['hidden', 'clip', 'auto', 'scroll', 'overlay'].includes(ancestorStyle.overflowX);
      const clipY = ['hidden', 'clip', 'auto', 'scroll', 'overlay'].includes(ancestorStyle.overflowY);
      if (clipX || clipY) {
        const left = ancestorRect.left + (parseFloat(ancestorStyle.borderLeftWidth) || 0);
        const top = ancestorRect.top + (parseFloat(ancestorStyle.borderTopWidth) || 0);
        if (clipX) {
          clip.left = Math.max(clip.left, left);
          clip.right = Math.min(clip.right, left + ancestor.clientWidth);
        }
        if (clipY) {
          clip.top = Math.max(clip.top, top);
          clip.bottom = Math.min(clip.bottom, top + ancestor.clientHeight);
        }
      }
      ancestor = ancestor.parentElement;
    }
    const visible = clip.right > clip.left && clip.bottom > clip.top;
    for (const axis of ['x','y']) {
      if (!axes[axis]) continue;
      const item = record.bars[axis];
      item.bar.hidden = !visible;
      if (visible) updateBar(record, axis, rect, borderLeft, borderTop, innerWidth, innerHeight, axes.x, axes.y, clip, rightLane);
    }
  }

  function scheduleUpdate() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      for (const record of records) updateRecord(record);
    });
  }

  candidateResizeObserver = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(entries => {
    for (const {target} of entries) {
      if (!target.isConnected) { unobserveScrollCandidate(target); continue; }
      ensureTarget(target);
    }
    scheduleUpdate();
  });

  const scanJobs = [];
  let scanFrame = 0;
  const SCAN_BUDGET_MS = 4;

  function queueScan(node, force = false) {
    if (!node || node.nodeType !== 1 || !node.isConnected) return;
    if (!force && !isLayoutVisible(node)) return;
    if (scanJobs.some(job => job.root === node)) return;
    if (!force) {
      if (scanJobs.some(job => job.root.contains(node))) return;
      for (let index = scanJobs.length - 1; index >= 0; index -= 1) {
        if (node.contains(scanJobs[index].root)) scanJobs.splice(index, 1);
      }
    }
    scanJobs.push({
      root: node,
      walker: document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT),
      includeRoot: true
    });
    if (!scanFrame) scanFrame = requestAnimationFrame(flushScanJobs);
  }

  function flushScanJobs() {
    scanFrame = 0;
    const deadline = performance.now() + SCAN_BUDGET_MS;
    while (scanJobs.length) {
      const job = scanJobs[0];
      if (!job.root.isConnected || !isLayoutVisible(job.root)) {
        scanJobs.shift();
        continue;
      }
      while (true) {
        let node;
        if (job.includeRoot) {
          job.includeRoot = false;
          node = job.root;
        } else {
          node = job.walker.nextNode();
        }
        if (!node) { scanJobs.shift(); break; }
        if (node.isConnected) ensureTarget(node);
        if (performance.now() >= deadline) break;
      }
      if (performance.now() >= deadline) break;
    }
    scheduleUpdate();
    if (scanJobs.length) scanFrame = requestAnimationFrame(flushScanJobs);
  }

  function scanAncestors(node) {
    let element = node?.nodeType === 1 ? node : node?.parentElement;
    while (element) { ensureTarget(element); element = element.parentElement; }
  }

  document.addEventListener('scroll', event => {
    const element = event.target === document ? document.scrollingElement : event.target;
    ensureTarget(element);
    scheduleUpdate();
  }, true);
  document.addEventListener('transitionend', event => {
    if (event.propertyName === 'transform' && modalLayers.has(event.target)) scheduleUpdate();
  });
  window.addEventListener('resize', () => { queueScan(root); scheduleUpdate(); });
  document.addEventListener('load', event => scanAncestors(event.target), true);
  document.addEventListener('toggle', event => {
    const element = event.target;
    if (!element?.hasAttribute('popover')) return;
    scanAncestors(element);
    queueScan(element);
    scheduleUpdate();
  }, true);

  const observer = new MutationObserver(mutations => {
    for (const mutation of mutations) {
      const element = mutation.target.nodeType === 1 ? mutation.target : mutation.target.parentElement;
      if (element?.closest('.manager-scrollbar-overlay-layer')) continue;
      if (mutation.type === 'attributes' && mutation.attributeName === 'class' && consumeTargetClassChange(element)) continue;
      const attributeName = mutation.attributeName || '';
      if (mutation.type === 'attributes' && (attributeName === 'data-manager-scrollbar-id' || !(needsSubtreeScan(element, attributeName) || attributeName === 'style' || attributeName === 'hidden'))) continue;
      const wasVisible = visibleByElement.get(element);
      if (mutation.type === 'childList') {
        mutation.removedNodes.forEach(unobserveScrollCandidates);
        mutation.addedNodes.forEach(node => queueScan(node, true));
        scanAncestors(mutation.target);
      } else {
        scanAncestors(mutation.target);
        if (mutation.type === 'attributes' && needsSubtreeScan(element, attributeName)) queueScan(element);
        else if (mutation.type === 'attributes' && wasVisible === false && isLayoutVisible(element)) queueScan(element);
      }
    }
    scheduleUpdate();
  });
  observer.observe(root, {subtree:true, childList:true, attributes:true, characterData:true});

  queueScan(root);
  scheduleUpdate();
})();
