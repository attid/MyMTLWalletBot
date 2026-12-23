# Agent Index

This repository follows an AI-first workflow. Keep this file short and use it as
an index. Detailed rules live in `docs/`.

## Where to Read First
- `AI_FIRST.md`: high-level contract and agent behavior.
- `docs/architecture.md`: real module boundaries for this monorepo.
- `docs/conventions.md`: coding and naming conventions.
- `docs/golden-principles.md`: non-negotiable engineering principles.
- `docs/quality-grades.md`: current quality baseline and debt map.
- `docs/glossary.md`: project language and key domain terms.
- `docs/runbooks/`: triage and operational checklists.
- `docs/exec-plans/`: active/completed execution plans.
- `adr/`: architecture decision records.

## Monorepo Layout
- `bot/`: Telegram bot code (`core/`, `infrastructure/`, `routers/`, `tests/`).
- `webapp/`: FastAPI-based signing app.
- `shared/`: shared schemas/constants.
- `.linters/`: local structural checks used by CI.

## Standard Commands
- `just fmt`: format code.
- `just lint`: static checks.
- `just test`: full test suite.
- `just test-fast`: fast local subset.
- `just test-e2e-smoke`: deterministic user-flow smoke tests.
- `just test-external`: docker/external integration tests.
- `just arch-test`: architecture guardrails.
- `just secret-scan`: repository secret leak scan (gitleaks).
- `just check`: full local gate (`fmt + lint + test + arch-test`).
- `just check-fast`: CI-safe gate (`lint + test-fast + arch-test`).
- `just metrics`: local repository metrics snapshot.
- `just start-task <id> title="..."`: create an execution plan stub.
- `just finish-task <plan-file>`: move plan from active to completed.
- `just typecheck-full`: full mypy sweep (legacy debt visibility).

## Non-Negotiable Rules
1. Do not guess data contracts or architecture; read docs first.
2. Keep diffs minimal and verifiable.
3. For DB writes in bot code, always call `await session.commit()` in the same
   `async with` session block.
4. Read `bot/tests/README.md` before adding/changing tests.
5. Router tests must use `mock_telegram`.
6. Do not weaken tests, linters, or CI checks to make a change pass.
7. Do not add or modify `justfile` commands without explicit user approval.
8. Do not introduce `python ...` or `uv run python ...` command patterns in
   recipes/docs/workflows without explicit user approval.
9. Router screens with inline keyboards must use
   `infrastructure.utils.telegram_utils.send_message()` unless there is a
   documented reason not to. Direct `message.answer()`/`callback.message.answer()`
   does not update `last_message_id` and can make callback middleware reject
   fresh buttons as old.
10. Command handlers that start a fresh flow should call `clear_state(state)`
    and then `clear_last_message_id(user_id, app_context=app_context)` before
    rendering the first screen.

## Task Intake Protocol
1. First state which files/directories need changes.
2. Do not edit until explicit permission names allowed paths.
3. Markdown documentation files (`*.md`) may be edited or moved without naming
   each path explicitly when the edit/move is required by the current task or by
   execution-plan lifecycle bookkeeping.
4. Before first repo edit in any non-trivial task, create an execution plan:
   `just start-task <task-id> title="..."`.
5. Before first repo edit, ensure the active plan has:
   `Files/Directories To Change` and checked `Edit Permission` section.
6. If no active plan exists, stop work and ask for allowed paths.
7. Intermediate commits may keep a plan in `docs/exec-plans/active/`, but once
   every item in `## Change Plan` is checked `[x]`, move that plan to
   `docs/exec-plans/completed/` with `just finish-task <plan-file>` before the
   next commit.
8. The commit that closes a task must be the one that stages the plan move to
   `docs/exec-plans/completed/`: never commit the last `[x]` while the plan
   still sits in `active/`. Do not include a "push" item in plans — pushing is
   the owner's exclusive action and stays outside plan scope. Never offer a
   push either: not in plans, questions, variants, or suggested next steps.

## Push And Image Rollout
- **Never offer a push.** Do not suggest, ask about, or mention pushing — not
  in a question, not inside the wording of a choice, not as a next step. The
  owner reads only the sentence he answers: "вариант Б: правка, коммит, пуш"
  reads as "правка", so the push is not ordered. The owner writes "пуш"
  himself — that alone is the trigger.
- Offering a commit is allowed: when a large task is split into small ones,
  offer a commit after each small part. A push is never part of that offer.
- Pushing is the owner's action; do it only on an explicit request ("пуш").
  Push once, then verify the result.
- After a push, the owner waits for the Docker image, not for the commit. Wait
  for the `CI` workflow's `publish-images` job and report when the image is
  published (or that the run failed, with the job/step and the reason).
- The rollout watcher: `gh run list --json databaseId,headSha,status`, then
  `gh run view <id> --json status,conclusion,jobs` until `completed`; the image
  tag is `ghcr.io/attid/mmwb:latest` (plus `mmwb-webapp:latest`). Verify that
  `headSha` matches the pushed commit.
- If CI is still running, keep polling instead of answering "pushed, done".
- Never suggest or describe a local `docker build` / `docker compose build` for
  a rollout: the shipped artifact is the CI-published image.

## Pre-Commit Guardrail
- Enable local hook path once per clone:
  `git config core.hooksPath .githooks`
- This repo ships `.githooks/pre-commit` that blocks commits touching
  `bot/`, `webapp/`, or `shared/` when no execution plan file is staged.
- The hook also blocks commits that stage a fully completed plan in
  `docs/exec-plans/active/`; completed plans must move to `completed/`.
- Consequently, the last commit of a task must stage the plan relocation
  (`just finish-task <plan-file>`), not the checked-off `[x]` inside `active/`.
