# Wallet diagnostics
## Context
Trace requests across services without recording payloads.
## Files/Directories To Change
- wallet_api/{diagnostics,app,link,registry,containers,inbox,payments,backups,sessions,dispatch,test_diagnostics}.py
- docker-compose.yml, docker-compose.testnet.yml, docs/runbooks/wallet-mainnet.md
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Ок го
## Change Plan
1. [x] Trace API, link roles, operations and dispatcher.
2. [x] Verify redaction and document configuration.
## Verification
155 wallet tests passed. Ruff and both Compose configurations passed.
