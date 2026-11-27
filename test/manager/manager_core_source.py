from pathlib import Path


ROOT = Path(__file__).parents[2]


def manager_core_source():
    return "\n".join((
        (ROOT / "static/manager/manager-core-base.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/workbench.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/vector/documents-ui.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/dashboard/usage-chart.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/dashboard/data.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/markdown.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/message-actions.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/renderer.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/attachments.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/templates/listing.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/sessions.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/generation.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/appearance.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/navigation-controller.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/manager-core.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/vector/page-bindings.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/dashboard/overview.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/controller-bindings.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/presentation.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/app-config/view.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/session-bootstrap.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/vector/permissions.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/app-config.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/vector/import.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/templates/editor.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/templates/actions.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/help/documents.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/chat/references.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/dashboard/usage-bubbles.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/navigation-layout.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/account-avatar.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/users/listing.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/users/actions.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/data-management/import.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/data-management/strategies.js").read_text(encoding="utf-8"),
        (ROOT / "static/manager/button-icons.js").read_text(encoding="utf-8"),
    ))
