import re
from pathlib import Path

from test.manager.manager_core_source import manager_core_source


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SIDEBAR_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "sidebar.html"
MANAGER_SCRIPT = PROJECT_ROOT / "static" / "manager" / "manager-core.js"
MANAGER_STYLES = PROJECT_ROOT / "templates" / "manager" / "styles.html"
MANAGER_OVERLAYS = PROJECT_ROOT / "templates" / "manager" / "overlays.html"
MANAGER_CSS = PROJECT_ROOT / "static" / "manager" / "shared" / "manager-enterprise.css"
DASHBOARD_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "dashboard-v2.html"
AUTH_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "auth.html"
DEPENDENCIES_HEAD_TEMPLATE = PROJECT_ROOT / "templates" / "manager" / "dependencies-head.html"
COMMON_TOOLS_SCRIPT = PROJECT_ROOT / "static" / "manager" / "common-tools" / "common-tools.js"
COMMON_TOOLS_CSS = PROJECT_ROOT / "static" / "manager" / "common-tools" / "common-tools.css"
NAVIGATION_CONTROLLER = PROJECT_ROOT / "static" / "manager" / "navigation-controller.js"
NAVIGATION_LAYOUT = PROJECT_ROOT / "static" / "manager" / "navigation-layout.js"


def test_dashboard_quick_cards_match_project_workbench_order_and_destinations():
    source = DASHBOARD_TEMPLATE.read_text(encoding="utf-8")
    quick_grid = source.split('<div class="dashboard-v2-shortcut-grid">', 1)[1].split("</div>", 1)[0]

    assert [quick_grid.index(f'data-open="{view}"') for view in ("chat", "workflow", "knowledge-base", "data-distribution")] == sorted(
        quick_grid.index(f'data-open="{view}"') for view in ("chat", "workflow", "knowledge-base", "data-distribution")
    )
    assert "知识库</strong>" in quick_grid
    assert "集中检索和分享团队知识" in quick_grid
    assert "管理向量数据库" not in quick_grid


def test_username_length_hint_only_appears_on_registration_and_user_creation():
    auth = AUTH_TEMPLATE.read_text(encoding="utf-8")
    script = manager_core_source()
    login_form = auth.split('<form id="loginForm">', 1)[1].split("</form>", 1)[0]
    registration_form = auth.split('<form id="registerForm">', 1)[1].split("</form>", 1)[0]
    create_user_form = script.split("form.className='user-create-form';form.innerHTML=", 1)[1].split(";card.querySelector", 1)[0]

    assert '<label for="loginUsername">用户名</label>' in login_form
    assert "最多 64 字符" not in login_form
    assert '<label for="registerUsername">用户名（最多64字符）</label>' in registration_form
    assert 'maxlength="64"' in registration_form
    assert "用户名（最多64字符）" in create_user_form
    assert 'maxlength=\"64\"' in create_user_form


def test_user_creation_dialog_actions_have_matching_widths():
    styles = MANAGER_STYLES.read_text(encoding="utf-8")

    assert '#modal:has(.user-create-form) .modal-actions #modalCancel,' in styles
    assert '#modal:has(.user-create-form) .modal-actions #modalOk { box-sizing:border-box; width:64px; min-width:64px; height:28px; min-height:28px;' in styles


def test_manager_sidebar_exposes_five_collapsible_navigation_groups():
    source = SIDEBAR_TEMPLATE.read_text(encoding="utf-8")

    for group_name, label in (
        ("dashboard", "工作台"),
        ("ai-workspace", "AI工作区"),
        ("knowledge-assets", "知识资产"),
        ("development-operations", "开发运维"),
        ("management", "管理"),
    ):
        assert f'data-nav-group="{group_name}"' in source
        assert f"<span>{label}</span>" in source
    assert source.count('class="nav-label nav-group-toggle"') == 5
    assert source.count('class="nav-group-items"') == 5


def test_manager_navigation_auto_collapse_uses_reverse_group_priority():
    script = manager_core_source()
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert "const managerNavGroupCollapseOrder=['management','development-operations','knowledge-assets','ai-workspace'];" in script
    assert "nav.scrollHeight>nav.clientHeight+1" in script
    assert "#managerNav .nav-group-toggle" in script
    assert "#shell .nav .nav-group.is-collapsed > .nav-group-items { display: none; }" in css


