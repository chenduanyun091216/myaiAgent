let dashboardV2UsageResizeObserver;
let dashboardV2UsageDrawGeneration = 0;

function managerUsageBubblePosition(wrapRect, svgRect, x, y, width, height) {
    if (!(wrapRect.width > 0 && svgRect.width > 0 && svgRect.height > 0)) return null;
    return {
        left: svgRect.left - wrapRect.left + x / width * svgRect.width,
        top: svgRect.top - wrapRect.top + y / height * svgRect.height,
    };
}

function formatDashboardV2Number(value) {
    return Math.max(0, Number(value) || 0).toLocaleString('zh-CN');
}

function animateDashboardV2Metric(value, render, duration = 3000, delay = 0) {
    const generation = window.dashboardV2AnimationGeneration || 0;
    const total = Math.max(0, Number(value) || 0);
    if (!total || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        render(total);
        return;
    }
    // One shared frame loop for every KPI, task counter and pie callout. Starting
    // a requestAnimationFrame loop per metric made the first dashboard paint
    // compete with a dozen independent loops while the usage curve was drawing.
    const state = window.__dashboardV2MetricAnimation || (window.__dashboardV2MetricAnimation = {jobs: new Set(), frame: 0, tick: null});
    if (!state.tick) {
        state.tick = now => {
            state.frame = 0;
            for (const job of [...state.jobs]) {
                if (job.generation !== (window.dashboardV2AnimationGeneration || 0)) {
                    state.jobs.delete(job);
                    continue;
                }
                const progress = Math.min(1, (now - job.start) / job.duration);
                const eased = 1 - (1 - progress) ** 3;
                const next = progress < 1 ? Math.round(job.total * eased) : job.total;
                if (next !== job.last) {
                    job.last = next;
                    job.render(next);
                }
                if (progress >= 1) state.jobs.delete(job);
            }
            if (state.jobs.size) state.frame = requestAnimationFrame(state.tick);
        };
    }
    const job = {generation, total, duration, render, start: 0, last: -1};
    render(0);
    const begin = () => {
        if (generation !== (window.dashboardV2AnimationGeneration || 0)) return;
        job.start = performance.now();
        state.jobs.add(job);
        if (!state.frame) state.frame = requestAnimationFrame(state.tick);
    };
    if (delay > 0) window.setTimeout(begin, delay);
    else begin();
}

function animateDashboardV2Counts(entries) {
    const counts = entries.map(([id, value]) => [$(id), Math.max(0, Number(value) || 0)]);
    const maximum = Math.max(0, ...counts.map(([, value]) => value));
    const duration = 3000;
    animateDashboardV2Metric(maximum, current => {
        counts.forEach(([target, value]) => {
            target.textContent = formatDashboardV2Number(maximum ? Math.round(value * current / maximum) : 0);
        });
    }, duration);
}

function formatDashboardV2Tokens(value) {
    const tokens = Math.max(0, Number(value) || 0);
    if (tokens >= 100000000) return `${(tokens / 100000000).toFixed(2)}亿`;
    if (tokens >= 10000000) return `${(tokens / 10000000).toFixed(2)}千万`;
    if (tokens >= 10000) return `${(tokens / 10000).toFixed(2)}万`;
    if (tokens >= 1000) return `${(tokens / 1000).toFixed(2)}千`;
    return formatDashboardV2Number(tokens);
}

function renderDashboardV2TokenMetric(target, value) {
    const formatted = formatDashboardV2Tokens(value);
    const match = formatted.match(/^(.+?)(千万|亿|万|千)$/);
    target.replaceChildren(document.createTextNode(match ? match[1] : formatted));
    if (match) {
        const unit = document.createElement('small');
        unit.textContent = match[2];
        target.append(unit);
    }
}

function renderDashboardV2TokenKpi(value) {
    renderDashboardV2TokenMetric($('dashboardV2Tokens'), value);
}

