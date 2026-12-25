import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SIGN_TEMPLATE = PROJECT_ROOT / "webapp" / "templates" / "sign.html"
I18N_SCRIPT = PROJECT_ROOT / "webapp" / "static" / "js" / "i18n.js"


def _function_body(source: str, name: str) -> str:
    match = re.search(
        rf"(?:async )?function {name}\([^)]*\) {{\n(.*?)\n}}", source, re.DOTALL
    )
    assert match, f"function {name}() not found in sign.html"
    return match.group(1)


def test_sign_template_offers_one_time_signing_in_both_keyless_sections() -> None:
    template = SIGN_TEMPLATE.read_text(encoding="utf-8")

    no_key_section = template.split('id="no-key-section"')[1].split("<!-- XDR")[0]
    key_selector = template.split('id="key-selector-section"')[1].split(
        "<!-- Вариант 3"
    )[0]

    assert 'id="btn-sign-once"' in no_key_section
    assert 'onclick="openSignOnce()"' in no_key_section
    assert 'id="btn-sign-once-selector"' in key_selector
    assert 'onclick="openSignOnce()"' in key_selector

    # The prompt holds the key in memory only: cleared on open and on cancel.
    assert 'id="sign-once-key-input"' in template
    assert 'id="sign-once-warning"' in template
    assert 'id="btn-submit-sign-once"' in template
    assert "onkeydown=\"if(event.key==='Enter') submitSignOnce()\"" in template


def test_sign_once_never_persists_key_or_signer_mapping() -> None:
    template = SIGN_TEMPLATE.read_text(encoding="utf-8")

    submit = _function_body(template, "submitSignOnce")
    assert "await doSign(secretKey, publicKey, { persistMapping: false })" in submit
    # The key is wiped from the DOM after the signing attempt.
    assert 'input.value = ""' in submit

    do_sign = _function_body(template, "doSign")
    assert "if (persistMapping) {" in do_sign
    assert (
        "CryptoStorage.setWalletSigner(txData.wallet_address, signerAddress)"
        in (do_sign.split("if (persistMapping) {")[1].split("}")[0])
    )

    for name in (
        "openSignOnce",
        "cancelSignOnce",
        "toggleSignOnceKeyVisibility",
        "onSignOnceKeyInput",
        "submitSignOnce",
    ):
        assert "CryptoStorage.saveKey" not in _function_body(template, name)


def test_sign_once_address_mismatch_warns_without_blocking() -> None:
    template = SIGN_TEMPLATE.read_text(encoding="utf-8")

    on_input = _function_body(template, "onSignOnceKeyInput")
    assert "publicKey !== txData.wallet_address" in on_input
    assert 'showElement("sign-once-warning")' in on_input
    assert 'hideElement("sign-once-warning")' in on_input
    # Mismatch only toggles the warning; it never disables the submit button.
    assert "disabled" not in on_input


def test_sign_once_labels_exist_in_russian_and_english() -> None:
    i18n = I18N_SCRIPT.read_text(encoding="utf-8")

    for key in (
        "sign.btn_sign_once",
        "sign.sign_once_title",
        "sign.sign_once_hint",
        "sign.sign_once_invalid_key",
        "sign.sign_once_address_mismatch",
    ):
        assert i18n.count(f'"{key}"') == 2
