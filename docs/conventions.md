# Conventions

## Code Style

- Python 3.12+
- PEP8-compatible formatting via Ruff
- Type checks via Mypy
- Keep modules focused and easy to scan

## Naming

- Modules/functions/variables: `snake_case`
- Classes: `PascalCase`
- Constants: `UPPER_SNAKE_CASE`
- Router instance export name: `router`

## Async and Side Effects

- Keep handlers/use-cases async-safe; avoid blocking I/O in request handlers.
- Isolate external side effects in infrastructure/service boundaries.

## Database Transaction Rule

`db_pool.get_session()` does not auto-commit. For every write operation,
call `await session.commit()` in the same `async with` block.

## Test Conventions

- Read `bot/tests/README.md` before writing tests.
- Router tests must use `mock_telegram`.
- Prefer dependency injection over deep patching.
- Mock only external boundaries when possible.

## AI-First Delivery Conventions

- Keep diffs minimal and mechanical.
- Add/adjust docs whenever behavior or contracts change.
- For non-trivial tasks, create an execution plan in `docs/exec-plans/active/`.
- The last commit of a task must include the plan move to
  `docs/exec-plans/completed/` (`just finish-task <plan-file>`); do not commit
  a plan with all-Change-Plan items checked while it still sits in `active/`,
  and never add a "push" item to a plan (pushing is the owner's action).
- Never offer a push — not in questions, variants, or next steps. The owner
  writes "пуш" himself. Offering a commit is fine: split large tasks into
  small ones and offer a commit after each.

## Static Analysis Scope

- `just lint` is the required gate for day-to-day work (`ruff` + `mypy core`).
- `just typecheck-full` is a debt visibility sweep over full `bot/`.
- `just check-fast` is the CI-safe validation gate.
