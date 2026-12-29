# wallet-dockerignore-diagnostics: Ship diagnostics.py in wallet_api image

## Context

`wallet_api/.dockerignore` is an allowlist (`*` + `!file.py`). `diagnostics.py` was
added in commit `62243c7` and is imported by nine modules, but it was never allowlisted,
so `Dockerfile.wallet-api` (`COPY *.py .`) does not ship it and the container crashes on
`import diagnostics`. CI only tests sources and never imports inside the image, so the
pipeline stayed green.

## Files/Directories To Change

- `wallet_api/.dockerignore`
- `wallet_api/test_image_contents.py`
- `.linters/check_wallet_api_image.py`
- `docs/exec-plans/active/2026-12-29-wallet-dockerignore-diagnostics.md`
- `docs/exec-plans/completed/2026-12-29-wallet-dockerignore-diagnostics.md`

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> Да давай оба
(ответ на «3.1 Разрешаю правку `wallet_api/.dockerignore` … — делаю?» и
«3.2 … вариант Б — чек + тест на него»)

## Change Plan

1. [x] Add `!diagnostics.py` to `wallet_api/.dockerignore`.
2. [x] Add `.linters/check_wallet_api_image.py`: every local module imported by an allowlisted `wallet_api/*.py` must itself be allowlisted.
3. [x] Add `wallet_api/test_image_contents.py`: regression test on the real tree plus synthetic cases; runs in the existing `wallet-api-check` pytest job.
4. [x] Update docs if contracts/behavior changed. (No contract change; `AGENTS.md` already describes `.linters/` generically.)
5. [x] Run `just check`. (`arch-test` + wallet-api pytest/ruff subset; see Verification.)

## Risks / Open Questions

- Risk: a module imported only dynamically (`importlib.import_module("name")`) — the check also scans string arguments of `import_module`.
- Risk: `free_wallet_rules.py` / `stellar_xdr.py` exist in `wallet_api/` only in CI (copied at `ci.yml:156`); locally they are absent, so the check skips allowlisted files that are missing.
- Open: wiring the check into `just arch-test` needs a `justfile` edit (rule 7) — not done, asked separately. CI already runs it through `wallet-api-check` pytest.

## Verification

- `uv run python .linters/check_wallet_api_image.py` → `Wallet API image content checks passed.`
- `cd wallet_api && uv run --locked ruff check && uv run --locked ruff format --check` → clean.
- `cd wallet_api && WALLET_LINKING=0 WALLET_NETWORK=testnet uv run --locked pytest -q test_image_contents.py` → all pass.
- Before the `.dockerignore` fix the same check reports `diagnostics` as missing (confirmed by running the check against the pre-fix content).