def test_manager_background_transparency_uses_theme_defaults():
    script = manager_core_source()
    overlays = MANAGER_OVERLAYS.read_text(encoding="utf-8")

    assert "const managerBackgroundTransparencyDefaults={ocean:50,white:0,aurora:50,midnight:50};" in script
    assert 'id="backgroundTransparencyValue" for="backgroundTransparency">50%</output>' in overlays
    assert 'id="backgroundTransparency" type="range" min="0" max="100" step="1" value="50"' in overlays


def test_topbar_uses_click_to_open_single_group_menu():
    script = manager_core_source()
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert "forEach(group=>setManagerNavGroupCollapsed(group,next==='topbar'))" in script
    assert "if($('shell').dataset.layout==='topbar'&&!collapsed)" in script
    assert "event.key!=='Escape'" in script
    assert "#shell[data-layout=\"topbar\"] .nav-group:not(.is-collapsed) > .nav-group-items" in css
    assert "#shell[data-layout=\"topbar\"] .nav-group-items > button[data-view]" in css


def test_topbar_settings_and_logout_are_icon_only_with_centered_icons():
    sidebar = SIDEBAR_TEMPLATE.read_text(encoding="utf-8")
    css = MANAGER_CSS.read_text(encoding="utf-8")
    action_rules = re.findall(r'^#shell\[data-layout="topbar"\] \.sidebar-actions button \{([^}]+)\}', css, re.M)

    assert 'aria-label="系统设置"' in sidebar
    assert 'aria-label="退出登录"' in sidebar
    assert sidebar.count('class="sidebar-action-label"') == 2
    assert any("display: grid;" in rule and "place-items: center;" in rule for rule in action_rules)
    assert '#shell[data-layout="topbar"] .sidebar-action-label { display: none; }' in css


def test_collapsed_rail_hides_settings_label_and_keeps_icon():
    css = MANAGER_CSS.read_text(encoding="utf-8")
    styles = MANAGER_STYLES.read_text(encoding="utf-8")

    assert '#shell[data-nav="collapsed"]:not([data-layout="topbar"]) .settings-btn .sidebar-action-label { display: none; }' in css
    icon_rule = css.split('#shell[data-nav="collapsed"]:not([data-layout="topbar"]) .settings-btn > span[aria-hidden="true"] {', 1)[1].split("}", 1)[0]
    assert "color: inherit;" in icon_rule
    assert '.settings-btn span { margin-right:5px; }' in styles
    assert '.settings-btn span { margin-right:5px; color:#8fc2ff; }' not in styles


def test_collapsed_navigation_shows_a_positioned_tooltip_on_hover_and_focus():
    layout = NAVIGATION_LAYOUT.read_text(encoding="utf-8")
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert "item.dataset.navTooltip=label" in layout
    assert "document.addEventListener('pointerover'" in layout
    assert "document.addEventListener('focusin'" in layout
    assert "button.setAttribute('aria-describedby','managerNavTooltip')" in layout
    assert "#managerNavTooltip[hidden] { display: none; }" in css


def test_topbar_stays_compact_and_keeps_last_menu_within_the_viewport():
    styles = MANAGER_STYLES.read_text(encoding="utf-8")
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert '#shell[data-layout="topbar"] { grid-template-columns:1fr; grid-template-rows:60px minmax(0,1fr); }' in styles
    assert '#shell[data-layout="topbar"] .sidebar { grid-row:1; height:60px; min-width:0; flex-direction:row; align-items:center; padding:6px 22px; gap:22px; }' in styles
    assert "@media (min-width: 761px) and (max-width: 1200px)" in css
    assert '#shell[data-layout="topbar"] .nav-group:last-child > .nav-group-items {' in css
    assert "right: 0;\n        left: auto;" in css


