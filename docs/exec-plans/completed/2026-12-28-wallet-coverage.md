# Wallet coverage
## Context
ADR-0007. Mainnet by explicit grant.
## Files/Directories To Change
- webapp/, pwa/, wallet_api/, bot/, docs/, docker-compose.yml, .env.template
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Да, все перечисленные пути
> Да, разрешаю webapp/ и его тесты
> Давай
## Change Plan
- [x] Remove static Mainnet signer list.
- [x] Local signing for personal addresses.
- [x] Telegram requests and coverage verification.
## Risks / Open Questions
No central access to personal secrets. No deployment.
## Verification
147 API and 44 browser tests passed. just check-fast passed. Mainnet remains disabled. Existing personal v2 containers require server KEK, no automatic migration.
73 signing and router tests, 36 PWA unit tests, 44 browser tests, 20 single-winner Redis trials. No live Telegram or Mainnet submission. Separate Redis clients use atomic compare-and-set. No changes in shared/.
