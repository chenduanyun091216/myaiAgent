/* Animate selection without owning tab activation, focus, or panel loading. */
(() => {
  const groups = '[role="tablist"], #dbwObjectSections, [data-glass-tabs]';
  const tabs = [
    ':scope > :is([role="tab"], .data-management-tab, .dbw-object-section, [data-chat-agent-engine])',
    ':scope > :is(.dbw-query-tab-wrap, li) > [role="tab"]',
    ':scope > .api-custom-choice > [role="tab"]',
  ].join(', ');
  const surface = tab => tab?.matches('.dbw-query-tab') ? tab.parentElement : tab;
  const selected = '[aria-selected="true"], :not([aria-selected]):is(.is-active, .active), li.active > button:not([aria-selected])';
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const initialized = new WeakSet();

  function connect(group) {
    if (initialized.has(group)) return;
    initialized.add(group);
    const glass = !group.matches('#swagger-category, .api-custom-list');
    if (glass) group.classList.add('manager-glass-tabs');
    let current, key, box, motion;
    let panelAnimations = [], panelObserver;

    function clearPanels() {
      panelObserver?.disconnect();
      panelObserver = null;
      panelAnimations.forEach(animation => animation.cancel());
      panelAnimations = [];
    }

    function animatePanels(tab) {
      clearPanels();
      if (!Element.prototype.animate) return;
      const ids = group.dataset?.tabPanels || tab.getAttribute('aria-controls');
      const panels = (ids || '').split(/\s+/).map(id => document.getElementById(id)).filter(Boolean);
      function reveal() {
        for (const panel of panels.filter(panel => !panel.hidden && panel.getClientRects().length)) {
          panels.splice(panels.indexOf(panel), 1);
          const animation = panel.animate([
            {scale: .995, opacity: .78},
            {scale: 1, opacity: 1},
          ], {duration: 750, easing: 'cubic-bezier(.4, 0, .2, 1)'});
          // Apply the opening frame before paint, while playback is still pending.
          animation.currentTime = 0;
          panelAnimations.push(animation);
        }
        if (!panels.length) panelObserver?.disconnect();
      }
      reveal();
      if (!panels.length) return;
      panelObserver = new MutationObserver(reveal);
      panels.forEach(panel => panelObserver.observe(panel, {
        attributes: true, attributeFilter: ['class', 'hidden', 'style'],
      }));
    }

    function bounds(element) {
      if (!element?.isConnected) return null;
      const rect = element.getBoundingClientRect();
      if (!rect.width || !rect.height) return null;
      const origin = group.getBoundingClientRect();
      return {
        left: rect.left - origin.left + group.scrollLeft - group.clientLeft,
        top: rect.top - origin.top + group.scrollTop - group.clientTop,
        width: rect.width,
        height: rect.height,
      };
    }

    function clear() {
      if (!motion) return;
      const { marker, animation } = motion;
      motion = null;
      animation.cancel();
      marker.remove();
      current?.classList.remove('manager-glass-moving');
    }

    function update() {
      const buttons = [...group.querySelectorAll(tabs)];
      if (glass) buttons.forEach(button => {
        if (!button.classList.contains('manager-glass-tab')) button.classList.add('manager-glass-tab');
      });
      const next = buttons.find(button => button.matches(selected));
      const nextKey = next && (next.dataset.glassTabKey || next.dataset.tag || next.id || next);
      const from = bounds(motion?.marker) || bounds(surface(current)) || box;
      if (glass && next !== current) {
        current?.classList.remove('manager-glass-selected');
        next?.classList.add('manager-glass-selected');
      }
      if (nextKey === key && next === current && (!motion || motion.marker.isConnected)) {
        box = bounds(surface(current)) || box;
        return;
      }

      clear();
      const changed = nextKey !== key;
      if (changed && key && next) animatePanels(next);
      else if (!next) clearPanels();
      current = next;
      key = nextKey;
      box = bounds(surface(next));
      if (!glass || !changed || !from || !box || reduced.matches || !Element.prototype.animate) return;

      const marker = document.createElement(group.matches('ul') ? 'li' : 'span');
      marker.className = 'manager-glass-marker';
      marker.setAttribute('aria-hidden', 'true');
      for (const property of ['left', 'top', 'width', 'height']) marker.style[property] = box[property] + 'px';
      group.append(marker);
      next.classList.add('manager-glass-moving');

      const x = from.left + (from.width - box.width) / 2 - box.left;
      const y = from.top + (from.height - box.height) / 2 - box.top;
      const overshoot = Math.sign(-x) * Math.min(box.width * .075, Math.abs(x) * .16);
      const frame = (offset, dx, dy, sx, sy, easing) => ({
        offset, easing, transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})`,
      });
      const animation = marker.animate([
        frame(0, x, y, from.width / box.width, from.height / box.height, 'ease-out'),
        frame(.28, x * .65, y * .53, 1.23, .84, 'ease-out'),
        frame(.59, overshoot, 0, .91, 1.07, 'ease-in-out'),
        frame(.79, -overshoot * .28, 0, 1.04, .97, 'ease-out'),
        frame(1, 0, 0, 1, 1, 'linear'),
      ], { duration: 500, fill: 'forwards' });
      motion = { marker, animation };
      animation.onfinish = () => { if (motion?.animation === animation) clear(); };
    }

    // Capture the old position before a click handler can replace all tab nodes.
    group.addEventListener('click', () => { box = bounds(motion?.marker) || bounds(surface(current)) || box; }, true);
    new MutationObserver(update).observe(group, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['aria-selected', 'class', 'hidden'],
    });
    const resize = new ResizeObserver(() => {
      const next = bounds(surface(current));
      if (motion && (!next || ['left', 'top', 'width', 'height'].some(prop => next[prop] !== box[prop]))) clear();
      box = next;
    });
    resize.observe(group);
    update();

    // Removed groups can be collected without registering a global listener per group.
    group.addEventListener('manager-glass-reduce', clear);
  }

  function discover(root) {
    if (root.matches(groups)) connect(root);
    root.querySelectorAll(groups).forEach(connect);
  }

  discover(document.documentElement);
  new MutationObserver(records => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (node.nodeType === 1 && (node.childElementCount || node.matches(groups))) discover(node);
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
  reduced.addEventListener('change', () => {
    document.querySelectorAll(groups).forEach(group => group.dispatchEvent(new Event('manager-glass-reduce')));
  });
})();
