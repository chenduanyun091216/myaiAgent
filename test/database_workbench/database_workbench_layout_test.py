from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_desktop_workbench_keeps_bottom_spacing_in_both_navigation_layouts():
    styles = (PROJECT_ROOT / "static/manager/database-workbench/database-workbench.css").read_text(encoding="utf-8")
    assert '#view-database-workbench { height: calc(100vh - 32px); }' in styles
    assert '#shell[data-layout="topbar"] #view-database-workbench { height: calc(100vh - 92px); }' in styles


def test_database_workbench_is_a_separate_manager_view_with_entry_and_return_actions():
    common_tools = (PROJECT_ROOT / "templates/manager/common-tools.html").read_text(encoding="utf-8")
    data_management = (PROJECT_ROOT / "templates/manager/data-distribution.html").read_text(encoding="utf-8")
    page = (PROJECT_ROOT / "templates/manager/database-workbench.html").read_text(encoding="utf-8")
    manager = (PROJECT_ROOT / "templates/manager/index.html").read_text(encoding="utf-8")
    navigation = (PROJECT_ROOT / "static/manager/navigation-controller.js").read_text(encoding="utf-8")

    assert 'data-data-management-tab="query"' in data_management
    assert 'data-open="database-workbench"' in data_management
    assert 'data-open="database-workbench"' not in common_tools
    assert 'id="view-database-workbench"' in page
    assert 'class="dbw-header-hint"' in page and page.index('class="dbw-header-hint"') < page.index('class="dbw-database-picker"')
    assert 'id="dbwDdlContent" class="dbw-ddl-content dbw-ddl-viewer"' in page
    assert 'id="dbwDdlGutter" class="dbw-ddl-gutter"' in page
    assert 'id="dbwNavigatorSplitter" class="dbw-navigator-splitter"' in page
    assert "dbw-object-copy" not in (PROJECT_ROOT / "static/manager/database-workbench/database-workbench.js").read_text(encoding="utf-8")
    assert 'data-close-workbench' in page
    assert 'manager/database-workbench.html' in manager
    assert "'database-workbench'" in navigation
    assert "loadDatabaseWorkbench" in navigation


