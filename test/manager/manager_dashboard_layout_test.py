import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[2]
MANAGER_SCRIPT = PROJECT_ROOT / "static" / "manager" / "manager-core.js"
MANAGER_CSS = PROJECT_ROOT / "static" / "manager" / "shared" / "manager-enterprise.css"
MANAGER_INDEX = PROJECT_ROOT / "templates" / "manager" / "index.html"
DASHBOARD_V2_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "dashboard-v2.html"
DASHBOARD_V2_SCRIPT = PROJECT_ROOT / "static" / "manager" / "dashboard" / "dashboard-v2.js"
DASHBOARD_V2_CSS = PROJECT_ROOT / "static" / "manager" / "dashboard" / "dashboard-v2.css"


def test_dashboard_welcome_prefers_full_name_and_falls_back_to_username():
    source = (PROJECT_ROOT / "static" / "manager" / "session-bootstrap.js").read_text(encoding="utf-8")
    chart = (PROJECT_ROOT / "static" / "manager" / "dashboard" / "usage-chart.js").read_text(encoding="utf-8")
    avatars = (PROJECT_ROOT / "static" / "manager" / "account-avatar.js").read_text(encoding="utf-8")
    chat_renderer = (PROJECT_ROOT / "static" / "manager" / "chat" / "renderer.js").read_text(encoding="utf-8")

    assert "const displayName=String(user.full_name||'').trim()||user.username;" in source
    assert "$('dashboardV2WelcomeName').textContent=displayName;" in source
    assert "function managerChatUserAvatarSource(user=managerCurrentUser)" in avatars
    assert "managerChatUserAvatarMarkup()" in chat_renderer
    assert "manager-user-avatar-default" in avatars
    assert "manager-user-avatar-initial" in avatars
    assert "avatar-user.png" not in avatars
    assert "usageRefreshTimer=setInterval" in chart
    assert "},10000);" in chart


def test_dashboard_distributes_extra_desktop_height_to_hero_and_chart():
    source = MANAGER_CSS.read_text(encoding="utf-8")

    assert "#shell #view-dashboard > .view-scroll" in source
    assert "grid-template-rows: minmax(132px, 1fr) minmax(86px, .65fr) minmax(max-content, 1fr) minmax(270px, 1.35fr);" in source
    assert "#shell #view-dashboard #usageChart .usage-chart" in source
    assert "animation: usage-line-draw 4.2s" in source


def test_dashboard_token_peak_bubble_stays_inside_chart_edges():
    source = MANAGER_CSS.read_text(encoding="utf-8")

    assert "#shell #view-dashboard .usage-bubble-peak-tokens > span {\n    top: 14px;\n    right: 10px;\n    bottom: auto;\n    left: auto;" in source
    assert re.search(r'manager-enterprise\.css\?v=[\w-]+', MANAGER_INDEX.read_text(encoding="utf-8"))


def test_dashboard_uses_new_workbench_without_classic_mode():
    new = DASHBOARD_V2_TEMPLATE.read_text(encoding="utf-8")
    index = MANAGER_INDEX.read_text(encoding="utf-8")
    navigation = (PROJECT_ROOT / "static" / "manager" / "navigation-controller.js").read_text(encoding="utf-8")
    script = DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")

    assert 'id="view-dashboard-v2"' in new
    assert '<h2>欢迎回来，<span id="dashboardV2WelcomeName">管理员</span>' in new
    assert 'quickAccessTrigger' in new
    assert '查看任务状态、知识库集合和文档规模、模板与项目文件；追踪近14日模型调用与Token趋势' in new
    assert 'data-dashboard-mode=' not in new
    assert '切回经典版' not in new
    assert 'templates/manager/dashboard.html' not in index
    assert 'include "manager/dashboard-v2.html"' in index
    assert "view-dashboard-v2" in navigation
    assert "jxai_manager_dashboard_mode" not in navigation
    assert "function switchDashboardMode(mode)" not in script
    assert "dashboardV2FileBytes" in script


