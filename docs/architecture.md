# Architecture

## Monorepo Context

This repository is a uv workspace with three packages:

- `bot/`: Telegram bot application.
- `webapp/`: FastAPI signing webapp.
- `shared/`: shared schemas/constants used by bot and webapp.

The static `pwa/` client and the isolated `wallet_api/` service live
outside the main uv workspace. See the [MTL App requirements review](plans/2026-12-26-mtl-app-readiness.md)
for module boundaries, verification results and remaining work.
The [Mainnet deployment](runbooks/wallet-mainnet.md) supports device pairing,
read-only wallet access and revocation. The API has no wallet database credentials.
Two internal mTLS services use a restricted Firebird view and a dedicated Redis.
Server signing, inbox and remote backups remain Testnet-only.

## Bot Layering

The bot code follows a practical clean-architecture split:

```text
core -> infrastructure -> routers/interface
      -> db adapters
```

- `bot/core/`: entities, value objects, interfaces, use cases.
- `bot/infrastructure/`: service implementations, persistence adapters, workers.
- `bot/db/`: database models, session handling, low-level requests.
- `bot/routers/`: aiogram handlers and user-facing flows.
- `bot/services/` and `bot/other/`: integrations/utilities used by routers and infrastructure.

## Boundary Rules (Mechanically Checked)

Checked by `.linters/check_import_boundaries.py`:

1. `bot/core/entities`, `bot/core/value_objects`, `bot/core/interfaces` must not
   import from runtime outer layers:
   - `infrastructure`
   - `routers`
   - `middleware`
   - `keyboards`
   - `services`
   - `other`
2. `bot/core/entities` and `bot/core/value_objects` also must not import from
   `db`.
3. `bot/core/use_cases` must not import from delivery/presentation layers:
   - `routers`
   - `middleware`
   - `keyboards`

These are intentionally minimal and can be tightened as code is migrated.

## Test Layout

Primary tests live in `bot/tests/`, not in the root `tests/` directory.

- Router tests: `bot/tests/routers/`
- Core tests: `bot/tests/core/`
- Infrastructure tests: `bot/tests/infrastructure/`

See `bot/tests/README.md` for required fixtures and router test rules.

## Delayed Blockchain Notifications

Blockchain-originated wallet events use a delivery path separate from UI
screens. Redis stores the absolute sliding hold deadline, ordered per-user
pending queue, idempotency metadata, due-user schedule, and token-owned flush
locks. A polling worker processes expired deadlines in tracked per-user flush
tasks bounded by its batch size. One stuck flush therefore cannot block later
polls while the worker keeps task ownership and exception handling explicit.

`NotificationCoordinator` is the orchestration boundary for activity touches,
durable event acceptance, ordered flushes, and logical flow completion.
Redis decides only when a notification is released. `NotificationService` is
the sole Telegram sender for both immediate and queued delivery, using the
legacy `clear_last_message_id()` plus `cmd_info_message()` path. Consequently,
notifications use the settings/Return keyboard and replace the tracked
`last_message_id` like other legacy notification screens. The pending badge is
derived from a base inline keyboard stored outside FSM and is best-effort only.

See `adr/0001-delayed-blockchain-notification-delivery.md` for the base Redis
queue and at-least-once delivery trade-off. See
`adr/0002-worker-owned-notification-flow-completion.md` for hold-generation
keys, update-entry fencing, bounded worker tasks, and heartbeat ownership.

## Horizon Failover

Every Stellar call resolves the Horizon endpoint from
`infrastructure/services/horizon_pool.py` at call time: a per-process pool with
cooldowns, sticky routing, flap freeze and a per-call retry budget. Components
must never store the URL (a guard test enforces this). Failover triggers only on
transport errors/timeouts, HTTP 5xx and HTTP 429; business errors from Horizon
pass through unchanged. Endpoints come exclusively from the required
`HORIZON_URLS` config value (`|ro` marks read-only nodes, which are skipped for
submission). The manual `/horizon` commands were removed on purpose: switching
the endpoint is configuration plus restart, and the admin learns about automatic
switches from alerts and `event=horizon_failover` logs.

See `adr/0004-horizon-failover.md` for the decision and
`docs/runbooks/horizon-failover.md` for the operator flow.

## Decision Record Policy

Any architecture-level change should be documented via a new ADR file under
`adr/` using `adr/template.md`.
