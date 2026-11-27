from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[2]
COMMON_TOOLS_CSS = PROJECT_ROOT / "static" / "manager" / "common-tools" / "common-tools.css"
COMMON_TOOLS_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "common-tools.html"
DATA_DISTRIBUTION_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "data-distribution.html"


def test_python_upload_and_run_actions_have_vertical_spacing():
    source = COMMON_TOOLS_CSS.read_text(encoding="utf-8")

    assert ".common-tools-python-side" in source
    assert "gap: 12px" in source


def test_python_layout_gives_editor_more_space_and_moves_result_right():
    source = COMMON_TOOLS_CSS.read_text(encoding="utf-8")
    template = COMMON_TOOLS_TEMPLATE.read_text(encoding="utf-8")

    assert ".common-tools-python-layout" in source
    assert "grid-template-columns: minmax(0, 1.7fr) minmax(300px, .85fr)" in source
    assert ".common-tools-python-result" in source
    assert ".common-tools-python-input .common-tools-editor-body { min-height: 130px; }" in source
    assert "@media (max-width: 760px)" in source
    assert ".common-tools-python-input .common-tools-editor-body { min-height: 100px; }" in source
    assert template.index("common-tools-python-editor") < template.index("common-tools-python-side")
    assert template.index("common-tools-python-side") < template.index("commonToolsPythonResult")


def test_database_page_uses_internal_result_scrolling():
    source = COMMON_TOOLS_CSS.read_text(encoding="utf-8")
    template = DATA_DISTRIBUTION_TEMPLATE.read_text(encoding="utf-8")

    assert ".common-tools-database-head { align-items: flex-start; margin-bottom: 16px; }" in source
    assert '<span class="common-tools-field-label">SQL</span>' not in template
    assert "common-tools-database-workspace" in template
    database_template = template[template.index('id="data-query-panel"'):]
    assert "获准进入该页签的用户可查询或修改" in database_template
    assert database_template.index("commonToolsFormatSql") < database_template.index("common-tools-editor-body") < database_template.index("commonToolsSqlResult")
    assert '#view-data-distribution [data-data-query-panel] .common-tools-table-list-wrap { min-height: 0; flex: 1 1 auto; overflow: auto; }' in source
    assert '#view-data-distribution [data-data-query-panel] .common-tools-sql-result { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 120px; max-height: none; margin-top: 12px; overflow: hidden; }' in source
    assert 'height: 360px; max-height: 360px; overflow: hidden;' in source
    assert 'height: clamp(230px, 34vh, 390px); min-height: 230px;' in source
    assert 'border: 1px solid var(--line); border-radius: 10px;' in source
    assert 'grid-template-rows: minmax(0, 1fr) minmax(0, 1fr);' in source
    assert 'height: 22px !important; min-height: 22px !important;' in source
    assert '.common-tools-sql-load-more-wrap' in source
    assert '.common-tools-sql-sort:focus-visible' in source
    assert 'position: sticky; top: 0;' in source