def test_dashboard_v2_has_classic_style_shortcuts_and_separate_metric_charts():
    new = DASHBOARD_V2_TEMPLATE.read_text(encoding="utf-8")
    script = DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")

    assert 'class="dashboard-v2-shortcut-meta"' in new
    assert 'data-open="chat"' in new
    assert '智能对话</strong>' in new
    assert 'icons/chat-assistant.png?v=20261029-icons-01" alt="">智能对话</strong>' in new
    assert '管理项目数据</strong>' in new
    shortcut_labels = re.findall(r'<strong><img [^>]+>([^<]+)</strong>', new[new.index('<div class="dashboard-v2-shortcut-grid">'):])
    assert shortcut_labels == ['智能对话', '经纬工作流', '知识库', '管理项目数据']
    assert '阅读帮助文档' not in new
    assert '.dashboard-v2-period-total > span {' in css
    assert 'justify-content: flex-end;\n    margin-left: 0;' in css
    assert '<small>次调用</small>' in new
    assert '<small>tokens</small>' in new
    assert '<span><small>近14日</small><strong id="dashboardV2PeriodCalls">' in new
    assert '<span class="dashboard-v2-today"><small>今日</small>' in new
    assert 'function renderDashboardV2TokenMetric(target, value)' in script
    assert "renderDashboardV2TokenMetric($('dashboardV2PeriodTokens'), totalTokens);" in script
    assert "renderDashboardV2TokenMetric($('dashboardV2TodayTokens'), today.tokens);" in script
    assert 'background: color-mix(in srgb, var(--dashboard-v2-accent-soft) 46%, transparent);' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-period-total strong {\n    color: var(--dashboard-v2-accent);\n    font-family: "Barlow Condensed", "DIN Alternate", "Arial Narrow", sans-serif;\n    font-size: 15px;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-period-total small {\n    color: var(--dashboard-v2-muted);\n    font-size: 11px;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-period-total > span + span {' in css
    assert 'filter: drop-shadow(0 2px 2px rgb(125 92 24 / 18%));' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-period-total #dashboardV2TodayCalls { color: #d79a1e; }' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-period-total #dashboardV2PeriodTokens' not in css
    assert 'min-height: 22px;\n    align-items: center;' in css
    assert 'font-weight: 800;\n    line-height: 1;' in css
    assert 'font-size: 11px;\n    font-weight: 550;\n    line-height: 1;' in css
    assert 'dashboard-v2-task-count' in new
    assert 'dashboard-v2-task-failed' in new
    assert '#shell #view-dashboard-v2 .dashboard-v2-pie:hover { transform: scale(1.06); }' in css
    assert new.count('class="dashboard-v2-shortcut shortcut-') == 4
    assert '可视化编排业务节点与执行顺序，连接数据输入输出并管理流程定义' in new
    assert '集中检索和分享团队知识，浏览热门内容与精选资料，让经验可查找、可复用。' in new
    assert '集中配置数据分发、数据集成与定时调度，查看任务运行状态和处理进度' in new
    assert '通过多轮对话查询业务数据、检索知识库并追问上下文' in new
    assert "chart.setAttribute('class', 'dashboard-v2-pie')" in script
    assert "dashboard-v2-pie-slice" in script
    assert "dashboard-v2-pie-total" in script
    assert "centerLabel.textContent = '篇文档'" in script
    assert "dashboard-v2-collection-share" in script
    assert "dashboardV2PieGradient" not in script
    assert "--dashboard-v2-chart-1: #087b72;" in css
    assert "--dashboard-v2-chart-1: #3b78c6;" in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-pie-track {' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-pie { display: block; position: relative; z-index: 1; width: 100%;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-pie-slice:is(:hover, .is-hovered) { stroke-width: 18;' in css
    assert "slice.dataset.collectionIndex = String(index);" in script
    assert "classList.add('is-hovered')" in script
    assert "classList.remove('is-hovered')" in script
    assert "slice.setAttribute('tabindex', '0')" not in script
    assert 'dashboard-v2-pie-detail' in css
    assert "detailValues.textContent = `${formatDashboardV2Number(item.count)}篇文档 · ${percent}%`;" in script
    assert "slice.addEventListener('pointerenter', showDetail);" in script
    assert "chart.setAttribute('aria-label', `知识库文档分布，共${formatDashboardV2Number(documents)}篇文档`);" in script
    assert "const detailCard = document.createElement('div');" in script
    assert "createElementNS(svgNamespace, 'title')" not in script
    assert "slice.append(tooltip)" not in script
    assert '#shell #view-dashboard-v2 .dashboard-v2-aside { display: grid; min-height: 0; grid-template-rows: minmax(112px, .72fr) minmax(0, 1.28fr); gap: 10px; }' in css
    assert 'font-size: 13px; line-height: 1.35;' in css
    assert 'font-size: 11px; line-height: 1.4;' in css
    assert '-webkit-line-clamp: 2;' in css
    assert '-webkit-box-orient: vertical; -webkit-line-clamp: 2;' in css
    assert 'width: 72px;\n    height: 72px;\n    flex: 0 0 72px;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-kpi-icon img {\n    display: block;\n    width: 64px;\n    height: 64px;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-kpi-icon {\n    display: grid;\n    width: 72px;\n    height: 72px;\n    flex: 0 0 72px;\n    place-items: center;\n    border-radius: 0;\n    background: transparent;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-kpi-icon img { width: clamp(40px, 5vw, 50px); height: clamp(40px, 5vw, 50px); }' in css
    assert 'font-size: clamp(22px, 1.7vw, 26px);' in css
    assert '#shell #view-dashboard-v2 #dashboardV2Tokens small { margin-left: 1px; font-size: .5em; font-weight: 650; }' in css
    assert 'font-weight: 800;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-kpis { grid-template-columns: repeat(3, minmax(0, 1fr)); }' in css
    assert 'const axisLabelIndices = chart.clientWidth < 420 ? [0, 6, 13] : chart.clientWidth < 720 ? [0, 3, 6, 9, 13] : [0, 2, 4, 6, 8, 10, 13];' in script
    assert '.usage-axis { display: flex; grid-column: 1 / -1; align-items: center; justify-content: space-between;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-collection-legend { display: grid; max-height: none; align-content: center; gap: 4px; overflow: hidden; padding-left: 0; }' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-collection-total { margin-right: 32px; padding-top: 0; font-size: 11px; }' in css
    assert 'data-dashboard-open="data-distribution"' in new
    assert 'data-dashboard-open="vector"' in new
    assert '    gap: 1px;\n    margin: 2px 0;\n    overflow: hidden;' in css
    assert '    padding: 2px 0;\n    border-bottom: 1px solid color-mix(in srgb, var(--dashboard-v2-accent) 8%, transparent);' in css
    assert 'Token曲线和请求次数柱状图' in script
    assert 'class="usage-axis"' in script
    assert 'usage-tooltip' in script
    assert 'dashboardV2CurveSegments(tokenPoints, days.map(day => day.tokens))' in script
    assert '请求次数' in script
    assert 'grid-template-columns: repeat(4, minmax(0, 1fr))' in css
    assert 'grid-template-columns: minmax(0, 1fr) minmax(300px, 420px)' in css
    assert 'grid-template-columns: minmax(0, 1fr) minmax(340px, 380px)' in css
    assert 'text-overflow: ellipsis; white-space: nowrap;' in css
    assert '<h3>常用功能</h3><span class="dashboard-v2-section-kicker">QUICK ACCESS</span>' in new
    assert 'grid-template-columns: max-content max-content' in css
    assert 'color: #087b72' in css
    assert 'background: var(--surface-glass, color-mix(in srgb, var(--dashboard-v2-surface) 90%, transparent)) !important;' in css
    assert '#shell #view-dashboard-v2 .dashboard-v2-hero { background: transparent !important; box-shadow: none !important; }' in css
    assert 'border: 1px solid color-mix(in srgb, var(--dashboard-v2-accent) 8%, transparent) !important;' in css
    assert '.dashboard-v2-shortcuts-head .dashboard-v2-section-kicker { margin-left: 0; }' in css


def test_dashboard_denied_cards_wait_for_click_feedback_without_permission_badges():
    enterprise_css = MANAGER_CSS.read_text(encoding="utf-8")
    styles = (PROJECT_ROOT / "templates" / "manager" / "styles.html").read_text(encoding="utf-8")
    script = DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")

    assert 'content: "🔒 需要权限"' not in enterprise_css
    assert '.dashboard-v2-kpi):not(.dashboard-v2-shortcut):not(.quick-card)' in styles
    assert 'switchView(panel.dataset.dashboardOpen, true, event);' in script


def test_dashboard_v2_art_fills_the_welcome_gap_and_hides_on_narrow_screens():
    new = DASHBOARD_V2_TEMPLATE.read_text(encoding="utf-8")
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")
    index = MANAGER_INDEX.read_text(encoding="utf-8")

    assert '<div class="dashboard-v2-hero-art" aria-hidden="true">' in new
    assert '<img src="/jxai/manager/assets/manager/dashboard/operations-hero.png?v=20261014-02" alt="" draggable="false">' in new
    assert (PROJECT_ROOT / "static" / "manager" / "dashboard" / "operations-hero.png").is_file()
    assert (PROJECT_ROOT / "static" / "manager" / "dashboard" / "operations-backdrop.png").is_file()
    assert "#shell #view-dashboard-v2 .dashboard-v2-hero-art {" in css
    assert "    max-width: 320px;" in css
    assert "    margin: 0 0 0 auto;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-hero-art img {" in css
    assert "    opacity: .12;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-hero-art { display: none; }" in css
    assert "#shell .content:has(#view-dashboard-v2.active)::before" in css
    assert "operations-backdrop.png?v=20261014-03" in css
    assert "    opacity: .18;" in css
    assert "center top / 100% auto no-repeat" in css
    assert "mask-image: linear-gradient(to bottom, #000 0%, #000 42%, transparent 82%);" in css
    assert '#shell[data-theme="midnight"] .content:has(#view-dashboard-v2.active)::before' in css
    assert re.search(r'dashboard-v2\.css\?v=[\w-]+', index)
    assert "usage-legend > span:first-child i { background: var(--dashboard-v2-accent); }" in css
    assert "usage-legend .calls i { background: #e0a126; }" in css
    assert "usage-bubble:hover > span" in css
    assert "width: 40px; height: 40px; place-items: center; border-radius: 50% 50% 50% 0;" in css
    assert "left: -20px; display: grid; width: 40px; height: 40px;" in css
    assert "text-align: center; transform: rotate(45deg);" in css
    assert "text-overflow: ellipsis; white-space: nowrap;" in css
    assert ".usage-bubble-value { display: block; max-width: 40px; overflow: hidden; font-size: var(--usage-bubble-value-font-size, 12px);" in css
    assert "usage-bubble:hover .usage-bubble-content strong,\n#shell #view-dashboard-v2 .dashboard-v2-chart .usage-bubble:hover .usage-bubble-content em { max-width: 42px; }" in css
    assert "usage-bubble:hover > span { bottom: 12px; left: -29px; width: 58px; height: 58px; }" in css
    assert re.search(r'dashboard-v2\.js\?v=[\w-]+', index)


def test_dashboard_v2_shortcuts_keep_cards_compact_inside_stretched_panel():
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")
    grid, = re.findall(r"\.dashboard-v2-shortcut-grid\s*\{([^}]+)\}", css)
    card, = re.findall(r"#shell #view-dashboard-v2 \.dashboard-v2-shortcut\s*\{([^}]*display: grid;[^}]+)\}", css)

    assert "gap: 8px;" in grid
    assert "grid-template-rows:" not in card
    assert "align-content: start;" in card
    assert "gap: 6px;" in card
    assert re.search(r"\.dashboard-v2-shortcuts\s*\{\s*height: 100%;", css)


def test_dashboard_v2_stretches_to_tall_desktop_without_overflow():
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")
    new = DASHBOARD_V2_TEMPLATE.read_text(encoding="utf-8")

    assert "@media (min-width: 1001px)" in css
    assert "#shell #view-dashboard-v2 > .view-scroll" in css
    assert "grid-template-rows: minmax(152px, .5fr) minmax(max-content, .38fr) minmax(320px, 1.45fr) max-content;" in css
    assert "align-content: stretch;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-hero { min-height: 152px; }" in css
    assert "快速进入智能对话、工作流、知识库与项目数据管理。" in new
    assert new.count('class="dashboard-v2-shortcut-details"') == 4
    assert "align-content: stretch;" in css
    assert "@media (min-width: 1001px) and (min-height: 801px) and (max-height: 850px)" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-main { min-height: 320px; }" in css
    assert "grid-template-rows: minmax(108px, .5fr) minmax(max-content, .38fr) minmax(340px, 1.45fr) max-content;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-main { min-height: 340px; }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-task-list { gap: 1px; margin: 2px 0; }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-collection-list {" in css
    assert "    grid-template-columns: minmax(0, 1.5fr) minmax(110px, 1fr);" in css
    assert "    gap: 10px;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-shortcuts { padding: 10px 11px; }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-task-heading { display: contents; }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-task-track { display: flex; height: 8px; overflow: visible; grid-column: 2; grid-row: 1;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-task-track i:hover { z-index: 1; transform: scaleY(1.5); }" in css
    assert "bubbleLayer.style.visibility = 'hidden';" in DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")
    assert "bubbleLayer.style.visibility = 'visible';" in DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")
    assert "requestAnimationFrame(positionBubbles);" in DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")


def test_dashboard_v2_keeps_short_desktop_kpis_readable_and_responsive():
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")

    assert "@media (min-width: 1001px) and (max-height: 800px)" in css
    assert "grid-template-rows: minmax(82px, .45fr) max-content minmax(275px, 1.5fr) max-content;" in css
    assert "overflow-y: auto;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-kpis { height: auto; grid-auto-rows: minmax(84px, max-content); }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-kpi { min-height: 84px; gap: 8px; padding: 8px 9px; }" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-kpi-icon { width: clamp(44px, 5.6vw, 56px);" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-kpi-icon img { width: clamp(40px, 5vw, 50px);" in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr));" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-chart .usage-chart-wrap { min-height: 0; }" in css
    assert "@media (min-width: 1001px) and (max-height: 620px)" in css
    assert "grid-template-rows: minmax(74px, .45fr) max-content minmax(260px, 1.5fr) max-content;" in css
    assert "#shell #view-dashboard-v2 .dashboard-v2-shortcut-description { display: -webkit-box; max-height: 1.4em; -webkit-line-clamp: 1; }" not in css


def test_dashboard_v2_shortcut_descriptions_are_complete_from_first_render():
    template = DASHBOARD_V2_TEMPLATE.read_text(encoding="utf-8")
    script = DASHBOARD_V2_SCRIPT.read_text(encoding="utf-8")
    css = DASHBOARD_V2_CSS.read_text(encoding="utf-8")

    assert "快速获取所需信息。" in template
    assert "让项目任务按规则自动流转。" in template
    assert "让经验可查找、可复用。" in template
    assert "及时定位失败任务。" in template
    assert "animateDashboardV2Shortcuts" not in script
    assert "dashboard-v2-shortcut-character" not in css