function formatDashboardV2Bytes(value) {
    const bytes = Math.max(0, Number(value) || 0);
    if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
    if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${formatDashboardV2Number(bytes)} B`;
}

function renderDashboardV2Tasks(summary = {}) {
    const failed = Math.max(0, Number(summary.failed) || 0);
    const total = Math.max(0, Number(summary.total) || 0);
    animateDashboardV2Counts([['dashboardV2TaskFailed', failed], ['dashboardV2TaskTotal', total]]);
    $('dashboardV2TaskSummaryFailed').textContent = formatDashboardV2Number(failed);
    $('dashboardV2TaskSummaryTotal').textContent = formatDashboardV2Number(total);

    const rows = [...document.querySelectorAll('#view-dashboard-v2 .dashboard-v2-task-row')];
    const taskTotals = rows.map(row => Math.max(0, Number(summary.by_type?.[row.dataset.taskKind]?.total) || 0));
    const maxTaskTotal = Math.max(1, ...taskTotals);
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const taskRowInterval = rows.length ? 3000 / rows.length : 0;
    rows.forEach((row, index) => {
        row.classList.remove('dashboard-v2-task-row-enter');
        if (!reduceMotion) {
            row.style.setProperty('--dashboard-v2-task-row-delay', `${index * taskRowInterval}ms`);
            row.style.setProperty('--dashboard-v2-task-row-duration', `${taskRowInterval}ms`);
            void row.offsetWidth;
            row.classList.add('dashboard-v2-task-row-enter');
        }
        const item = summary.by_type?.[row.dataset.taskKind] || {};
        const itemFailed = Math.max(0, Number(item.failed) || 0);
        const itemTotal = Math.max(0, Number(item.total) || 0);
        row.querySelector('strong b').textContent = formatDashboardV2Number(itemFailed);
        row.querySelector('strong span').textContent = formatDashboardV2Number(itemTotal);
        const visibleFailed = Math.min(itemFailed, itemTotal);
        row.querySelector('.dashboard-v2-task-count').style.width = `${(itemTotal - visibleFailed) / maxTaskTotal * 100}%`;
        row.querySelector('.dashboard-v2-task-failed').style.width = `${visibleFailed / maxTaskTotal * 100}%`;
        row.querySelector('.dashboard-v2-task-track').setAttribute('aria-label', `${row.querySelector('.dashboard-v2-task-heading > span').textContent}：${formatDashboardV2Number(itemTotal)}项，失败${formatDashboardV2Number(itemFailed)}项`);
    });
}

function renderDashboardV2Collections(collections = []) {
    const list = $('dashboardV2CollectionList');
    const documents = collections.reduce((sum, item) => sum + Math.max(0, Number(item.document_count) || 0), 0);
    animateDashboardV2Counts([['dashboardV2Collections', collections.length], ['dashboardV2Documents', documents]]);
    $('dashboardV2CollectionCount').textContent = formatDashboardV2Number(collections.length);
    list.replaceChildren();

    if (!collections.length) {
        const empty = document.createElement('p');
        empty.className = 'dashboard-v2-empty';
        empty.textContent = '暂无向量集合';
        list.append(empty);
        return;
    }

    const sorted = collections.map(item => ({
        name: String(item.name || '未命名集合'),
        description: String(item.description || ''),
        count: Math.max(0, Number(item.document_count) || 0),
    })).sort((left, right) => right.count - left.count);
    const visible = sorted.length > 6
        ? [...sorted.slice(0, 5), { name: 'others', count: sorted.slice(5).reduce((sum, item) => sum + item.count, 0) }]
        : sorted;
    const svgNamespace = 'http://www.w3.org/2000/svg';
    const chart = document.createElementNS(svgNamespace, 'svg');
    chart.setAttribute('class', 'dashboard-v2-pie');
    chart.setAttribute('viewBox', '-64 -14 228 128');
    chart.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    chart.setAttribute('role', 'img');
    chart.setAttribute('aria-label', `知识库文档分布，共${formatDashboardV2Number(documents)}篇文档`);

    const circumference = 2 * Math.PI * 44;
    const track = document.createElementNS(svgNamespace, 'circle');
    track.setAttribute('class', 'dashboard-v2-pie-track');
    track.setAttribute('cx', '50');
    track.setAttribute('cy', '50');
    track.setAttribute('r', '44');
    chart.append(track);

    const detailCard = document.createElement('div');
    detailCard.className = 'dashboard-v2-pie-detail';
    detailCard.hidden = true;
    const slices = documents
        ? visible.map((item, index) => ({ item, index })).filter(({ item }) => item.count > 0)
        : [{ item: { name: '暂无文档', count: 0 }, index: 0 }];
    const rotation = -90;
    let offset = 0;
    const callouts = [];
    const animatedCallouts = [];
    slices.forEach(({ item, index }, rank) => {
        const length = documents ? item.count / documents * circumference : circumference;
        const segment = Math.max(0, length - (slices.length > 1 ? 0.6 : 0));
        const middleAngle = (offset + length / 2) / circumference * Math.PI * 2 + rotation * Math.PI / 180;
        const explode = rank < 3 ? 0.8 - rank * 0.2 : 0;
        const shiftX = Math.cos(middleAngle) * explode;
        const shiftY = Math.sin(middleAngle) * explode;
        const slice = document.createElementNS(svgNamespace, 'circle');
        slice.setAttribute('class', 'dashboard-v2-pie-slice');
        slice.dataset.collectionIndex = String(index);
        slice.setAttribute('cx', '50');
        slice.setAttribute('cy', '50');
        slice.setAttribute('r', '44');
        slice.setAttribute('stroke', `var(--dashboard-v2-chart-${index % 6 + 1})`);
        slice.setAttribute('stroke-dasharray', `${segment} ${circumference - segment}`);
        slice.setAttribute('stroke-dashoffset', String(-offset));
        slice.setAttribute('transform', `translate(${shiftX} ${shiftY}) rotate(${rotation} 50 50)`);
        const percent = documents ? Math.round(item.count / documents * 100) : 0;
        slice.setAttribute('aria-label', `${item.name}，${formatDashboardV2Number(item.count)}篇文档，占比${percent}%`);
        const showDetail = event => {
            detailCard.replaceChildren();
            const detailName = document.createElement('strong');
            detailName.textContent = item.name;
            const detailValues = document.createElement('span');
            detailValues.textContent = `${formatDashboardV2Number(item.count)}篇文档 · ${percent}%`;
            detailCard.append(detailName, detailValues);
            if (item.description) {
                const detailDescription = document.createElement('small');
                detailDescription.textContent = item.description;
                detailCard.append(detailDescription);
            }
            detailCard.hidden = false;
            const bounds = list.getBoundingClientRect();
            const cardBounds = detailCard.getBoundingClientRect();
            const pointerX = event.clientX || bounds.left + 8;
            const pointerY = event.clientY || bounds.top + 8;
            detailCard.style.left = `${Math.max(8, Math.min(pointerX - bounds.left + 12, bounds.width - cardBounds.width - 8))}px`;
            detailCard.style.top = `${Math.max(8, Math.min(pointerY - bounds.top + 12, bounds.height - cardBounds.height - 8))}px`;
        };
        slice.addEventListener('pointerenter', showDetail);
        slice.addEventListener('pointermove', showDetail);
        slice.addEventListener('pointerleave', () => { detailCard.hidden = true; });
        chart.append(slice);
        if (documents && rank < 6) {
            callouts.push({
                item,
                index,
                percent,
                middleAngle,
                shiftX,
                shiftY,
                side: Math.cos(middleAngle) >= 0 ? 1 : -1,
                startX: 50 + Math.cos(middleAngle) * 50 + shiftX,
                startY: 50 + Math.sin(middleAngle) * 50 + shiftY,
            });
        }
        offset += length;
    });

    [-1, 1].forEach(side => {
        const sideCallouts = callouts.filter(item => item.side === side).sort((left, right) => left.startY - right.startY);
        let previousY = -14;
        sideCallouts.forEach(callout => {
            callout.labelY = Math.max(8, Math.min(96, callout.startY), previousY + 22);
            previousY = callout.labelY;
        });
        if (sideCallouts.length) {
            sideCallouts.at(-1).labelY = Math.min(96, sideCallouts.at(-1).labelY);
            for (let index = sideCallouts.length - 2; index >= 0; index -= 1) {
                sideCallouts[index].labelY = Math.min(sideCallouts[index].labelY, sideCallouts[index + 1].labelY - 22);
            }
        }
        sideCallouts.forEach(({ item, index, percent, startX, startY, labelY }) => {
            const endX = side < 0 ? -7 - 24 * Math.max(0, 1 - Math.abs(labelY - 50) / 50) : 107;
            const line = document.createElementNS(svgNamespace, 'polyline');
            line.setAttribute('class', 'dashboard-v2-pie-leader');
            line.setAttribute('stroke', `var(--dashboard-v2-chart-${index % 6 + 1})`);
            line.setAttribute('points', `${startX},${startY} ${side < 0 ? endX + 4 : 104},${labelY} ${endX},${labelY}`);
            chart.append(line);
            const label = document.createElementNS(svgNamespace, 'text');
            label.setAttribute('class', 'dashboard-v2-pie-callout');
            label.setAttribute('x', String(side < 0 ? endX + 1 : endX - 1));
            label.setAttribute('y', String(labelY - 1));
            label.setAttribute('text-anchor', side < 0 ? 'end' : 'start');
            label.setAttribute('fill', `var(--dashboard-v2-chart-${index % 6 + 1})`);
            const name = document.createElementNS(svgNamespace, 'tspan');
            name.setAttribute('x', label.getAttribute('x'));
            name.setAttribute('dy', '-11');
            name.textContent = item.name;
            const value = document.createElementNS(svgNamespace, 'tspan');
            value.setAttribute('x', label.getAttribute('x'));
            value.setAttribute('dy', '12');
            value.setAttribute('class', 'dashboard-v2-pie-callout-value');
            value.textContent = '0% · 0';
            label.append(name, value);
            chart.append(label);
            animatedCallouts.push({ count: item.count, index, percent, line, label, value });
        });
    });
    const calloutInterval = animatedCallouts.length ? 3000 / animatedCallouts.length : 0;
    animatedCallouts.sort((left, right) => right.count - left.count || left.index - right.index)
        .forEach(({ count, line, label, percent, value }, rank) => {
            const delay = rank * calloutInterval;
            const duration = 3000 - delay;
            line.style.setProperty('--dashboard-v2-callout-delay', `${delay}ms`);
            label.style.setProperty('--dashboard-v2-callout-delay', `${delay}ms`);
            line.style.setProperty('--dashboard-v2-callout-duration', `${calloutInterval}ms`);
            label.style.setProperty('--dashboard-v2-callout-duration', `${calloutInterval}ms`);
            animateDashboardV2Metric(count, current => {
                const currentPercent = count ? Math.round(current / count * percent) : 0;
                value.textContent = `${currentPercent}% · ${formatDashboardV2Number(current)}`;
            }, duration, delay);
        });

    const centerCount = document.createElementNS(svgNamespace, 'text');
    centerCount.setAttribute('class', 'dashboard-v2-pie-total');
    centerCount.setAttribute('x', '50');
    centerCount.setAttribute('y', '48');
    centerCount.textContent = '0';
    animateDashboardV2Metric(documents, current => {
        centerCount.textContent = formatDashboardV2Number(current);
    }, 3000);
    const centerLabel = document.createElementNS(svgNamespace, 'text');
    centerLabel.setAttribute('class', 'dashboard-v2-pie-caption');
    centerLabel.setAttribute('x', '50');
    centerLabel.setAttribute('y', '59');
    centerLabel.textContent = '篇文档';
    chart.append(centerCount, centerLabel);

    const legend = document.createElement('div');
    legend.className = 'dashboard-v2-collection-legend';
    visible.forEach((item, index) => {
        const row = document.createElement('div');
        row.className = 'dashboard-v2-collection-item';
        if (item.count > 0) {
            row.addEventListener('pointerenter', () => {
                chart.querySelector(`.dashboard-v2-pie-slice[data-collection-index="${index}"]`)?.classList.add('is-hovered');
            });
            row.addEventListener('pointerleave', () => {
                chart.querySelector(`.dashboard-v2-pie-slice[data-collection-index="${index}"]`)?.classList.remove('is-hovered');
            });
        }
        const swatch = document.createElement('i');
        swatch.className = 'dashboard-v2-collection-swatch';
        swatch.style.backgroundColor = `var(--dashboard-v2-chart-${index % 6 + 1})`;
        const name = document.createElement('span');
        name.className = 'dashboard-v2-collection-name';
        name.textContent = item.name;
        const count = document.createElement('span');
        count.className = 'dashboard-v2-collection-count';
        const percent = documents ? Math.round(item.count / documents * 100) : 0;
        const amount = document.createElement('strong');
        amount.textContent = formatDashboardV2Number(item.count);
        const share = document.createElement('span');
        share.className = 'dashboard-v2-collection-share';
        share.textContent = `${percent}%`;
        count.append(amount);
        row.append(swatch, name, count, share);
        legend.append(row);
    });
    list.append(chart, legend, detailCard);
}

function dashboardV2BubbleIndices(values = []) {
    const maximumIndex = values.reduce((best, value, index) => value > values[best] ? index : best, 0);
    const indices = values.map((_, index) => index)
        .sort((left, right) => values[right] - values[left] || left - right)
        .slice(0, 3)
        .sort((left, right) => left - right);
    return { indices, maximumIndex };
}

function dashboardV2CurveSegments(points, values = [], totalDuration = 3.5) {
    const hasValues = values.length === points.length && values.length > 0;
    const minimumValue = hasValues ? Math.min(...values) : 0;
    const valueRange = hasValues ? Math.max(...values) - minimumValue : 0;
    const segments = points.slice(1).map((point, index) => {
        const current = points[index];
        const middleX = (current[0] + point[0]) / 2;
        const segmentValue = hasValues ? (values[index] + values[index + 1]) / 2 : 0;
        const valueRatio = valueRange > 0 ? (segmentValue - minimumValue) / valueRange : 0.5;
        const strokeWidth = 1 + Math.min(1, Math.max(0, valueRatio)) * 2;

        const controls = [[middleX, current[1]], [middleX, point[1]]];
        let length = 0;
        let previous = current;
        for (let step = 1; step <= 12; step += 1) {
            const t = step / 12;
            const inverse = 1 - t;
            const sample = [0, 1].map(axis => (
                inverse ** 3 * current[axis]
                + 3 * inverse ** 2 * t * controls[0][axis]
                + 3 * inverse * t ** 2 * controls[1][axis]
                + t ** 3 * point[axis]
            ));
            length += Math.hypot(sample[0] - previous[0], sample[1] - previous[1]);
            previous = sample;
        }

        return {
            d: `M ${current[0]} ${current[1]} C ${controls[0][0]} ${controls[0][1]}, ${controls[1][0]} ${controls[1][1]}, ${point[0]} ${point[1]}`,
            length,
            strokeWidth,
        };
    });
    const totalLength = segments.reduce((sum, segment) => sum + segment.length, 0);
    let elapsed = 0;
    return segments.map(segment => {
        const duration = totalLength ? totalDuration * segment.length / totalLength : 0;
        const result = { ...segment, delay: elapsed, duration };
        elapsed += duration;
        return result;
    });
}

function renderDashboardV2Usage(rows = []) {
    const chart = $('dashboardV2UsageChart');
    const drawGeneration = ++dashboardV2UsageDrawGeneration;
    chart.classList.remove('is-drawing');
    dashboardV2UsageResizeObserver?.disconnect();
    const byDate = new Map((rows || []).map(row => [row.date, {
        tokens: Math.max(0, Number(row.total_tokens) || 0),
        calls: Math.max(0, Number(row.calls) || 0),
    }]));
    const days = [];
    for (let offset = 13; offset >= 0; offset--) {
        const day = new Date();
        day.setHours(0, 0, 0, 0);
        day.setDate(day.getDate() - offset);
        const key = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
        days.push({ key, label: `${day.getMonth() + 1}/${day.getDate()}`, ...(byDate.get(key) || { tokens: 0, calls: 0 }) });
    }

    const totalTokens = days.reduce((sum, day) => sum + day.tokens, 0);
    const totalCalls = days.reduce((sum, day) => sum + day.calls, 0);
    const today = days[days.length - 1];
    $('dashboardV2PeriodCalls').textContent = formatDashboardV2Number(totalCalls);
    renderDashboardV2TokenMetric($('dashboardV2PeriodTokens'), totalTokens);
    $('dashboardV2TodayCalls').textContent = formatDashboardV2Number(today.calls);
    renderDashboardV2TokenMetric($('dashboardV2TodayTokens'), today.tokens);

    if (!totalTokens && !totalCalls) {
        chart.innerHTML = '<div class="chart-empty">近14日暂无大模型调用记录</div>';
        return;
    }

    const width = 720, height = 160, padding = 10;
    const maxTokens = Math.max(0, ...days.map(day => day.tokens));
    const maxCalls = Math.max(0, ...days.map(day => day.calls));
    const tokenAxisMax = maxTokens * 1.05;
    const callAxisMax = maxCalls * 1.1;
    const xAt = index => padding + index * (width - padding * 2) / (days.length - 1);
    const yAt = (value, max) => height - padding - value * (height - padding * 2) / (max || 1);
    const tokenPoints = days.map((day, index) => [xAt(index), yAt(day.tokens, tokenAxisMax)]);
    const callPoints = days.map((day, index) => [xAt(index), yAt(day.calls, callAxisMax)]);
    const callsBars = callPoints.map(([x, y], index) => {
        const barHeight = Math.max(2, height - padding - y);
        return `<rect class="calls-bar" data-index="${index}" x="${x - 9}" y="${height - padding - barHeight}" width="18" height="${barHeight}" rx="4"/>`;
    }).join('');
    const curveSegments = dashboardV2CurveSegments(tokenPoints, days.map(day => day.tokens));
    const curveArrivalTimes = [0, ...curveSegments.map(segment => segment.delay + segment.duration)];
    const tokenLine = curveSegments.map(segment => (
        `<path class="usage-line-draw dashboard-v2-line-segment token-line" d="${segment.d}" fill="none" stroke="#3867d6" stroke-width="${segment.strokeWidth.toFixed(2)}" stroke-linecap="round" pathLength="100" style="--usage-segment-duration:${segment.duration.toFixed(4)}s;--usage-segment-delay:${segment.delay.toFixed(4)}s"/>`
    )).join('');
    const points = days.map((day, index) => {
        const [x, tokenY] = tokenPoints[index];
        return `<circle class="token-dot" cx="${x}" cy="${tokenY}" r="3"/>`;
    }).join('');
    const axisLabelIndices = chart.clientWidth < 420 ? [0, 6, 13] : chart.clientWidth < 720 ? [0, 3, 6, 9, 13] : [0, 2, 4, 6, 8, 10, 13];
    const labels = axisLabelIndices.map(index => `<span>${days[index].label}</span>`).join('');
    const accent = getComputedStyle($('view-dashboard-v2')).getPropertyValue('--dashboard-v2-accent').trim() || '#087b72';
    chart.innerHTML = `<div class="usage-legend"><span><i></i>Token：0 — ${formatDashboardV2Tokens(tokenAxisMax)}</span><span class="calls"><i></i>请求次数：0 — ${formatDashboardV2Number(callAxisMax)}</span></div><div class="usage-chart-wrap"><svg class="usage-chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="近十四日Token曲线和请求次数柱状图"><line x1="${padding}" x2="${padding}" y1="${padding}" y2="${height-padding}" stroke="#3867d6"/><line x1="${width-padding}" x2="${width-padding}" y1="${padding}" y2="${height-padding}" stroke="#e08a32"/><line x1="${padding}" x2="${width-padding}" y1="${height-padding}" y2="${height-padding}" stroke="#dce5f1"/>${callsBars}${tokenLine}${points}</svg><div class="usage-bubbles" aria-hidden="true"></div></div><div class="usage-axis">${labels}</div>`;

    const wrap = chart.querySelector('.usage-chart-wrap');
    const svg = wrap.querySelector('svg');
    const hitArea = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    hitArea.setAttribute('x', '22');
    hitArea.setAttribute('y', '0');
    hitArea.setAttribute('width', '676');
    hitArea.setAttribute('height', '160');
    hitArea.setAttribute('fill', 'transparent');
    hitArea.setAttribute('pointer-events', 'all');
    svg.insertBefore(hitArea, svg.firstChild);

    const tooltip = document.createElement('div');
    tooltip.className = 'usage-tooltip';
    tooltip.hidden = true;
    wrap.append(tooltip);
    const bars = svg.querySelectorAll('.calls-bar');
    let highlightedBar;
    const showTooltip = event => {
        const svgBounds = svg.getBoundingClientRect();
        const wrapBounds = wrap.getBoundingClientRect();
        const sourceX = (event.clientX - svgBounds.left) / svgBounds.width * width;
        const barIndex = event.target.closest?.('.calls-bar')?.dataset.index;
        const index = barIndex == null ? Math.max(0, Math.min(days.length - 1, Math.round((sourceX - padding) / ((width - padding * 2) / (days.length - 1))))) : Number(barIndex);
        const day = days[index];
        if (highlightedBar !== bars[index]) {
            highlightedBar?.classList.remove('is-highlighted');
            highlightedBar = bars[index];
            highlightedBar.classList.add('is-highlighted');
        }
        tooltip.innerHTML = `<strong>${day.key}</strong><span>Token：${formatDashboardV2Tokens(day.tokens)}</span><span>请求次数：${formatDashboardV2Number(day.calls)}</span>`;
        tooltip.hidden = false;
        const left = event.clientX - wrapBounds.left + 12;
        tooltip.style.left = `${Math.max(8, Math.min(left, wrapBounds.width - tooltip.offsetWidth - 8))}px`;
        tooltip.style.top = `${Math.max(36, Math.min(event.clientY - wrapBounds.top, wrapBounds.height - 12))}px`;
    };
    svg.addEventListener('pointermove', showTooltip);
    svg.addEventListener('pointerleave', () => {
        tooltip.hidden = true;
        highlightedBar?.classList.remove('is-highlighted');
        highlightedBar = null;
    });

    const tokenBubbles = dashboardV2BubbleIndices(days.map(day => day.tokens));
    const bubbleLayer = wrap.querySelector('.usage-bubbles');
    bubbleLayer.style.visibility = 'hidden';
    tokenBubbles.indices.forEach(index => {
        const day = days[index];
        const value = day.tokens;
        const bubble = document.createElement('span');
        const kind = index === tokenBubbles.maximumIndex ? 'maximum' : 'local';
        bubble.className = `usage-bubble usage-bubble-${kind} usage-bubble-peak-tokens`;
        bubble.dataset.index = String(index);
        bubble.dataset.series = 'tokens';
        const valueLabel = formatDashboardV2Tokens(value);
        const valueMatch = valueLabel.match(/^(.+?)(千万|亿|万|千)$/);
        const numericLabel = valueMatch ? valueMatch[1] : valueLabel;
        const unitLabel = valueMatch ? valueMatch[2] : '';
        bubble.style.setProperty('--usage-bubble-value-font-size', `${Math.max(6.5, Math.min(12, 40 / (numericLabel.length * 0.5)))}px`);
        bubble.style.setProperty('--usage-bubble-delay', `${curveArrivalTimes[index]}s`);
        bubble.addEventListener('animationend', event => {
            if (event.animationName === 'dashboard-usage-bubble-pop') bubble.classList.add('is-visible');
        }, { once: true });
        bubble.innerHTML = `<span><span class="usage-bubble-content"><strong>${kind === 'maximum' ? '14日最高' : 'Token峰'}</strong><em><span class="usage-bubble-value">${numericLabel}</span>${unitLabel ? `<small class="usage-bubble-unit">${unitLabel}</small>` : ''}</em></span></span>`;
        bubbleLayer.append(bubble);
    });
    const positionBubbles = () => {
        const wrapRect = wrap.getBoundingClientRect();
        const svgRect = svg.getBoundingClientRect();
        if (!(wrapRect.width > 0 && svgRect.width > 0 && svgRect.height > 0)) return;
        bubbleLayer.querySelectorAll('.usage-bubble').forEach(bubble => {
            const index = Number(bubble.dataset.index);
            const series = bubble.dataset.series;
            const pointY = yAt(days[index][series], series === 'calls' ? callAxisMax : tokenAxisMax);
            const position = managerUsageBubblePosition(wrapRect, svgRect, xAt(index), pointY, width, height);
            if (position) {
                bubble.style.left = `${position.left}px`;
                bubble.style.top = `${position.top}px`;
            }
        });
        bubbleLayer.style.visibility = 'visible';
    };
    if (window.ResizeObserver) {
        if (!dashboardV2UsageResizeObserver) dashboardV2UsageResizeObserver = new ResizeObserver(positionBubbles);
        dashboardV2UsageResizeObserver.observe(wrap);
        dashboardV2UsageResizeObserver.observe(svg);
    }
    positionBubbles();
    requestAnimationFrame(positionBubbles);
    // Wait for the shell's first paint (and for any in-flight document load) so
    // the curve no longer competes with startup layout, fonts and page fade.
    let drawFallback = 0;
    const beginDrawing = () => {
        if (drawFallback) { window.clearTimeout(drawFallback); drawFallback = 0; }
        if (drawGeneration !== dashboardV2UsageDrawGeneration || !chart.isConnected) return;
        chart.classList.add('is-drawing');
    };
    const drawAfterReady = () => requestAnimationFrame(() => requestAnimationFrame(beginDrawing));
    // Keep the curve visible even on a page whose load event never settles.
    drawFallback = window.setTimeout(beginDrawing, 1500);
    if (document.readyState === 'complete') drawAfterReady();
    else window.addEventListener('load', drawAfterReady, {once: true});
}

