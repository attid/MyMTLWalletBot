# webapp-sign-once: Webapp: one-time signing without storing the key

## Context

On `/sign`, when no stored key maps to the transaction wallet, the user has
only two options: «Добавить ключ» (stores the key encrypted in the browser via
`/import`) or «Показать XDR» (manual signing). The owner wants a third option:
**one-time signing** — paste a secret key, sign this transaction, and do not
store the key or the wallet → signer mapping on the device.

Signing is fully client-side: `doSign()` in `webapp/templates/sign.html`
signs in the browser with `StellarSdk` and POSTs only the signed XDR to
`POST /api/tx/{tx_id}/sign`. The secret key never reaches the server, so no
backend change is needed.

Decisions confirmed by the owner:

- The «Sign once» button appears in both the "no key" section and the
  key-selector section (other keys stored, but a different key is needed).
- If the address derived from the pasted key differs from the transaction
  wallet — warn, but do not block; the user decides.

## Files/Directories To Change

- `webapp/templates/sign.html` — «Sign once» button in `no-key-section` and
  `key-selector-section`, secret-key prompt, `signOnce` JS flow; `doSign()`
  gets a `persistMapping` flag to skip `CryptoStorage.setWalletSigner()`.
- `webapp/static/js/i18n.js` — new `sign.sign_once_*` keys (ru + en).
- `bot/tests/other/test_webapp_sign_template.py` (new) — template/i18n
  contract test following `bot/tests/other/test_webapp_decode_template.py`.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Да, пути разрешаю. Да, согласен, что пусть будет оба сценария и 3.3. Да,
> давай ничего не блокировать, пусть пользователь уже решает.» — on the
> proposed paths: `webapp/templates/sign.html`,
> `webapp/static/js/i18n.js`, `bot/tests/other/test_webapp_sign_template.py`,
> `docs/exec-plans/`.

## Change Plan

1. [x] `webapp/static/js/i18n.js`: add ru/en keys `sign.btn_sign_once`,
       `sign.sign_once_title`, `sign.sign_once_hint`,
       `sign.sign_once_invalid_key`, `sign.sign_once_address_mismatch`.
2. [x] `webapp/templates/sign.html`: add «Sign once» button to
       `no-key-section` and `key-selector-section`; add the secret-key prompt
       (password input + visibility toggle + mismatch warning + Confirm /
       Cancel).
3. [x] `webapp/templates/sign.html`: `openSignOnce()`, `cancelSignOnce()`,
       `toggleSignOnceKeyVisibility()`, `submitSignOnce()` — validate format
       (S, 56 chars), derive public key, show a non-blocking warning on
       address mismatch, sign via `doSign(secretKey, publicKey,
       { persistMapping: false })`; clear the input after submit/cancel;
       global Enter handler skips while the prompt is open.
4. [x] Add `bot/tests/other/test_webapp_sign_template.py`.
5. [x] Run `just check-fast` (lint + test-fast + arch-test) — 782 passed,
       boundary/docs/scope-lock checks green.

## Risks / Open Questions

- The pasted secret key lives in the DOM/JS memory only while the prompt is
  open; it is cleared on submit and on cancel and is never written to
  `CryptoStorage`.
- Manual browser check on a real Telegram client is still pending (owner).

## Verification

- `uv run pytest bot/tests/other/test_webapp_sign_template.py`
- `just check-fast`
- Manual: open `/sign?tx=...&lang=ru` without a stored key → «Подписать
  разово» visible; same inside the key selector; prompt opens; wrong key
  format → toast; mismatched address → warning, Confirm stays enabled; valid
  key → «Транзакция подписана»; no new entry in `CryptoStorage` afterwards.
