# Personal device containers
## Context
Legacy Telegram key is opened once by the bot with owner consent. Wrap to device RSA-OAEP key. Never transfer KEK. Preserve Telegram records.
## Files/Directories To Change
- bot/, wallet_api/, pwa/, docs/, docker-compose.yml, .env.template
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Да, все перечисленные пути
> Ок давай делать правильно
## Change Plan
- [x] Per-device issuance, authorization and revocation.
- [x] Local import or per-operation fetch.
- [x] Tests and documentation.
## Risks / Open Questions
A device able to decrypt can retain a copy. Revocation stops future downloads only.
## Verification
Isolated Firebird 4 plus WebCrypto round trips for legacy and v2. Restricted API SQL, revocation and stale request checks. 789 fast, 15 router, 152 API, 38 unit and 44 browser tests passed. No live Telegram or Mainnet operation.