async function loadDashboardV2() {
    if (!managerCurrentUser) return;
    window.ManagerReadCache.clearError?.('view-dashboard-v2');
    const user = managerCurrentUser;
    $('dashboardV2WelcomeName').textContent = String(user.full_name || '').trim() || user.username;
    const load = (key, url, options, render, errorId, errorText) => window.ManagerReadCache.load(
        'dashboard-' + key, 15000, () => api(url, options), data => { render(data); if (errorId) $(errorId).dataset.loaded = 'true'; },
    ).catch(() => {
        if (errorId && !$(errorId).dataset.loaded) $(errorId).textContent = errorText;
        window.ManagerReadCache.showError?.('view-dashboard-v2');
    });
    await Promise.all([
        load('collections', '/myai/apijson/chromadb/collections', {method:'POST', body:'{}'},
            data => renderDashboardV2Collections(data.collections || []), 'dashboardV2CollectionList', '知识库数据暂不可用'),
        load('templates', '/myai/apijson/manager/templates/query', {method:'POST', body:'{"count_only":true}'},
            data => animateDashboardV2Counts([['dashboardV2Templates', data.count || 0]])),
        load('usage', '/myai/apijson/manager/llm-usage', {}, data => {
            const summary = data.summary || {};
            animateDashboardV2Metric(summary.calls, value => { $('dashboardV2Calls').textContent = formatDashboardV2Number(value); });
            animateDashboardV2Metric(summary.total_tokens, renderDashboardV2TokenKpi);
            renderDashboardV2Usage(data.daily || []);
        }, 'dashboardV2UsageChart', '大模型用量暂不可用'),
        load('tasks', '/myai/apijson/manager/dashboard', {}, data => renderDashboardV2Tasks(data.data_tasks || {})),
        load('files', '/myai/apijson/manager/files/stats', {method:'POST', body:'{"summary_only":true}'}, data => {
            animateDashboardV2Counts([['dashboardV2Files', data.total || 0], ['dashboardV2FileGroups', data.group_count || 0]]);
            $('dashboardV2FileBytes').textContent = formatDashboardV2Bytes(data.total_bytes || 0);
        }),
    ]);
}

