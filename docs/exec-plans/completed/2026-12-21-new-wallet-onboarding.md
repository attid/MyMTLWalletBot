# new-wallet-onboarding: New wallet onboarding: batched trustlines, deferred notifier subscription, language from language_code

## Context

Production log 2026-12-21 07:43 UTC (user 623960206): `/start` of a new user took
~33 s (1 `create_account` + 4 separate `change_trust` transactions). During that time
the notifier delivered 5 "new operation" messages straight into the chat. The
language picker was rendered by editing the last notification; the next notification
made its buttons stale and `CheckOldButtonCallbackMiddleware` wiped them
("Old button =("). A second `/start` never offered the picker again because
`language="en"` is stored at registration.

Owner decisions (2026-12-21):

- Trustlines in ONE transaction (2 transactions total for a free wallet).
- Notifier subscription only after the user reaches a rendered screen, not a
  deferred task and not inside `ensure_provisioned`.
- Default language from `from_user.language_code`; unsupported or absent → `en`.
- No notification-hold extension before subscribing.
- `sync_subscriptions` and its call sites stay untouched.

## Files/Directories To Change

- `bot/infrastructure/services/free_wallet_provisioning.py`
- `bot/infrastructure/services/stellar_service.py`
- `bot/core/interfaces/services.py`
- `bot/routers/common_start.py`
- `bot/routers/add_wallet.py`
- `bot/other/lang_tools.py`
- `bot/tests/infrastructure/test_free_wallet_provisioning.py`
- `bot/tests/routers/test_common_start.py`
- `bot/tests/routers/test_add_wallet.py`
- `bot/tests/e2e/conftest.py` (only if it passes `notification_service`)
- `bot/tests/other/` (new test file for the language mapping)
- `docs/drafts/` (agy review reports per round, requested by owner)
- `docs/exec-plans/active/2026-12-21-new-wallet-onboarding.md`

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> 21.1: «Разрешаете пути: …? Дизайн прежний: … перед подпиской продление hold на 120 с;
> `sync_subscriptions` не трогаю. Всё так — или hold-пункт … убрать?»
> → «Холд убери» (hold and `bot/middleware/notification_activity.py` removed from
> scope; everything else approved as listed).

## Change Plan

1. [x] `bot/other/lang_tools.py`: add pure `pick_default_language(language_code, supported)` —
       base language subtag, alias `uk → ua`, fallback `en`.
2. [x] `bot/core/interfaces/services.py` + `bot/infrastructure/services/stellar_service.py`:
       add `build_change_trust_transactions(source_account_id, assets)` — one transaction
       with N `change_trust` operations. The single-asset method stays unchanged.
3. [x] `bot/infrastructure/services/free_wallet_provisioning.py`: drop the
       `notification_service` parameter and the subscribe call; create all requested
       trustlines in one signed transaction; retries keep passing only missing assets.
       New `subscribe_to_notifier()` carries the old log lines.
4. [x] `bot/routers/common_start.py`: new user → language from `language_code`,
       register with it, go straight to the main screen (no `cmd_language`);
       subscribe the wallet to the notifier only after the main screen is rendered
       (new registration and repair path). A legacy row without language now stores
       the picked language on `/start`, since the picker no longer does it.
5. [x] `bot/routers/add_wallet.py`: `AddWalletNewKey` subscribes after the success
       screen instead of inside provisioning.
6. [x] Add/update tests: provisioning (one trustline transaction, no subscription),
       `/start` (language mapping incl. `uk → ua` and `en` fallback, subscription
       after the screen, legacy row), `AddWalletNewKey` (subscription after the
       success screen, exactly two transactions), `lang_tools` (mapping).
7. [x] Docs: no public contract changes; `bot/tests/e2e/README.md` route table stays
       valid. Nothing to update.
8. [x] `just check` and the testnet e2e wallet lifecycle test pass.
9. [x] agy-review, rounds 1–2: fix the confirmed P1 (picked language must reach
       the localization cache and the FSM), close the test gaps of round 1.

## Risks / Open Questions

- Notifier behaviour at subscription time is not documented. Production evidence
  (the owner wipes the notifier DB and `sync_subscriptions` re-subscribes everyone
  without flooding users) says a subscription does not replay past operations.
- If the bot dies between provisioning and the post-screen subscription, the
  startup `sync_subscriptions` subscribes the wallet.
- `language_code` is optional in Telegram updates; absent or unsupported codes
  fall back to `en`, and the language stays changeable in settings.

## Verification

- `cd bot && uv run --package mmwb-bot pytest tests/infrastructure/test_free_wallet_provisioning.py tests/routers/test_common_start.py tests/routers/test_add_wallet.py tests/other -q`
- `just check`
- `cd bot && HORIZON_URLS=https://horizon.stellar.org uv run --package mmwb-bot pytest tests/e2e/test_wallet_lifecycle.py -m external -v`
  → `test_free_wallet_is_created_in_db_and_on_testnet` passes with the 2-transaction path.

## Outcome (2026-12-21)

- Targeted suites: 75 passed.
- `just check`: exit 0 — ruff format/check clean, `mypy core` clean, 1213 passed,
  import boundaries, docs contract and exec-plan scope lock passed.
- Full testnet e2e (`tests/e2e -m external`): 6 passed in 172 s — the wallet created
  with `create_account` + one batched trustline transaction exists on testnet with
  its trustline and can send, place an order and swap.
- `tests/e2e/conftest.py` needed no change: it never passes `notification_service`.
- Not covered by automated tests: the notifier's reaction to the subscription
  itself (external service). Production evidence says it does not replay past
  operations; the first live `/start` after rollout should be checked in the logs
  for `wallet_notification_subscribed` coming after `wallet_provision_completed`
  and for the absence of "new operation" deliveries before it.
- Not in scope: the "Loading" screen is still an English literal during the
  shorter wait (progress screen, see the owner's UX notes).

## Review (agy, 2026-12-21)

Reports live in `docs/drafts/` (gitignored, local only).

- Round 1, verdict "чинить и коммитить".
  - P1 confirmed against sources and FIXED: the picked language was stored only
    in the DB. `LocalizationMiddleware` had already cached `en` for a user not
    in the DB and `DbSessionMiddleware` pinned it in the FSM, so the first
    screen and the whole session stayed English. Fix in `cmd_start`:
    `l10n.set_user_language(...)` + `state.update_data(user_lang=...)`.
    `test_cmd_start_new_user_first_screen_uses_picked_language` runs on a real
    `LocalizationService` and is red without the fix.
  - P3 FIXED: stale docstring of `_send_untracked_message`.
  - Test gaps closed: batched trustline transaction content (XDR bytes),
    `assets=[]`, `submit_transaction` failure on the trustline step, no
    subscription when `AddWalletNewKey` fails.
- Round 2, verdict "коммитить": no regressions from the fixes, no new findings.
- Backlog for the owner (pre-existing code outside this diff): unprotected
  `callback.answer` in the `except` of `cq_add_new_key` (`add_wallet.py`); no
  `successful` check after the trustline submit; misleading `unused_public_key`
  log for a legacy user without a wallet; `callbacks_lang`
  (`common_setting.py`) renders the first screen after a language change in the
  old language (same cache/FSM issue); repair-path tests mock
  `StellarService.get_account_details` instead of using `mock_horizon`;
  `mock_lock.__aexit__ = AsyncMock()` in several tests returns a truthy value
  and swallows exceptions raised inside `async with new_wallet_lock`.