def test_opening_database_workbench_from_data_management_keeps_that_menu_selected():
    navigation = NAVIGATION_CONTROLLER.read_text(encoding="utf-8")
    scripts = (PROJECT_ROOT / "templates" / "manager" / "scripts.html").read_text(encoding="utf-8")
    workbench = (PROJECT_ROOT / "templates" / "manager" / "database-workbench.html").read_text(encoding="utf-8")

    assert "name==='database-workbench'?'data-distribution'" in navigation
    assert "if(name==='database-workbench'&&!managerDatabaseWorkbenchOpen&&(previousView?.id==='view-data-distribution'||previousView?.id==='view-common-tools'))managerDatabaseWorkbenchReturnView=previousView?.id==='view-data-distribution'?'data-distribution':'common-tools'" in navigation
    assert "[data-close-workbench]" in navigation
    assert "data-close-workbench" in workbench
    assert "navigation-controller.js?v=20261028-workbench-persist-01-20261029-common-tools-navigation-01-return-origin-01-manager-cache-01-chat-reentry-01-app-config-category-tabs-01-20261104-data-management-permission-routing-01-data-workbench-permission-namespace-01" in scripts


def test_database_workbench_keeps_its_temporary_navigation_behavior():
    navigation = NAVIGATION_CONTROLLER.read_text(encoding="utf-8")
    switch_view = navigation.split("function switchView(", 1)[1].split("\nasync function showShell", 1)[0]

    assert "let managerDatabaseWorkbenchOpen=false;" in navigation
    assert "if(name==='database-workbench')managerDatabaseWorkbenchOpen=true;" in navigation
    assert "if(managerDatabaseWorkbenchOpen&&name==='data-distribution')name='database-workbench';" in navigation
    assert "if(name==='database-workbench'&&!managerDatabaseWorkbenchOpen&&(previousView?.id==='view-data-distribution'||previousView?.id==='view-common-tools'))" in switch_view
    assert "if(managerDatabaseWorkbenchOpen&&name==='common-tools')name='database-workbench';" not in navigation
    assert "if(managerDatabaseWorkbenchOpen&&name==='common-tools')managerDatabaseWorkbenchOpen=false;" not in switch_view
    assert "button.onclick=event=>{managerDatabaseWorkbenchOpen=false;switchView(managerDatabaseWorkbenchReturnView,true,event);}" in navigation
    assert "navigation-controller.js?v=20261028-workbench-persist-01-20261029-common-tools-navigation-01-return-origin-01-manager-cache-01-chat-reentry-01-app-config-category-tabs-01-20261104-data-management-permission-routing-01-data-workbench-permission-namespace-01" in (
        PROJECT_ROOT / "templates" / "manager" / "scripts.html"
    ).read_text(encoding="utf-8")


def test_database_query_and_workbench_permissions_follow_their_current_menu_groups():
    navigation = NAVIGATION_CONTROLLER.read_text(encoding="utf-8")
    roles = (PROJECT_ROOT / "static" / "manager" / "users" / "roles.js").read_text(encoding="utf-8")

    assert "'data-distribution':['data-distribution:scheduler','data-distribution:distribution','data-distribution:integration','data-distribution:import','data-distribution:query','data-distribution:sql2api']" in navigation
    assert "'common-tools':['common-tools:aes','common-tools:json','common-tools:compare','common-tools:python']" in navigation
    assert "'common-tools':['common-tools:database','data-distribution:query','common-tools:aes','common-tools:json','common-tools:compare','common-tools:python']" in roles
    assert "['data-distribution:database-workbench','数据工坊'" not in roles
    assert "name==='database-workbench'?'data-distribution:query':name" in navigation


def test_manager_collapsed_navigation_flattens_groups_into_one_icon_list():
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert '#shell[data-nav="collapsed"]:not([data-layout="topbar"]) .nav-group {\n        display: contents;\n    }' in css
    assert '#shell[data-nav="collapsed"]:not([data-layout="topbar"]) .nav .nav-label {\n        display: none;\n    }' in css


def test_user_management_stays_inside_management_group_for_non_admins():
    script = manager_core_source()

    assert "applyManagerRoleMenus();" in script
    assert "$('usersNav').classList.remove('hidden')" not in script
    assert "#usersNav.hidden{display:flex!important}" not in script
    assert "if(managerCurrentUser&&!managerHasFullMenuAccess()&&name==='management')continue;" in script


