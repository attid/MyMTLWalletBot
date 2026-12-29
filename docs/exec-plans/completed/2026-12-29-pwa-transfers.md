# PWA transfers and local import
## Context
Transfer and browser import reports following thr_zysdvinsnk.
## Files/Directories To Change
- pwa/src/
- pwa/*.e2e.ts
- docs/exec-plans/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

> да

## Change Plan
1. [x] Fix payment input, spendable balance, MTLAP and XDR navigation.
2. [x] Check local import without WebAuthn and improve diagnostics.
3. [x] Add regression coverage and run PWA checks.
## Risks
Device-specific failures require physical verification.

## Verification
- Vitest 38 passed, Playwright 46 passed across desktop and mobile Chromium layouts.
- Svelte diagnostics and Prettier clean. Production smoke passed with mocked network. Verified watch-only onboarding without WebAuthn on production build.
- No physical phone or real transfers tested.
- Separate follow-up requires path approval for wallet_api/ to import a Telegram list for viewing without Passkey, and pwa/link-smoke.mjs to move its XDR check to the signing screen.
