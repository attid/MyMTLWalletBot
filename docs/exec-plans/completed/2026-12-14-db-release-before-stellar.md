# db-release-before-stellar: Release DB connection before Stellar provisioning

## Context

Free-wallet provisioning (`ensure_provisioned`) runs 5+ Horizon submissions
(create_account with up to 3 attempts, 4 trustlines) and one notifier HTTP call.
In all three call sites the handler's `AsyncSession` has an open read transaction
while this happens, so the pool connection stays checked out for the whole
provisioning (up to minutes when Horizon degrades) and while callers wait in the
`new_wallet_lock` queue:

- `bot/routers/add_wallet.py` `cq_add_new_key`: `count_free_wallets` SELECT runs
  before `async with new_wallet_lock`; `ensure_provisioned` reads the master
  wallet through the same session and nothing commits until the handler ends.
- `bot/routers/common_start.py` `_retry_provisioning_if_account_missing`:
  `get_default_wallet` SELECT, then Horizon `get_account_details`, then lock
  wait, then provisioning — all on one checked-out connection.
- `bot/routers/common_start.py` `_provision_registered_wallet`: master wallet
  read inside `ensure_provisioned`, then Horizon.

The session lives for the whole handler (`bot/middleware/db.py`), and SQLAlchemy
2.0 returns the connection to the pool only on `commit()` / `rollback()` /
session close (`SessionTransaction.close`). The `slow_db_checkout` warning in
`bot/db/db_pool.py` is what surfaced the minute-long checkouts.

Option (a) approved by the owner: keep the flow in the handlers, but end the DB
transaction before any network I/O and make `ensure_provisioned` DB-free.

## Files/Directories To Change

- `bot/infrastructure/services/free_wallet_provisioning.py`
- `bot/routers/add_wallet.py`
- `bot/routers/common_start.py`
- `bot/tests/infrastructure/test_free_wallet_provisioning.py`
- `bot/tests/routers/test_add_wallet.py`
- `bot/tests/routers/test_common_start.py`
- `docs/exec-plans/active/2026-12-14-db-release-before-stellar.md` (this plan)

Verify only, no changes expected: `bot/tests/e2e/conftest.py`,
`bot/tests/e2e/test_wallet_lifecycle.py`.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Го» — in reply to the list of paths 1.1–1.4 (free_wallet_provisioning.py,
> add_wallet.py, common_start.py and the three test files); no path excluded.

## Change Plan

1. [x] `free_wallet_provisioning.py`: add `MasterWallet(public_key, secret)` dataclass and
       `load_master_wallet(*, wallet_repository, encryption_service)` helper (moves the
       master wallet read + decrypt out of `ensure_provisioned`, keeps the existing
       `WalletProvisioningError` steps `load_master_wallet` / `decrypt_master_secret`).
       `ensure_provisioned` takes `master_wallet` instead of `wallet_repository` +
       `encryption_service` and performs no DB access. Update module docstring.
2. [x] `add_wallet.py` `cq_add_new_key`: load master wallet right after the
       `count_free_wallets` check, then `await session.commit()` to release the pool
       connection **before** the `new_wallet_lock` queue wait; pass `master_wallet` to
       `ensure_provisioned`.
3. [x] `common_start.py`: `_provision_registered_wallet` — load master wallet, commit,
       then lock + provisioning; `_retry_provisioning_if_account_missing` — load user
       wallet and master wallet, commit, **then** Horizon `get_account_details`, lock,
       provisioning.
4. [x] Tests: update `test_free_wallet_provisioning.py` to the new signature and add
       `load_master_wallet` cases (success, missing master, decrypt failure, empty
       secret); in `test_add_wallet.py` and `test_common_start.py` add regression guards
       that `session.commit()` is awaited before the lock is acquired and before
       `ensure_provisioned` runs.
5. [x] Run `just check`.

## Risks / Open Questions

- `session.commit()` after read-only SELECTs is used purely to end the transaction;
  `expire_on_commit=False` is set in `db_pool.py`, so loaded ORM objects stay usable.
  Callers already committed their writes before these points.
- `_retry_provisioning_if_account_missing` now reads the master wallet on every `/start`
  of a free-wallet user (one extra indexed SELECT) to keep a single commit before Horizon.
- Pool is configured `pool_size=20, max_overflow=50` in code; the "12 connections" limit
  is server-side and out of this task's scope.

## Verification

- `just check` passed: ruff format/check, mypy, 1194 tests passed, import-boundary,
  docs-contract and exec-plan scope-lock checks passed.
- New router tests (`test_add_wallet_new_key_releases_db_connection_before_lock_and_provisioning`,
  `test_cmd_start_new_user_releases_db_connection_before_provisioning`,
  `test_cmd_start_retry_releases_db_connection_before_horizon_and_lock`) fail when the
  release commits are removed (mutation run) and pass with them.
- `tests/e2e/test_wallet_lifecycle.py` against testnet Horizon: 1 passed (real
  `load_master_wallet` → `ensure_provisioned` path through the routers).
