# Shared transaction response
## Context
One Redis transition for both clients.
## Files/Directories To Change
- shared/src/shared/, bot/, webapp/, docs/exec-plans/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Да, разрешаю shared/src/shared/
> Да, разрешаю webapp/ и его тесты
> Да, все перечисленные пути
## Change Plan
- [x] Centralize acceptance and preserve PWA checks.
- [x] Test concurrency and stale references.
## Risks / Open Questions
Stale offers must not enqueue a response.
## Verification
20 Redis requests including 19 races, stale and unauthorized responses, 73 signing and router tests, Ruff and architecture checks passed.