def test_admin_user_creation_uses_registration_fields_and_encrypted_credentials():
    script = manager_core_source()
    users = (PROJECT_ROOT / "templates" / "manager" / "users.html").read_text(encoding="utf-8")
    auth = (PROJECT_ROOT / "templates" / "manager" / "auth.html").read_text(encoding="utf-8")

    assert 'id="addUser"' in users
    assert "$('addUser').hidden=false;setManagerPermission($('addUser'),admin,'无权新增用户，仅管理员可操作');" in script
    assert "api('/jxai/apijson/manager/users',{method:'POST'" in script
    assert "encryptManagerCredentials(values.username,values.password)" in script
    for field in ("username", "password", "full_name", "organization", "application_reason"):
        assert f'name="{field}"' in auth
        assert f'name="{field}"' in script


def test_user_management_has_password_confirmation_search_status_and_avatar_contracts():
    script = manager_core_source()
    users = (PROJECT_ROOT / "templates" / "manager" / "users.html").read_text(encoding="utf-8")
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert 'id="userSearch"' in users
    assert 'value="approved">在用' in users
    assert 'value="disabled">停用' in users
    assert '<th>头像</th>' in users
    assert "current_credentials" in script
    assert "password_confirm" in script
    assert "user-list-avatar" in script and ".user-list-avatar" in css
    assert "user?.avatar_mode==='preset'&&user.avatar_preset" in script
    assert "user-list-avatar${source?'':' manager-user-avatar-default'}" in script
    assert 'data-edit-user-avatar="${escapeHtml(user.username)}"' in script
    assert "Promise.resolve(window.editUserAvatar?.(button.dataset.editUserAvatar||undefined)).then(()=>loadUsers())" in script
    assert "#view-users .user-list-avatar.manager-user-avatar-default" in css


def test_manager_views_keep_state_and_load_data_only_on_first_visit():
    script = manager_core_source()
    switch_view = script.split("function switchView(name, updateHistory=true, event=null, documentationTab=null) {", 1)[1].split("\nfunction showShell", 1)[0]

    assert "const managerVisitedViews=new Set();" in script
    assert "const firstVisit=!managerVisitedViews.has(name);" in switch_view
    assert "document.querySelectorAll('.view').forEach(view=>view.classList.toggle('active',view.id===activeViewId));" in switch_view
    assert "if(!firstVisit)return;" in switch_view
    assert "managerVisitedViews.add(name);" in switch_view
    assert "if(name==='files'&&typeof loadFileManager==='function'&&(!managerVisitedViews.has(name)||window.managerFilesDirty||Date.now()-(window.managerFilesLoadedAt||0)>15000))loadFileManager();" in switch_view
    assert "if(firstVisit&&name==='agent-studio'&&typeof loadAgentStudio==='function')loadAgentStudio();" in switch_view
    assert "if(name==='workflow')window.loadManagerWorkflow?.().catch" in switch_view
    assert "if(name==='tools')window.selectManagerDocumentationTab?.(documentationTab);" in switch_view
    show_shell = script.split("async function showShell(user)", 1)[1].split("async function checkLogin", 1)[0]
    assert "loadManagerHelpDocuments()" not in show_shell
    assert "switchDataManagementTab('scheduler');loadDataDistribution();" in switch_view
    assert "managerVisitedViews.clear();" in script


def test_manager_startup_defers_noncritical_work_until_after_first_paint_or_view_entry():
    script = manager_core_source()
    dependencies = DEPENDENCIES_HEAD_TEMPLATE.read_text(encoding="utf-8")
    switch_view = script.split("function switchView(name, updateHistory=true, event=null, documentationTab=null) {", 1)[1].split("\nfunction showShell", 1)[0]
    show_shell = script.split("async function showShell(user)", 1)[1].split("async function checkLogin", 1)[0]

    assert "if(name==='chat'&&typeof initManagerChat==='function'&&managerCurrentUser)Promise.resolve(initManagerChat(managerCurrentUser.username)).catch" in switch_view
    assert switch_view.index("initManagerChat(managerCurrentUser.username)") < switch_view.index("if(!firstVisit)return;"), 'chat re-entry retries an unsuccessful initial load'
    assert "loadDashboard();" not in show_shell
    assert "initManagerChat(user.username);" not in show_shell
    assert "loadAppConfig();" not in show_shell
    assert "api('/jxai/apijson/manager/user-display-names').then" in show_shell
    assert "window.requestIdleCallback(decorateInitialManagerActions,{timeout:1200})" in script
    assert '<script defer src="https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js"></script>' in dependencies
    assert '<script defer src="https://cdnjs.cloudflare.com/ajax/libs/mammoth/1.6.0/mammoth.browser.min.js"></script>' in dependencies