def test_database_workbench_exposes_object_tree_sql_tabs_and_result_grid():
    page = (PROJECT_ROOT / "templates/manager/database-workbench.html").read_text(encoding="utf-8")
    styles = (PROJECT_ROOT / "static/manager/database-workbench/database-workbench.css").read_text(encoding="utf-8")
    script = (PROJECT_ROOT / "static/manager/database-workbench/database-workbench.js").read_text(encoding="utf-8")

    for selector in ("dbwObjectTree", "dbwQueryTabs", "dbwSql", "dbwResultContent", "dbwRunSql", "dbwObjectEditor", "dbwApplySchema"):
        assert selector in page
    for feature in ("addEventListener('dblclick'", "/r/05", "/r/06", "存在主键，支持双击编辑、新增、修改和删除", "无唯一主键，支持新增，不支持修改或者删除"):
        assert feature in script
    assert "editabilityLabel.classList.toggle('is-editable', Boolean(editability?.editable && editability.can_update))" in script
    assert "editabilityLabel.classList.toggle('is-no-primary-key', Boolean(editability?.editable && !editability.can_update))" in script
    assert ".dbw-editability.is-editable { color: #00843d; }" in styles
    assert ".dbw-editability.is-no-primary-key { color: #d14343; }" in styles
    assert "#shell #view-database-workbench .dbw-result-table th { height: 24px; padding: 0; vertical-align: middle; }" in styles
    assert "#shell #view-database-workbench .dbw-result-table th button { display: flex; box-sizing: border-box; min-height: 24px; align-items: center; padding: 0 10px; line-height: 1.2; }" in styles
    assert "#shell #view-database-workbench .dbw-result-table td { height: auto; padding: 2px 10px; line-height: 1.2; vertical-align: middle; }" in styles
    assert "#shell #view-database-workbench .dbw-result-table td .dbw-cell-expand { box-sizing: border-box; width: 18px; height: 18px; min-height: 18px; padding: 0; line-height: 1; }" in styles
    assert page.index('id="dbwResultFontSizeDown"') < page.index('id="dbwExportResult"') < page.index('id="dbwAddResultRow"')
    assert 'id="dbwEditability" class="dbw-editability" hidden' in page
    assert page.index('id="dbwEditability"') < page.index('id="dbwResultFontSizeDown"')
    assert 'id="dbwEditability" class="dbw-result-editability"' not in page
    assert '>导出</button>' in page and '>新增</button>' in page and '>删除</button>' in page
    assert '>撤销</button>' in page and '>保存</button>' in page
    assert 'id="dbwAddResultRow"' in page
    assert 'id="dbwDeleteResultRow"' in page
    assert 'id="dbwAddResultRow" aria-disabled="true"' in page
    assert 'id="dbwDeleteResultRow" aria-disabled="true"' in page
    assert 'id="dbwSqlCompletions"' in page
    assert "acceptCompletion()" in script and "prefix: word" in script
    assert "label.className = 'dbw-query-tab-label'" in script and "tab.title = query.name" in script
    assert '#view-database-workbench #dbwQueryMenu { width: 132px; }' in styles
    assert '#view-database-workbench .dbw-query-tab-label { min-width: 0; flex: 1 1 auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }' in styles
    assert "const metadata = $('#dbwMetadataUpdated');" in script
    assert '.dbw-metadata-updated { box-sizing: border-box; display: flex; min-height: 24px; height: 24px; flex: 0 0 24px;' in styles
    assert '.dbw-query-tab-dot { width: 6px; height: 6px; flex: 0 0 6px;' in styles
    assert "tables_only: afterTableKeyword" in script and "completionRequestId" in script
    assert "matching.slice(0, state.objectRenderCounts[key])" in script and "dbw-object-more" in script
    assert "payload.get(\"inserts\")" in (PROJECT_ROOT / "views/database_workbench_view.py").read_text(encoding="utf-8")
    assert "selectedRowIndex" in script and "pendingDeletes" in script
    assert "data-dbw-row-index" in script and "is-selected" in styles
    assert "updateResultActions(activeQuery().result)" in script
    assert "addButton.disabled = false" in script
    assert "button.disabled = false" in script
    assert "当前查询结果没有可填写的字段，无法新增行。" in script
    assert "当前查询结果未包含主键或唯一键，无法安全删除。" in script
    assert "请先单击选择要删除的行。" in script
    assert 'button[aria-disabled="true"]' in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench .dbw-edit-actions button[aria-disabled="true"]' in styles
    assert ".dbw-object-item.is-selected" in styles
    assert ".dbw-object-item.is-selected::before { position: absolute; z-index: -1; inset: 0 -3px 0 -17px;" in styles
    assert ".dbw-header-hint { display: flex; min-width: 0; height: 36px; box-sizing: border-box; align-items: center; margin: 0; padding: 0 10px; border: 1px solid color-mix(in srgb, var(--dbw-accent) 24%, var(--line)); border-radius: 9px; color: var(--dbw-accent); background: var(--dbw-soft); font-size: 12px; font-weight: 550;" in styles
    assert ".dbw-database-picker .dbw-connection-label { padding: 4px 8px; border: 1px solid color-mix(in srgb, var(--dbw-accent) 20%, var(--line)); border-radius: 999px;" in styles
    assert "#shell #view-database-workbench .dbw-column-editor-table td:last-child { text-align: center; }" in styles
    assert ".dbw-key-badge { position: absolute; top: 50%; right: 11px; transform: translateY(-50%);" in styles
    assert "nameCell.classList.add('dbw-key-cell')" in script
    assert ".dbw-table-facts span:empty { display: none; }" in styles
    assert ".dbw-object-editor-header .dbw-back { width: 24px; height: 24px; min-height: 24px; flex-basis: 24px; box-sizing: border-box; padding: 0; border-radius: 6px; }" in styles
    assert '<section id="view-database-workbench" class="view database-workbench-view">\n  <button type="button" class="dbw-icon-button dbw-close" data-close-workbench popover="manual"' in page
    assert ".dbw-close { position: fixed; z-index: 1200; inset: auto;" in styles
    assert ".dbw-close[popover] { inset: auto; margin: 0; }" in styles
    assert 'aria-label="关闭数据工坊" title="关闭数据工坊">×</button>' in page
    assert ".dbw-structure-builder label,.dbw-structure-builder-field { display: grid; min-width: 0; grid-template-rows: 14px 34px; gap: 5px;" in styles
    assert "#shell #view-database-workbench .dbw-structure-builder :is(input,select) { height: 34px; min-height: 34px; }" in styles
    assert ".dbw-structure-builder > button { box-sizing: border-box; height: 34px; min-height: 34px; align-self: start; margin: 19px 0 0; line-height: 1; }" in styles
    assert ".dbw-structure-builder:has(#dbwStructureColumnsField:not([hidden])) { align-items: start; }" in styles
    assert ".dbw-structure-builder { display: grid; grid-template-columns: repeat(4, minmax(160px, 1fr));" in styles
    assert "$('#dbwStructureNameField').hidden = false;" in script
    assert "const name = $('#dbwStructureName').value.trim();" in script
    assert "@media (max-width: 760px)" in styles
    assert "@media (min-width: 761px) and (max-width: 1100px)" in styles
    assert 'data-object-section="indexes"' in page
    assert 'data-object-section="foreign-keys"' in page
    sections = [page.index(f'data-object-section="{name}"') for name in ("overview", "data", "columns")]
    assert sections == sorted(sections)
    assert 'data-object-section-panel="data"' in page and 'id="dbwTableDataContent"' in page
    assert 'id="dbwRefreshTableData"' in page and "function loadTableData(force = false)" in script
    assert "objectSql({name: object.detail.name, type: 'TABLE'})" in script
    assert "/jxai/apijson/manager/common-tools/r/01" in script
    assert ".dbw-table-data-content { max-height: min(65vh, 680px); min-height: 180px; overflow: auto;" in styles
    for control in ("dbwStructureKind", "dbwStructureName", "dbwStructureColumns", "dbwStructureExpression", "dbwStructureReferenceTable", "dbwStructureReferenceColumns", "dbwAddStructure", "dbwPendingStructures"):
        assert f'id="{control}"' in page
    assert 'id="dbwStructureColumnsToggle" aria-expanded="false" aria-controls="dbwStructureColumnsMenu"' in page
    assert 'id="dbwStructureColumnsMenu" role="group"' in page
    assert '<select id="dbwStructureColumns" multiple hidden' in page
    assert "$('#dbwStructureColumns').selectedOptions" in script
    assert "checkbox.type = 'checkbox'" in script and "option.selected = checkbox.checked" in script
    assert "columns.length >= 8" in script and "dbw-structure-multi-search" in script
    assert "dbw-structure-multi-options" in script
    assert ".dbw-structure-multi-menu { position: absolute; z-index: 40;" in styles
    assert ".dbw-structure-multi-options { min-height: 0; overflow: auto; }" in styles
    assert "option.hidden = !option.textContent.toLocaleLowerCase().includes(query)" in script
    assert "addStructureDraft" in script
    assert "const canEditCell = Boolean(" in script and "expandCellEditor(result, index, row, column" in script
    assert "expand.className = 'dbw-cell-expand'" in script and "td.append(expand)" in script
    assert "commitCellEdit(result, rowIndex, row, resultColumn, sourceColumn, original, input.value)" in script
    assert "padding-right: 28px;" in styles and ".dbw-cell-has-expand .dbw-cell-editor { position: absolute;" in styles
    assert 'id="modalTextarea" class="modal-textarea hidden"' in (PROJECT_ROOT / "templates/manager/overlays.html").read_text(encoding="utf-8")
    assert "objectTab: 'properties'" in script and "objectSection: 'overview'" in script
    assert "state.objectSection = sectionName" in script and "state.objectTab = tabName" in script
    assert "selectObjectSection(state.objectSection)" in script
    assert "window.managerSyntaxHighlight(detail.ddl, 'sql')" in script
    assert "add_indexes" in script and "add_constraints" in script
    assert 'data-object-section="partitions"' in page
    assert 'class="dbw-editor-highlight"' in page
    assert "managerSyntaxHighlight(value, 'sql')" in script
    assert ".dbw-editor-highlight" in styles
    assert "font: var(--dbw-editor-font-size, 12px)/1.65" in styles
    assert 'id="dbwFontSizeDown"' in page
    assert 'id="dbwFontSizeUp"' in page
    assert "state.editorFontSize - 1" in script
    assert "state.editorFontSize + 1" in script
    assert 'id="dbwQuerySplitter"' in page
    assert "addEventListener('pointerdown'" in script
    assert "addEventListener('pointermove'" in script
    assert ".dbw-query-splitter" in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench .dbw-result-table tr:nth-child(odd) td { background: #172235; }' in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench .dbw-result-table tr:nth-child(even) td { background: #1d2b40; }' in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench .dbw-result-panel { background: #172235; }' in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench .dbw-filter-wrap input { border-color: #2c3d54; color: #d6e0ee; background: #101a2b; }' in styles
    assert "--panel: var(--dbw-dark-panel);" in styles
    assert "--text: var(--dbw-dark-text);" in styles
    assert '#shell[data-theme="ocean"] #view-database-workbench { --dbw-accent: #08766f; }' in styles
    assert '#shell[data-theme="white"] #view-database-workbench { --dbw-accent: #0b7273; }' in styles
    assert '#shell[data-theme="aurora"] #view-database-workbench { --dbw-accent: #3b78c6; }' in styles
    assert ".dbw-run-button { border-color: color-mix(in srgb, var(--dbw-accent) 28%, var(--line)); color: var(--dbw-accent); background: color-mix(in srgb, var(--dbw-accent) 8%, var(--panel)); box-shadow: none; }" in styles
    assert "minmax(180px, var(--dbw-editor-pane-height, 1.08fr)) 9px minmax(150px, 1fr)" in styles
    assert "const minimumEditor = mobile ? 240 : narrow ? 200 : 180;" in script
    assert "const minimumResult = mobile ? 220 : narrow ? 170 : 150;" in script
    assert "Math.min(900, available)" not in script
    assert '#shell .dbw-editor-highlight [class^="syntax-token-"] { font-weight: inherit; font-style: inherit; }' in styles
    assert 'font-feature-settings: "liga" 0' in styles
    assert "#shell .dbw-editor-highlight,#shell .dbw-editor-body textarea" in styles
    assert "#shell #view-database-workbench .dbw-editor-body textarea { z-index: 2; resize: none; color: transparent !important; background: transparent !important; caret-color: var(--dbw-accent); -webkit-text-fill-color: transparent !important; outline: 0; }" in styles
    assert "#shell #view-database-workbench #dbwSql::selection { color: transparent !important; -webkit-text-fill-color: transparent !important; background: rgba(250, 204, 21, .42); }" in styles
    assert "/jxai/apijson/manager/r/01" in script
    assert "/jxai/apijson/manager/common-tools/r/01" in script
    assert "selectionStart !== textarea.selectionEnd" in script
