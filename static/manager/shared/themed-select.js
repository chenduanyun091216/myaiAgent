(function () {
  'use strict';

  var shell = document.getElementById('shell') || document.querySelector('[data-manager-select-root]');
  if (!shell) return;

  var selectSelector = '#shell select, #abao-memory-panel select, [data-manager-select-dialog] select, [data-manager-select-root] #swagger-category';

  var menu = document.createElement('div');
  menu.id = 'manager-select-popover';
  menu.className = 'manager-select-popover';
  menu.setAttribute('role', 'presentation');
  menu.hidden = true;
  var search = document.createElement('input');
  search.className = 'manager-select-search';
  search.type = 'search';
  search.placeholder = '搜索选项…';
  search.setAttribute('aria-label', '搜索下拉选项');
  search.hidden = true;
  var optionList = document.createElement('div');
  optionList.className = 'manager-select-options manager-scrollbars';
  optionList.setAttribute('role', 'listbox');
  menu.append(search, optionList);
  document.body.appendChild(menu);

  var tooltip = document.createElement('div');
  tooltip.id = 'manager-select-tooltip';
  tooltip.className = 'manager-select-tooltip';
  tooltip.setAttribute('role', 'tooltip');
  tooltip.hidden = true;
  document.body.appendChild(tooltip);

  var active = null;
  var nextMenuId = 0;
  var pointerSelect = null;
  var pointerClickTime = 0;
  var typeaheadText = '';
  var typeaheadTimer = 0;
  var positionFrame = 0;
  var optionObserver = null;
  var tooltipTarget = null;
  var tooltipTimer = 0;
  var priorDescribedBy = null;

  function selectElement(target) {
    return target && target.closest ? target.closest(selectSelector) : null;
  }

  function isSupported(select) {
    if (!select || !select.matches(selectSelector) || select.matches(':disabled') || select.multiple || select.size > 1) return false;
    if (select.closest('.data-time-picker, .data-time-menu, [data-preserve-native-picker]')) return false;
    var style = window.getComputedStyle(select);
    var rect = select.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  }

  function optionLabel(option) {
    return String(option.label || option.textContent || '').trim();
  }

  function badgeHue(key) {
    var hue = 0;
    for (var index = 0; index < key.length; index++) hue = (hue * 31 + key.charCodeAt(index)) % 360;
    return hue;
  }

  function optionDisabled(option) {
    return option.disabled || !!option.closest('optgroup[disabled]');
  }

  function syncTitle(select) {
    var prior = select.dataset.managerSelectTitle;
    if (prior != null && select.getAttribute('title') === prior) select.removeAttribute('title');
    delete select.dataset.managerSelectTitle;
  }

  function saveAria(select) {
    var names = ['aria-expanded', 'aria-controls', 'aria-activedescendant', 'aria-haspopup'];
    var saved = {};
    names.forEach(function (name) { saved[name] = select.getAttribute(name); });
    return saved;
  }

  function restoreAria(select, saved) {
    Object.keys(saved).forEach(function (name) {
      if (saved[name] == null) select.removeAttribute(name);
      else select.setAttribute(name, saved[name]);
    });
  }

  function menuColors() {
    var style = window.getComputedStyle(shell);
    ['surface', 'text', 'border', 'hover', 'selected', 'accent', 'muted'].forEach(function (name) {
      var value = style.getPropertyValue('--manager-dropdown-' + name).trim();
      if (value) {
        menu.style.setProperty('--manager-dropdown-' + name, value);
        tooltip.style.setProperty('--manager-dropdown-' + name, value);
      }
    });
    menu.dataset.theme = shell.dataset.theme || 'default';
    tooltip.dataset.theme = menu.dataset.theme;
  }

  function positionTooltip(target) {
    var rect = target.getBoundingClientRect();
    var fitContent = target.dataset.managerTooltipFit === 'true';
    tooltip.classList.toggle('is-fit-content', fitContent);
    if (fitContent) {
      tooltip.style.width = 'max-content';
    } else {
      var canvas = document.createElement('canvas').getContext('2d');
      var style = window.getComputedStyle(tooltip);
      if (canvas) canvas.font = style.font;
      var textWidth = canvas ? canvas.measureText(tooltip.textContent).width : 260;
      var maxWidth = Math.max(120, Math.min(480, window.innerWidth - 16));
      var width = Math.min(target.id === 'managerChatModel' ? Math.ceil(textWidth) + 22 : Math.max(150, Math.ceil(textWidth) + 24), maxWidth);
      tooltip.style.width = width + 'px';
    }
    var left = Math.max(8, Math.min(rect.left, window.innerWidth - tooltip.getBoundingClientRect().width - 8));
    var top = rect.bottom + 7;
    if (top + tooltip.offsetHeight > window.innerHeight - 8) top = Math.max(8, rect.top - tooltip.offsetHeight - 7);
    tooltip.style.left = left + 'px';
    tooltip.style.top = top + 'px';
  }

  function hideTooltip() {
    window.clearTimeout(tooltipTimer);
    tooltipTimer = 0;
    if (tooltipTarget && priorDescribedBy != null) tooltipTarget.setAttribute('aria-describedby', priorDescribedBy);
    else if (tooltipTarget) tooltipTarget.removeAttribute('aria-describedby');
    tooltipTarget = null;
    priorDescribedBy = null;
    tooltip.hidden = true;
    tooltip.textContent = '';
  }

  function tooltipText(target) {
    var title = target.dataset.managerTooltipText;
    if (title) return title;
    if (target.id !== 'dataDistributionTbName') return '';
    var option = target.options[target.selectedIndex];
    var text = option ? optionLabel(option) : '';
    if (!text) return '';
    var canvas = document.createElement('canvas').getContext('2d');
    var style = window.getComputedStyle(target);
    if (canvas) canvas.font = style.font;
    var availableWidth = target.clientWidth - parseFloat(style.paddingLeft || 0) - parseFloat(style.paddingRight || 0) - 28;
    return canvas && canvas.measureText(text).width <= availableWidth ? '' : text;
  }

  function showTooltip(target, text) {
    if (!target || !text || !shell.contains(target)) return;
    tooltipColors();
    tooltip.textContent = text;
    target.setAttribute('aria-describedby', [priorDescribedBy, tooltip.id].filter(Boolean).join(' '));
    tooltip.hidden = false;
    positionTooltip(target);
  }

  function tooltipColors() {
    menuColors();
  }

  function queueTooltip(target) {
    var text = tooltipText(target);
    if (!target || !text) return;
    if (tooltipTarget !== target) {
      hideTooltip();
      tooltipTarget = target;
      priorDescribedBy = target.getAttribute('aria-describedby');
    }
    window.clearTimeout(tooltipTimer);
    tooltipTimer = window.setTimeout(function () { showTooltip(target, text); }, 360);
  }

  function themeNativeTitle(element) {
    if (!element || !shell.contains(element)) return;
    if (!element.hasAttribute('title')) {
      var prior = element.dataset.managerTooltipText;
      delete element.dataset.managerTooltipText;
      if (element.dataset.managerTooltipAria === 'true' && element.getAttribute('aria-description') === prior) element.removeAttribute('aria-description');
      delete element.dataset.managerTooltipAria;
      return;
    }
    var text = element.getAttribute('title');
    if (text) {
      element.dataset.managerTooltipText = text;
      if (!element.hasAttribute('aria-description') || element.dataset.managerTooltipAria === 'true') {
        element.setAttribute('aria-description', text);
        element.dataset.managerTooltipAria = 'true';
      }
    } else {
      var prior = element.dataset.managerTooltipText;
      delete element.dataset.managerTooltipText;
      if (element.dataset.managerTooltipAria === 'true' && element.getAttribute('aria-description') === prior) element.removeAttribute('aria-description');
      delete element.dataset.managerTooltipAria;
    }
    element.removeAttribute('title');
  }

  function themeNativeTitles(root) {
    if (!root || !root.querySelectorAll) return;
    if (root.matches && root.matches('#shell [title]')) themeNativeTitle(root);
    root.querySelectorAll('#shell [title], [title]').forEach(themeNativeTitle);
  }

  function rowFor(index) {
    return optionList.querySelector('[data-option-index="' + index + '"]');
  }

  function availableIndices() {
    if (!active) return [];
    return Array.from(active.select.options).map(function (option, index) {
      return option.hidden || optionDisabled(option) ? -1 : index;
    }).filter(function (index) { return index >= 0; });
  }

  function setActive(index, scrollIntoView) {
    if (!active) return;
    var row = rowFor(index);
    if (!row || row.getAttribute('aria-disabled') === 'true') return;
    optionList.querySelectorAll('.manager-select-option.is-active').forEach(function (item) { item.classList.remove('is-active'); });
    row.classList.add('is-active');
    active.index = index;
    active.select.setAttribute('aria-activedescendant', row.id);
    if (scrollIntoView) row.scrollIntoView({ block: 'nearest' });
  }

  function moveActive(step) {
    var choices = availableIndices();
    if (!choices.length) return;
    var position = choices.indexOf(active.index);
    var next = position < 0 ? (step > 0 ? 0 : choices.length - 1) : Math.max(0, Math.min(choices.length - 1, position + step));
    setActive(choices[next], true);
  }

  function renderOptions() {
    if (!active) return;
    optionList.replaceChildren();
    var select = active.select;
    var searchable = select.options.length >= 8;
    search.hidden = !searchable;
    menu.setAttribute('role', 'presentation');
    search.value = active.query;
    var currentGroup = null;
    var groupNode = null;
    var count = 0;

    Array.from(select.options).forEach(function (option, index) {
      if (option.hidden) return;
      if (active.query && optionLabel(option).toLocaleLowerCase().indexOf(active.query.toLocaleLowerCase()) < 0) return;
      var group = option.parentElement && option.parentElement.tagName === 'OPTGROUP' ? option.parentElement : null;
      if (group !== currentGroup) {
        currentGroup = group;
        groupNode = null;
        if (group) {
          groupNode = document.createElement('div');
          groupNode.className = 'manager-select-group';
          groupNode.setAttribute('role', 'group');
          groupNode.setAttribute('aria-label', group.label || '选项');
          var heading = document.createElement('div');
          heading.className = 'manager-select-group-label';
          heading.setAttribute('role', 'presentation');
          heading.textContent = group.label || '';
          groupNode.appendChild(heading);
          optionList.appendChild(groupNode);
        }
      }

      var row = document.createElement('div');
      row.className = 'manager-select-option';
      row.id = menu.id + '-option-' + index;
      row.dataset.optionIndex = String(index);
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(index === select.selectedIndex));
      var badgeText = option.dataset ? option.dataset.managerOptionBadge : '';
      if (badgeText) {
        row.classList.add('has-badge');
        var label = document.createElement('span');
        label.className = 'manager-select-option-label';
        label.textContent = option.dataset.managerOptionLabel || optionLabel(option);
        var badge = document.createElement('span');
        badge.className = 'manager-select-option-badge';
        badge.textContent = badgeText;
        var badgeKey = option.dataset.managerOptionBadgeKey || '';
        if (badgeKey && badgeKey !== 'bdaadm') {
          badge.classList.add('is-user-badge');
          badge.style.setProperty('--manager-select-badge-hue', String(badgeHue(badgeKey)));
        } else {
          badge.classList.add('is-default-badge');
        }
        row.setAttribute('aria-label', optionLabel(option));
        row.append(label, badge);
      } else {
        row.textContent = optionLabel(option);
      }
      if (optionDisabled(option) || (group && group.disabled)) {
        row.classList.add('is-disabled');
        row.setAttribute('aria-disabled', 'true');
      }
      if (index === select.selectedIndex) row.classList.add('is-selected');
      (groupNode || optionList).appendChild(row);
      count++;
    });

    if (!count) {
      var empty = document.createElement('div');
      empty.className = 'manager-select-empty';
      empty.textContent = active.query ? '没有匹配项' : '暂无可选项';
      optionList.appendChild(empty);
    }
    var selected = select.selectedIndex >= 0 ? rowFor(select.selectedIndex) : null;
    if (selected) setActive(select.selectedIndex, false);
    positionMenu();
  }

  function menuWidth(select, rect) {
    var context = document.createElement('canvas').getContext('2d');
    var style = window.getComputedStyle(select);
    if (context) context.font = style.font;
    var longest = 0;
    Array.from(select.options).forEach(function (option) {
      if (context) longest = Math.max(longest, context.measureText(optionLabel(option)).width);
    });
    return Math.min(Math.max(rect.width, Math.min(520, longest + 58)), Math.max(160, window.innerWidth - 16));
  }

  function positionMenu() {
    if (!active || menu.hidden) return;
    var rect = active.select.getBoundingClientRect();
    if (!rect.width || !rect.height || !active.select.isConnected) { closeMenu(); return; }
    var viewportHeight = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    var viewportWidth = window.visualViewport ? window.visualViewport.width : window.innerWidth;
    var below = Math.max(0, viewportHeight - rect.bottom - 8);
    var above = Math.max(0, rect.top - 8);
    var openAbove = below < Math.min(180, menu.scrollHeight) && above > below;
    var room = openAbove ? above : below;
    if (room < 72 && Math.max(above, below) > room) {
      openAbove = above > below;
      room = Math.max(above, below);
    }
    var width = Math.min(menuWidth(active.select, rect), viewportWidth - 16);
    var left = Math.max(8, Math.min(rect.left, viewportWidth - width - 8));
    var maxHeight = Math.max(72, Math.min(288, room));
    menu.style.left = left + 'px';
    menu.style.width = width + 'px';
    menu.style.maxHeight = maxHeight + 'px';
    menu.style.top = (openAbove ? Math.max(8, rect.top - Math.min(menu.scrollHeight, maxHeight) - 5) : rect.bottom + 5) + 'px';
  }

  function closeMenu() {
    if (!active) return;
    if (optionObserver) optionObserver.disconnect();
    optionObserver = null;
    active.select.classList.remove('manager-select-open');
    restoreAria(active.select, active.aria);
    active = null;
    if (positionFrame) window.cancelAnimationFrame(positionFrame);
    positionFrame = 0;
    var finishClose = function () {
      if (typeof menu.hidePopover === 'function' && menu.matches(':popover-open')) menu.hidePopover();
      menu.removeAttribute('popover');
      menu.hidden = true;
      optionList.replaceChildren();
      if (menu.parentNode !== document.body) document.body.appendChild(menu);
    };
    if (window.closeManagerDropdown) window.closeManagerDropdown(menu, finishClose);
    else finishClose();
  }

  function openMenu(select, step) {
    if (!isSupported(select)) return;
    if (active && active.select === select) {
      if (step) moveActive(step);
      return;
    }
    hideTooltip();
    closeMenu();
    if (window.cancelManagerDropdownClose) window.cancelManagerDropdownClose(menu);
    if (typeof menu.hidePopover === 'function' && menu.matches(':popover-open')) menu.hidePopover();
    menu.removeAttribute('popover');
    syncTitle(select);
    active = { select: select, index: select.selectedIndex, aria: saveAria(select), query: '' };
    menu.id = 'manager-select-popover-' + (++nextMenuId);
    menuColors();
    var selectRoot = select.closest('[data-manager-select-root]');
    if (selectRoot) selectRoot.dataset.theme = shell.dataset.theme || 'ocean';
    menu.hidden = false;
    menu.removeAttribute('aria-hidden');
    var dialog = select.closest('[data-manager-select-dialog]:is(dialog[open], :popover-open)');
    var host = dialog || document.body;
    if (menu.parentNode !== host) host.appendChild(menu);
    if ((dialog || select.closest('#abao-memory-panel')) && typeof menu.showPopover === 'function') {
      menu.setAttribute('popover', 'manual');
      menu.showPopover();
    }
    select.classList.add('manager-select-open');
    select.setAttribute('aria-haspopup', 'listbox');
    select.setAttribute('aria-expanded', 'true');
    optionList.id = menu.id + '-options';
    select.setAttribute('aria-controls', optionList.id);
    renderOptions();
    select.focus({ preventScroll: true });
    if (!search.hidden) search.focus({ preventScroll: true });
    if (optionObserver) optionObserver.disconnect();
    optionObserver = new MutationObserver(renderOptions);
    optionObserver.observe(select, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['disabled', 'hidden', 'label', 'selected'] });
    if (step) moveActive(step);
  }

  function chooseOption(index) {
    if (!active) return;
    var select = active.select;
    var option = select.options[index];
    if (!option || optionDisabled(option)) return;
    var changed = select.selectedIndex !== index;
    select.selectedIndex = index;
    syncTitle(select);
    closeMenu();
    if (changed) {
      select.dispatchEvent(new Event('input', { bubbles: true }));
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }
    select.focus({ preventScroll: true });
  }

  function onPointerDown(event) {
    var select = selectElement(event.target);
    if (select && isSupported(select) && event.button === 0) {
      event.preventDefault();
      pointerSelect = select;
      pointerClickTime = Date.now();
      if (active && active.select === select) {
        closeMenu();
        select.focus({ preventScroll: true });
      } else openMenu(select, 0);
      return;
    }
    if (active && !menu.contains(event.target)) closeMenu();
    if (menu.contains(event.target)) {
      event.stopPropagation();
      if (event.pointerType !== 'touch' && !search.contains(event.target)) event.preventDefault();
    }
  }

  function onKeyDown(event) {
    var select = selectElement(event.target);
    if (!select || !isSupported(select)) {
      if (active && event.key === 'Escape') {
        var menuSelect = menu.contains(event.target) ? active.select : null;
        if (menuSelect) event.preventDefault();
        closeMenu();
        if (menuSelect) menuSelect.focus({ preventScroll: true });
      }
      return;
    }
    if (event.key === 'Tab') { closeMenu(); return; }
    if (event.key === 'Escape') {
      if (active) { event.preventDefault(); closeMenu(); }
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!active || active.select !== select) openMenu(select, event.key === 'ArrowDown' ? 1 : -1);
      else moveActive(event.key === 'ArrowDown' ? 1 : -1);
      return;
    }
    if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      if (!active || active.select !== select) openMenu(select, 0);
      var choices = availableIndices();
      if (choices.length) setActive(event.key === 'Home' ? choices[0] : choices[choices.length - 1], true);
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      if (!active || active.select !== select) openMenu(select, 0);
      else chooseOption(active.index);
      return;
    }
    if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      typeaheadText += event.key.toLocaleLowerCase();
      window.clearTimeout(typeaheadTimer);
      typeaheadTimer = window.setTimeout(function () { typeaheadText = ''; }, 700);
      var match = Array.from(select.options).findIndex(function (option) {
        return !optionDisabled(option) && optionLabel(option).toLocaleLowerCase().indexOf(typeaheadText) === 0;
      });
      if (match >= 0) {
        event.preventDefault();
        if (!active || active.select !== select) openMenu(select, 0);
        setActive(match, true);
      }
    }
  }

  document.addEventListener('abao-memory-closing', function (event) {
    if (active && event.target.contains(active.select)) closeMenu();
  });
  document.addEventListener('close', function (event) {
    if (active && event.target.matches('dialog[data-manager-select-dialog]') && event.target.contains(active.select)) closeMenu();
  }, true);
  document.addEventListener('beforetoggle', function (event) {
    if (active && event.newState === 'closed' && event.target.matches('[data-manager-select-dialog]') && event.target.contains(active.select)) closeMenu();
  }, true);
  document.addEventListener('pointerdown', onPointerDown, true);
  document.addEventListener('mousedown', function (event) {
    if ('PointerEvent' in window) return;
    onPointerDown(event);
  }, true);
  document.addEventListener('click', function (event) {
    var select = selectElement(event.target);
    if (!select || !isSupported(select)) return;
    event.preventDefault();
    if (pointerSelect === select && Date.now() - pointerClickTime < 1000) {
      pointerSelect = null;
      return;
    }
    if (active && active.select === select) {
      closeMenu();
      select.focus({ preventScroll: true });
    } else openMenu(select, 0);
  }, true);
  document.addEventListener('keydown', onKeyDown, true);
  document.addEventListener('change', function (event) {
    if (event.target && event.target.matches && event.target.matches(selectSelector)) syncTitle(event.target);
  }, true);
  document.addEventListener('pointerover', function (event) {
    var target = event.target.closest && event.target.closest('#shell [data-manager-tooltip-text], #shell #dataDistributionTbName');
    if (target) queueTooltip(target);
  }, true);
  document.addEventListener('pointerout', function (event) {
    if (!tooltipTarget || !(event.target === tooltipTarget || tooltipTarget.contains(event.target))) return;
    if (!event.relatedTarget || !tooltipTarget.contains(event.relatedTarget)) hideTooltip();
  }, true);
  document.addEventListener('focusin', function (event) {
    if (event.target && event.target.matches && event.target.matches('#shell [data-manager-tooltip-text], #shell #dataDistributionTbName')) queueTooltip(event.target);
    if (active && event.target !== active.select && !menu.contains(event.target)) closeMenu();
  }, true);
  document.addEventListener('focusout', function (event) {
    if (tooltipTarget && event.target === tooltipTarget) hideTooltip();
  }, true);
  document.addEventListener('reset', function (event) {
    window.setTimeout(function () {
      if (event.target && event.target.querySelectorAll) event.target.querySelectorAll(selectSelector).forEach(syncTitle);
    }, 0);
  }, true);
  document.addEventListener('scroll', function () {
    if (active && !positionFrame) positionFrame = window.requestAnimationFrame(function () { positionFrame = 0; positionMenu(); });
    if (tooltipTarget && !tooltip.hidden) positionTooltip(tooltipTarget);
  }, true);
  window.addEventListener('resize', function () {
    if (active) positionMenu();
    if (tooltipTarget && !tooltip.hidden) positionTooltip(tooltipTarget);
  });

  themeNativeTitles(shell);
  var titleObserver = new MutationObserver(function (records) {
    records.forEach(function (record) {
      if (record.type === 'attributes') themeNativeTitle(record.target);
      else record.addedNodes.forEach(themeNativeTitles);
    });
  });
  titleObserver.observe(shell, { childList: true, subtree: true, attributes: true, attributeFilter: ['title'] });

  menu.addEventListener('pointerdown', function (event) {
    event.stopPropagation();
    if (event.pointerType !== 'touch' && !search.contains(event.target)) event.preventDefault();
  });
  search.addEventListener('input', function () {
    if (!active) return;
    active.query = search.value.trim();
    active.index = -1;
    renderOptions();
    var choices = availableIndices();
    if (choices.length) setActive(choices[0], false);
  });
  search.addEventListener('keydown', function (event) {
    if (!active) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      moveActive(event.key === 'ArrowDown' ? 1 : -1);
    } else if (event.key === 'Enter' && active.index >= 0) {
      event.preventDefault();
      chooseOption(active.index);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      closeMenu();
    }
  });
  menu.addEventListener('mousemove', function (event) {
    var row = event.target.closest('.manager-select-option');
    if (row && row.getAttribute('aria-disabled') !== 'true') setActive(Number(row.dataset.optionIndex), false);
  });
  menu.addEventListener('click', function (event) {
    var row = event.target.closest('.manager-select-option');
    if (row && row.getAttribute('aria-disabled') !== 'true') chooseOption(Number(row.dataset.optionIndex));
  });
})();