document.querySelector('#view-dashboard-v2')?.addEventListener('click', event => {
    const panel = event.target.closest?.('[data-dashboard-open]');
    if (!panel || event.target.closest?.('[data-open]')) return;
    switchView(panel.dataset.dashboardOpen, true, event);
});

if ($('view-dashboard-v2')?.classList.contains('active')) loadDashboardV2();

window.addEventListener('manager-cache-reset', () => {
    window.dashboardV2AnimationGeneration = (window.dashboardV2AnimationGeneration || 0) + 1;
    dashboardV2UsageDrawGeneration += 1;
    const metricAnimation = window.__dashboardV2MetricAnimation;
    if (metricAnimation) {
        metricAnimation.jobs.clear();
        if (metricAnimation.frame) cancelAnimationFrame(metricAnimation.frame);
        metricAnimation.frame = 0;
    }
    dashboardV2UsageResizeObserver?.disconnect();
    for (const id of ['dashboardV2WelcomeName', 'dashboardV2Collections', 'dashboardV2Documents', 'dashboardV2CollectionCount', 'dashboardV2Templates', 'dashboardV2Files', 'dashboardV2FileGroups', 'dashboardV2FileBytes', 'dashboardV2Calls', 'dashboardV2Tokens', 'dashboardV2TaskTotal', 'dashboardV2TaskFailed', 'dashboardV2TaskSummaryFailed', 'dashboardV2TaskSummaryTotal', 'dashboardV2PeriodCalls', 'dashboardV2PeriodTokens', 'dashboardV2TodayCalls', 'dashboardV2TodayTokens']) {
        const node = $(id); if (node) node.textContent = '—';
    }
    for (const id of ['dashboardV2CollectionList', 'dashboardV2UsageChart', 'dashboardV2TaskChart']) {
        const node = $(id); if (node) { node.replaceChildren(); delete node.dataset.loaded; }
    }
});
