# Mainnet signing
## Context
ADR-0007, B6. Keep personal keys local.
## Files/Directories To Change
- pwa/, wallet_api/, bot/, docs/, Dockerfile.wallet-api, docker-compose.yml, .env.template, .github/workflows/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Да, все перечисленные пути
> Вот так лучше, тогда го.
## Change Plan
- [x] Enable gated Mainnet free signing with shared checks.
- [x] Enable personal local replies for Telegram.
- [x] Verify isolation, tests and deployment documentation.
## Risks / Open Questions
No implicit grants or live fund movement.
## Verification
146 API, 36 PWA unit, 44 browser, 787 fast bot and 14 router tests passed. Firebird 4 synthetic signing and denial checks passed. Live Telegram and production deployment remain unverified.
