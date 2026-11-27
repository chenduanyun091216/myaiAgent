(() => {
    'use strict';

    const pages = {
        manager: [
            '.auth-card', '.panel', '.hero-card', '.stat-card', '.quick-card', '.tool-card',
            '.app-config-card', '.data-card', '.template-card', '.add-template-card',
            '.template-editor-card', '.modal-card', '.theme-card', '.layout-card',
            '.dashboard-v2-hero', '.dashboard-v2-kpi', '.dashboard-v2-shortcuts', '.dashboard-v2-shortcut',
            '.knowledge-search-card', '.knowledge-leaders-card', '.knowledge-hot-card',
            '.knowledge-chart-card', '.knowledge-stat-card', '.knowledge-item', '.knowledge-dialog-panel',
            '.agent-studio-panel', '.agent-studio-api-card', '.agent-studio-agent-card',
            '.agent-studio-tool-card', '.agent-studio-trace-card', '.agent-studio-bridge-install-card',
            '.scheduler-overview-card', '.scheduler-stat', '.scheduler-tasks-card', '.scheduler-runs-card',
            '.vector-action-card', '.vector-imported-files', '.vector-documents-panel', '.file-manager-panel',
            '.dbw-connection-card', '.dbw-metadata-card', '.runtime-logs-panel',
            '.workflow-node-card', '.workflow-api-card', '.announcement-surface', '.manager-file-preview',
            '.favorite-card', '.favorites-add-card', '.manager-role-card',
            '.wichat-file-card', '.wichat-pending-card', '.wichat-preset-card', '.wichat-user-card',
            '.wichat-file-preview-panel', '.api-swagger-panel', '.api-custom-panel'
        ],
        chat: ['.shell', '.settings-card'],
        sql: ['.search-card', '.result-card', '.loading-card', '.error-card', '.modal-content']
    };
    const selector = pages[document.currentScript.dataset.g2Page]?.join(',');
    if (!selector || !window.CSS?.supports('border-shape', 'path("M0 0H1V1Z")') || !window.ResizeObserver) return;

    function resolveRadius(value, size) {
        if (value.endsWith('px')) return parseFloat(value);
        if (value.endsWith('%')) return parseFloat(value) * size / 100;
        return NaN;
    }

    function g2Path(width, height, radii, inset) {
        // A single border-shape path strokes on both sides of the path.
        // Keep the outer half inside the border box, even at a scroll clip.
        width -= 2 * inset;
        height -= 2 * inset;
        radii = radii.map(([x, y]) => [Math.max(0, x - inset), Math.max(0, y - inset)]);
        // CSS scales all radii together when two adjacent corners would overlap.
        const [tl, tr, br, bl] = radii;
        const scale = Math.min(1, width / (tl[0] + tr[0]), width / (bl[0] + br[0]),
            height / (tl[1] + bl[1]), height / (tr[1] + br[1]));
        const point = (x, y) => `${(x + inset).toFixed(4)} ${(y + inset).toFixed(4)}`;
        const corners = [
            [tr, (x, y) => point(width + x, y), false],
            [br, (x, y) => point(width - y, height + x), true],
            [bl, (x, y) => point(-x, height - y), false],
            [tl, (x, y) => point(y, -x), true]
        ];
        const segments = corners.map(([[rx, ry], at, vertical]) => {
            if (!rx || !ry) return 'L' + at(0, 0);
            const along = (vertical ? ry : rx) * scale;
            const across = (vertical ? rx : ry) * scale;
            // Match the floating shell profile. Collinear handles give zero
            // curvature at the straight edge; the mirrored halves meet at G2.
            return 'L' + at(-along, 0)
                + 'C' + at(-.76 * along, 0) + ' ' + at(-.42 * along, 0) + ' ' + at(-.21 * along, .21 * across)
                + 'S' + at(0, .76 * across) + ' ' + at(0, across);
        });
        return `path("M${point(tl[0] && tl[1] ? tl[0] * scale : 0, 0)}${segments.join('')}Z")`;
    }

    const observed = new Map();
    const nearby = new Set();
    const pending = new Set();
    const scanRoots = new Set();
    let scan = null;
    let prune = null;
    let pruneRequested = false;
    let frame = 0;

    function update() {
        pruneDetached(performance.now() + 2);
        flushScans(performance.now() + 2);
        const changes = [];
        const shapes = new Map();
        const deadline = performance.now() + 4;
        let count = 0;
        for (const card of pending) {
            if (count && (count === 64 || performance.now() >= deadline)) break;
            count++;
            pending.delete(card);
            if (!card.isConnected || !card.matches(selector)) {
                observed.delete(card);
                nearby.delete(card);
                resize.unobserve(card);
                intersection?.unobserve(card);
                changes.push([card, '']);
                continue;
            }
            if (intersection && !nearby.has(card)) continue;
            if (!card.offsetWidth || !card.offsetHeight) {
                observed.set(card, null);
                continue;
            }
            const style = getComputedStyle(card);
            let width = parseFloat(style.width);
            let height = parseFloat(style.height);
            if (style.boxSizing !== 'border-box') {
                width += parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
                    + parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
                height += parseFloat(style.paddingTop) + parseFloat(style.paddingBottom)
                    + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
            }
            const values = [style.borderTopLeftRadius, style.borderTopRightRadius,
                style.borderBottomRightRadius, style.borderBottomLeftRadius];
            const inset = (parseFloat(style.borderTopWidth) || 0) / 2;
            const key = `${width}:${height}:${inset}:${values.join(':')}`;
            if (observed.get(card) === key) continue;
            observed.set(card, key);
            if (shapes.has(key)) {
                const shape = shapes.get(key);
                if (card.style.getPropertyValue('border-shape') !== shape) changes.push([card, shape]);
                continue;
            }
            const radii = values.map(value => {
                const [horizontal, vertical = horizontal] = value.split(' ');
                const x = resolveRadius(horizontal, width);
                const y = resolveRadius(vertical, height);
                return x === 0 || y === 0 ? [0, 0] : [x, y];
            });
            const supported = Number.isFinite(width) && Number.isFinite(height)
                && width > 2 * inset && height > 2 * inset
                && radii.every(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
            const shape = supported && radii.some(([x, y]) => x && y) ? g2Path(width, height, radii, inset) : '';
            shapes.set(key, shape);
            if (card.style.getPropertyValue('border-shape') !== shape) changes.push([card, shape]);
        }
        for (const [card, shape] of changes) {
            card.style.setProperty('border-shape', shape);
            card.toggleAttribute('data-g2-card', Boolean(shape));
        }
        frame = 0;
        if (pending.size || scanRoots.size || scan || prune || pruneRequested) queueFrame();
    }

    function queueFrame() {
        if (!frame) frame = requestAnimationFrame(update);
    }

    function schedule(card) {
        pending.add(card);
        queueFrame();
    }

    const resize = new ResizeObserver(entries => {
        for (const { target } of entries) schedule(target);
    });
    const intersection = window.IntersectionObserver ? new IntersectionObserver(entries => {
        for (const {target, isIntersecting} of entries) {
            if (!observed.has(target)) continue;
            if (isIntersecting) {
                nearby.add(target);
                resize.observe(target, { box: 'border-box' });
                schedule(target);
            } else {
                nearby.delete(target);
                resize.unobserve(target);
            }
        }
    }, {rootMargin: '160px'}) : null;

    function register(card) {
        if (!observed.has(card)) {
            observed.set(card, null);
            if (intersection) intersection.observe(card);
            else resize.observe(card, { box: 'border-box' });
        }
        if (!intersection || nearby.has(card)) schedule(card);
    }

    function queueScan(node) {
        if (node.nodeType !== Node.ELEMENT_NODE || !node.isConnected) return;
        scanRoots.add(node);
        queueFrame();
    }

    function pruneDetached(deadline) {
        while ((prune || pruneRequested) && performance.now() < deadline) {
            if (!prune) {
                pruneRequested = false;
                prune = observed.keys();
            }
            const next = prune.next();
            if (next.done) prune = null;
            else if (!next.value.isConnected) schedule(next.value);
        }
    }

    function flushScans(deadline) {
        // Traverse incrementally so a large inserted or removed subtree does
        // not force a full selector scan inside the mutation callback.
        while ((scan || scanRoots.size) && performance.now() < deadline) {
            let node;
            if (scan) {
                node = scan.nextNode();
                if (!node) { scan = null; continue; }
            } else {
                node = scanRoots.values().next().value;
                scanRoots.delete(node);
                if (!node.isConnected) continue;
                let ancestor = node.parentElement;
                while (ancestor && !scanRoots.has(ancestor)) ancestor = ancestor.parentElement;
                if (ancestor) continue;
                scan = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT);
            }
            if (node.isConnected && node.matches(selector)) register(node);
            else if (observed.has(node)) schedule(node);
        }
    }

    function refresh() {
        for (const card of intersection ? nearby : observed.keys()) schedule(card);
    }

    const mutations = new MutationObserver(records => {
        for (const record of records) {
            if (record.type === 'childList') {
                record.addedNodes.forEach(queueScan);
                if (Array.from(record.removedNodes).some(node => node.nodeType === Node.ELEMENT_NODE)) {
                    pruneRequested = true;
                    queueFrame();
                }
            } else if (record.target === document.documentElement || record.target === document.body || record.target.id === 'shell') {
                refresh();
            } else if (record.target.matches(selector)) {
                register(record.target);
            } else if (observed.has(record.target)) {
                schedule(record.target);
            }
        }
    });

    document.querySelectorAll(selector).forEach(register);
    mutations.observe(document.documentElement, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ['class', 'data-theme', 'data-layout', 'data-auth-theme']
    });
    window.addEventListener('resize', refresh, { passive: true });
    window.addEventListener('load', refresh, { once: true });
})();