def test_aes_editors_reuse_common_editor_header_and_fill_remaining_card_height():
    script = COMMON_TOOLS_SCRIPT.read_text(encoding="utf-8")
    css = COMMON_TOOLS_CSS.read_text(encoding="utf-8")

    assert "bar.className = 'common-tools-editor-bar'" in script
    assert "status.textContent = '自动识别JSON / Python / SQL'" in script
    assert ".common-tools-auto-code-editor { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; }" in css
    assert ".common-tools-auto-code-editor .common-tools-editor-body { flex: 1 1 auto; height: auto; min-height: 0; }" in css


def test_manager_navigation_uses_query_routes_and_browser_history():
    script = manager_core_source()
    scripts_template = (PROJECT_ROOT / "templates" / "manager" / "scripts.html").read_text(encoding="utf-8")

    assert scripts_template.index("navigation-controller.js") < scripts_template.index("manager-core.js")
    assert "function managerViewFromUrl()" in script
    assert "url.searchParams.set('view',name)" in script
    assert "history.pushState({managerView:name},'',url)" in script
    assert "window.addEventListener('popstate'" in script
    assert "switchView(managerViewFromUrl(),false)" in script


def test_manager_collection_owner_labels_reuse_the_collection_list_response():
    script = manager_core_source()
    load_collections = script.split("async function loadCollections(openPersonal=false)", 1)[1].split("\n", 1)[0]

    assert "data-manager-option-label=\"${label}\"" in load_collections
    assert "data-manager-option-badge=\"${escapeHtml(owner)}\"" in load_collections
    assert "创建用户：" not in load_collections
    assert "refreshOwnerLabels" not in script
    assert "refreshCollectionOwnerMap" not in script
    assert "ownerDisplayObserver=new MutationObserver(syncCurrentCollectionOwnerBadge)" in script


def test_dynamic_button_observation_is_consolidated_and_chat_scoped():
    script = manager_core_source()

    assert script.count("observe(document.body,{childList:true,subtree:true})") == 1
    assert "managerChatStreamBindingRoot=document.querySelector('#view-chat')" in script


def test_manager_help_stacks_navigation_above_content_on_narrow_screens():
    styles = (PROJECT_ROOT / "static/manager/api-docs/api-docs.css").read_text(encoding="utf-8")

    assert ".readme-layout{display:block;overflow:visible}" in styles
    assert ".help-doc .chat-table-scroll{width:100%;max-width:100%;box-sizing:border-box;overflow-x:auto}" in styles


def test_manager_app_config_and_runtime_logs_use_role_tab_permissions():
    script = NAVIGATION_CONTROLLER.read_text(encoding="utf-8")

    assert "'app-config':['system:app-config','system:runtime-logs','system:announcements']" in script
    assert "[data-manager-app-config-tab]" in script
    assert "tab.dataset.managerAppConfigTab!==undefined" in script
    assert "if(!tab)return null;" in script
    assert "function managerCanAccessPermission(permission" in script
    assert "if(managerCurrentUser&&(!roleTarget" in script
    assert "window.showManagerPermissionToast?.('当前角色用户无权访问此功能！',event);return false;" in script
    assert "if(name==='app-config'&&managerCanAccessPermission('system:app-config')&&typeof loadAppConfig==='function')loadAppConfig();" in script


def test_manager_selected_navigation_uses_theme_specific_contrast():
    css = MANAGER_CSS.read_text(encoding="utf-8")

    assert '#shell[data-theme="ocean"] .nav button.active,\n#shell[data-theme="midnight"] .nav button.active {\n    color: #ffe66d;\n    background: #ffffff0d;\n}' in css
    assert '#shell[data-theme="white"] .nav button.active {\n    color: #0f766e;\n    background: #e6f7f3;\n    border-color: #c6e9df;\n}' in css


def test_manager_permission_nav_hint_is_not_dimmed_by_parent_opacity():
    css = MANAGER_CSS.read_text(encoding="utf-8")
    selector = '#shell #managerNav button[data-manager-permission-denied="true"]'
    nav_button = css.split(selector + " {", 1)[1].split(selector + "::before", 1)[0]

    assert selector + "::before" in css
    assert "opacity: .72;" not in nav_button
