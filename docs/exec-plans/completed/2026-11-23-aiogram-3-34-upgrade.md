# aiogram-3-34-upgrade: aiogram 3.34 (Bot API 10.5)

## Context

Вышел `aiogram 3.34.0` (22.11.2026) — полная поддержка Bot API 10.5. Предыдущий
шаг (`3.30 -> 3.33`) уже влит коммитом `a61926d`, переезд на 3.34 делаем сразу,
пока изменения маленькие.

Что меняется и что нас касается:

- `GetMe` / `Bot.get_me()` / `Bot.me()` теперь возвращают `BotFullInfo`, а не
  `User`. У нас `await bot.me()` используется в `routers/cheque.py:396` и
  `routers/cheque.py:580` — оба места читают только `.username`, он в
  `BotFullInfo` есть. Аннотаций `me() -> User` в коде нет.
- `getMe` требует Bot API server 10.5+ — актуально только для self-hosted
  `tdlib/telegram-bot-api`. У нас `TELEGRAM_API_URL` не задан ни в `.env`, ни в
  `docker-compose.yml` (только закомментированный пример), то есть работаем на
  публичном `api.telegram.org`. Риск фиксируем, но он не наш.
- `Bot.usernames()` больше не дергает `getChat` — мы его не используем.
- `CallbackQuery` может нести `inline_message_id` вместо `message` (только если
  включён `callback_query_mode` в `set_my_settings`) — мы его не вызываем, поведение
  по умолчанию не меняется.
- `text` → `blocks` в `RichBlockExpandableBlockQuotation` — мы rich-сообщения не
  отправляем.
- Наш мок Telegram в `bot/tests/conftest.py` отвечает на `getMe` «юзеро-образным»
  payload'ом (с `can_join_groups`). Это первое, что может отвалиться на строгой
  валидации `BotFullInfo` — проверяем тестами.

## Files/Directories To Change

- `bot/pyproject.toml` — пин `aiogram>=3.34.0` (и `aiogram[test]` в dev-группе).
- `uv.lock` — перерезолв aiogram.
- `bot/tests/conftest.py` — только если мок `getMe` не проходит валидацию
  `BotFullInfo`.
- `bot/tests/aiogram_test_pilot/*` — только если пилот ловит несовместимость.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> "еще версия вышла жавай обновим сразй" — после предыдущей задачи с тем же
> набором путей (`bot/pyproject.toml`, `uv.lock`, тесты).

## Change Plan

1. [x] Бамп `aiogram>=3.34.0` + `aiogram[test]>=3.34.0`, `uv lock --upgrade-package aiogram`.
2. [x] `uv sync` — только `aiogram 3.33.0 -> 3.34.0`, остальные пакеты не поехали.
3. [x] `pytest tests` — 1140 passed без правок. Мок `getMe` в
   `bot/tests/conftest.py` всё равно приведён к форме `BotFullInfo` (Bot API 10.5
   validates все флаги как обязательные), иначе первый же тест, дотянувшийся до
   `bot.me()` через мок-сервер, получил бы `ValidationError`.
4. [x] `routers/cheque.py` — оба места (`:396`, `:580`) читают только
   `.username`, он в `BotFullInfo` есть; аннотаций `me() -> User` в коде нет.
5. [x] `just fmt`, `just lint`, `just arch-test`, `just test-e2e-smoke` (145 passed).

## Risks / Open Questions

- Если владелец включит self-hosted `tdlib/telegram-bot-api` версии ниже Bot API
  10.5, `getMe` начнёт падать. Это ограничение самого aiogram 3.34, а не наша
  регрессия; в `.env.template`/`docker-compose.yml` уже есть комментарий про
  опциональность — при желании допишем «нужен Bot API 10.5+».
- В 3.34 поменялся публичный тип `me()`. Кто-то из будущего кода может
  аннотировать его как `User` — это будет поймано mypy, если аннотация задана.

## Verification

- `pytest tests` — **1140 passed** (включая 4 пилотных `aiogram.test`),
  ни одного падения от `BotFullInfo`.
- `just test-e2e-smoke` — 145 passed.
- `just fmt`, `just lint`, `just arch-test` — чисто.
- Отдельно проверено (временным тестом, в коммит не попал):
  `await router_bot.me()` через мок-сервер возвращает `BotFullInfo` с
  `active_usernames == ["test_bot"]`.
- Follow-up на будущее: добавить постоянный тест на `getMe` в
  `tests/infrastructure/` — сейчас форма мока закреплена только комментарием.
