# B4.7d Testnet
## Context
ADR-0008, voluntary personal backups
## Files/Directories To Change
pwa/, docs/, adr/, wallet_api/, docker-compose.testnet.yml, Dockerfile.wallet-api
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

> да го
> Да, оба пути для Testnet
> Да, добавить в Dockerfile.wallet-api

## Change Plan
1. [x] Implement isolated storage and recovery
2. [x] Add client and verify clean profile
3. [x] Document and check
## Risks / Open Questions
Testnet only, no production keys.
## Verification
just wallet-api-check, just pwa-check, just wallet-link-check, just arch-test

85 API, 7 client unit, 14 browser and 8 router tests passed. Testnet HTTPS
smoke and clean Chromium recovery with a virtual Passkey passed. The mTLS
test client grants backup_ids. No bot UI change or migration of legacy keys.
