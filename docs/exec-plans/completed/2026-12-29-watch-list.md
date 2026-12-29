# Telegram watch import
## Files/Directories To Change
- wallet_api/
- pwa/README.md, pwa/src/, pwa/*.e2e.ts, pwa/link-smoke.mjs
- docs/exec-plans/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Да го
## Change Plan
1. [x] Add a single-use approved address export and watch-only import.
2. [x] Update signing smoke navigation and verify.

## Verification
165 API, 38 Vitest and 48 Playwright tests passed. Production build and mocked mobile watch import passed. Checked link-smoke syntax only. Live Telegram and physical devices remain unverified.
