from pathlib import Path
import re


PROJECT_ROOT = Path(__file__).parents[2]
WORKFLOW_CSS = PROJECT_ROOT / "static" / "manager" / "workflow" / "workflow.css"
MANAGER_INDEX = PROJECT_ROOT / "templates" / "manager" / "index.html"


def test_midnight_node_menu_keeps_rename_and_delete_actions_readable():
    css = WORKFLOW_CSS.read_text(encoding="utf-8")
    menu_css = (WORKFLOW_CSS.parents[1] / "shared" / "manager-action-menu.css").read_text(encoding="utf-8")

    assert '[data-node-action="delete"]' in menu_css
    assert re.search(r'body:has\(#shell\[data-theme="midnight"\]\)\s*\{[^}]*--action-menu-on-accent: #14233d;', menu_css)
    assert '#shell[data-theme="midnight"] .workflow-node-popover button:disabled' in css
    assert "color: #7f91a9;" in css


def test_workflow_css_cache_version_is_bumped_for_theme_override():
    index = MANAGER_INDEX.read_text(encoding="utf-8")

    assert re.search(r"workflow\.css\?v=\d{8}-\d+", index)
    assert "workflow.css?v=20260917-25" not in index


def test_hovered_and_selected_node_outline_spans_the_left_type_stripe():
    css = WORKFLOW_CSS.read_text(encoding="utf-8")
    highlighted = re.search(r'#view-workflow \.workflow-node-card:is\(:hover, \.active\)::after\s*\{([^}]+)\}', css)

    assert highlighted
    assert "inset:-1px -1px -1px -4px;" in highlighted[1]
    assert "border:1px solid var(--workflow-brand);" in highlighted[1]
    assert "border-radius:inherit;" in highlighted[1]
    assert "pointer-events:none;" in highlighted[1]


def test_workflow_debug_drawer_fills_viewport_height_and_right_edge():
    css = WORKFLOW_CSS.read_text(encoding="utf-8")

    assert ".workflow-run-drawer { position:fixed; inset:0 0 0 auto;" in css
    assert "@media(max-width:680px) {\n    .workflow-run-drawer { width:100vw; border-radius:0; }" in css


def test_canvas_hint_is_anchored_outside_transformed_stage():
    from jinja2 import Environment
    template = PROJECT_ROOT / "templates" / "manager" / "workflow.html"
    source = template.read_text(encoding="utf-8")
    viewport = source.index('id="workflowViewport"')
    hint = source.index('class="workflow-canvas-hint"')
    stage = source.index('id="workflowStage"')
    assert viewport < hint < stage
    assert source.count('class="workflow-canvas-hint"') == 1
    Environment().parse(source)
    css = WORKFLOW_CSS.read_text(encoding="utf-8")
    rule = re.search(r'\.workflow-canvas-topline > \.workflow-canvas-hint\s*\{([^}]+)\}', css)[1]
    for declaration in ("position:relative", "display:flex", "flex:none", "align-items:center"):
        assert declaration in rule


def test_parameter_reference_check_button_has_validation_icon():
    template = (PROJECT_ROOT / "templates" / "manager" / "workflow.html").read_text(encoding="utf-8")
    match = re.search(r'<button id="workflowCheck"[^>]*>(.*?)</button>', template)
    assert match
    assert '<svg ' in match[1] and 'aria-hidden="true"' in match[1]
    assert "检查参数引用" in match[1]


def test_midnight_debug_drawer_text_remains_readable():
    css = WORKFLOW_CSS.read_text(encoding="utf-8")
    assert '#shell[data-theme="midnight"] .workflow-run-drawer-head strong { color:#f1f5fb; }' in css
    assert '#shell[data-theme="midnight"] .workflow-run-drawer-body label { color:#b8c7d9; }' in css
    assert '#shell[data-theme="midnight"] .workflow-run-drawer-body button { color:#d7e2f1;' in css


def test_midnight_debug_result_code_card_stays_dark():
    css = WORKFLOW_CSS.read_text(encoding="utf-8")
    assert '#shell[data-theme="midnight"] #workflowRunResult .chat-code-block {' in css
    assert '#shell[data-theme="midnight"] #workflowRunResult .chat-code-header {' in css
    assert '#shell[data-theme="midnight"] #workflowRunResult .chat-code-block pre,' in css
    assert 'background:#101a2c!important;' in css
