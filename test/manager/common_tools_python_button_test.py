from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_python_run_button_has_compact_spacing_and_centered_label():
    template = (PROJECT_ROOT / "templates" / "manager" / "common-tools.html").read_text(encoding="utf-8")
    styles = (PROJECT_ROOT / "static" / "manager" / "common-tools" / "common-tools.css").read_text(encoding="utf-8")

    assert 'id="commonToolsRunPython" class="small-btn" type="button"><svg class="common-tools-python-run-icon"' in template
    assert '<span class="common-tools-python-run-label">执行Python</span></button>' in template
    assert "height: 24px !important; min-height: 24px !important; padding: 0 7px !important; line-height: 12px !important;" in styles
    assert "position: relative; top: .5px;" in styles
    assert "align-items: center; justify-content: center; gap: 4px;" in styles
    assert "common-tools-python-run-icon { display: block; width: 12px; height: 12px; flex: 0 0 12px;" in styles
