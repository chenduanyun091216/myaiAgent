from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_non_table_object_scripts_group_actions_on_the_right():
    page = (ROOT / "templates/manager/database-workbench.html").read_text(encoding="utf-8")
    styles = (ROOT / "static/manager/database-workbench/database-workbench.css").read_text(encoding="utf-8")
    script = (ROOT / "static/manager/database-workbench/database-workbench.js").read_text(encoding="utf-8")

    assert 'id="dbwDdlActions" class="dbw-ddl-actions"' in page
    assert "$('#dbwDdlToolbar').classList.toggle('is-actions-right', !isTable)" in script
    assert ".dbw-ddl-toolbar.is-actions-right .dbw-ddl-actions" in styles
