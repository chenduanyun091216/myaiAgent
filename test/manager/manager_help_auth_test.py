from pathlib import Path
from unittest.mock import patch


SESSION_SCRIPT = Path(__file__).parents[2] / "static" / "manager" / "session-bootstrap.js"
WORKBENCH_SCRIPT = Path(__file__).parents[2] / "static" / "manager" / "api-docs" / "api-docs.js"
HELP_SCRIPT = Path(__file__).parents[2] / "static" / "manager" / "help" / "documents.js"
NAVIGATION_SCRIPT = Path(__file__).parents[2] / "static" / "manager" / "navigation-controller.js"
MANAGER_SCRIPTS_TEMPLATE = Path(__file__).parents[2] / "templates" / "manager" / "scripts.html"


def test_help_documents_load_only_after_authenticated_shell_is_shown():
    source = SESSION_SCRIPT.read_text(encoding="utf-8")
    navigation = NAVIGATION_SCRIPT.read_text(encoding="utf-8")
    show_shell = source[source.index("function showShell"):source.index("async function checkLogin")]
    init_workbench = WORKBENCH_SCRIPT.read_text(encoding="utf-8")
    help_script = HELP_SCRIPT.read_text(encoding="utf-8")
    scripts_template = MANAGER_SCRIPTS_TEMPLATE.read_text(encoding="utf-8")

    assert "loadManagerHelpDocuments();" not in show_shell
    assert "if(name==='tools')window.selectManagerDocumentationTab?.(documentationTab);" in navigation
    assert "if (tab === 'help') loadManagerHelpDocuments();" in init_workbench
    assert "if (!managerCanAccessPermission(managerDocumentationPermission(tab))) return;" in init_workbench
    assert "async function loadManagerHelpDocuments()" in help_script
    assert scripts_template.index("manager-core.js") < scripts_template.index("help/documents.js")


def test_help_routes_require_the_existing_help_permission():
    from views import manager_view

    class Request:
        query_params = {}

    for menus, status in ((None, 401), (['tools'], 403), (['help'], 200)):
        user = None if menus is None else {'status': 'approved', 'allowed_menus': menus}
        with patch.object(manager_view, '_logged_in_user', return_value=user):
            assert manager_view.manager_readme(Request()).status_code == status
            documents = manager_view.manager_readme_documents(Request(), {})
        if status == 200:
            assert documents['default'] in documents['documents']
        else:
            assert documents.status_code == status


def test_help_routes_list_user_guides_and_exclude_development_archive():
    from views import manager_view

    class Request:
        query_params = {}

    user = {'status': 'approved', 'allowed_menus': ['help']}
    docs = Path(manager_view.Config.BASE_DIR) / 'docs'
    with patch.object(manager_view, '_logged_in_user', return_value=user):
        result = manager_view.manager_readme_documents(Request(), {})
        assert result['default'] == result['documents'][0] == '01-系统简介.md'
        assert len(list((docs / 'development').glob('*.md'))) == 24
        assert result['documents'] == sorted(path.name for path in docs.glob('*.md'))
        assert manager_view.manager_readme(Request()).body.decode().startswith('# 系统简介')
        for name in result['documents']:
            request = Request()
            request.query_params = {'name': name}
            assert manager_view.manager_readme(request).status_code == 200
        for name in ('01-readme.md', 'development/01-readme.md'):
            request = Request()
            request.query_params = {'name': name}
            assert manager_view.manager_readme(request).status_code in (400, 404)
