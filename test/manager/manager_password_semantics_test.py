from pathlib import Path


APP_CONFIG_SCRIPT = Path(__file__).parents[2] / "static" / "manager" / "app-config.js"


def test_cookie_key_is_masked_without_password_field_semantics():
    source = APP_CONFIG_SCRIPT.read_text(encoding="utf-8")

    assert 'id="appCookieKey" type="password"' not in source
    assert 'id="appCookieKey" type="text" autocomplete="off" spellcheck="false" style="-webkit-text-security:disc"' in source
    assert "input.type=visible?'text':'password'" not in source
    assert "input.style.webkitTextSecurity=visible?'none':'disc'" in source


def test_bda_req_spell_key_is_editable_and_masked_in_interface_security():
    source = APP_CONFIG_SCRIPT.read_text(encoding="utf-8")

    assert 'id="appBdaReqSpellKey" type="text"' in source
    assert 'id="toggleBdaReqSpellKey"' in source
    assert "bda_req_spell_aes_key:$('appBdaReqSpellKey').value" in source
    assert "cfg.bda_req_spell_aes_key" in source
