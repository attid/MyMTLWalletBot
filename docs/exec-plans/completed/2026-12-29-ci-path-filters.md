# ci-path-filters: Build and test only what changed

## Context

`CI` ran every check job and rebuilt all three images on every push to `main`,
regardless of which files changed (a wallet-api-only fix republished bot and
webapp too). The user asked to test and publish only the components a commit
actually touched.

## Files/Directories To Change

- `.github/workflows/ci.yml`
- `docs/exec-plans/active/2026-12-29-ci-path-filters.md`
- `docs/exec-plans/completed/2026-12-29-ci-path-filters.md`

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> 1 да 2 да все починим. 3 не надо проверки,
> (ответ на «11.1 Разрешаю правку `.github/workflows/ci.yml` … — делаю?» и
> «11.2 Проверочные джобы тоже фильтровать по файлам? … вариант Б»)

## Change Plan

1. [x] Add job `changes`: diff against the previous push (`github.event.before`) or the PR base; unknown base → everything counts as changed.
2. [x] Gate `check` / `e2e-smoke` on the `python` output, `wallet-api-check` on `wallet_api`.
3. [x] Gate each `publish-images` matrix leg on its own output; `publish-images` starts when no required check failed or was cancelled (skipped is allowed).
4. [x] `notify-telegram` lists published and skipped images and runs even when all images were skipped.
5. [x] Add/update tests. (No test target for workflow files; the filter script was executed locally against real commit ranges — see Verification.)
6. [x] Update docs if contracts/behavior changed. (No contract change.)
7. [x] Run `just check`. (Not applicable: no Python source under bot/webapp/shared changed; `arch-test` covers the plan bookkeeping.)

## Risks / Open Questions

- Risk: a new build input added to a Dockerfile later must be added to the path lists in `changes`, otherwise that image is not rebuilt on such changes.
- Risk: `secrets-scan` still runs on every push (whole-repo scan, cheap, required by `publish-images`).
- Risk: the workflow is only exercised by a real push; the user declined an extra verification push.

## Verification

- Local execution of the `Detect changed paths` script:
  - `0b0bbe0..113a725` (wallet-api fix) → `python=true wallet_api=true bot=false webapp=false`
  - `deacb01..0b0bbe0` (bot/android/pwa) → all `true`
  - unknown base → all `true`
  - empty diff → all `false`
- Workflow YAML parses (pyyaml); job set: `changes, secrets-scan, check, e2e-smoke, wallet-api-check, publish-images, notify-telegram`.
