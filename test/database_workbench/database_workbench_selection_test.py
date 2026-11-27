import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_database_workbench_selection_uses_highlight_layer_text_only():
    styles = (PROJECT_ROOT / "static/manager/database-workbench/database-workbench.css").read_text(encoding="utf-8")
    manager = (PROJECT_ROOT / "templates/manager/index.html").read_text(encoding="utf-8")

    assert "#shell #view-database-workbench #dbwSql::selection { color: transparent !important; -webkit-text-fill-color: transparent !important; background: rgba(250, 204, 21, .42); }" in styles
    assert '#shell #view-database-workbench .dbw-editor-body textarea::selection' not in styles
    assert "#shell #view-database-workbench #dbwAiSqlQuestion::selection { color: var(--text); -webkit-text-fill-color: currentColor; background: rgba(250, 204, 21, .42); }" in styles
    assert '#shell[data-theme="midnight"] #view-database-workbench #dbwSql::selection' in styles
    assert '#shell[data-theme="midnight"] .dbw-editor-body textarea::selection' not in styles
    assert re.search(r"database-workbench\.css\?v=[\w-]+", manager)
