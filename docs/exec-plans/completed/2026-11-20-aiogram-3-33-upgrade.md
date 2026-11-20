# aiogram-3-33-upgrade: aiogram 3.33 + пилот aiogram.test

## Context

Мы на `aiogram 3.30.0` (в `uv.lock`), актуальный релиз — `3.33.0` (19.11.2026).
В 3.33 закрыты три advisory:

- GHSA-52j5-qrwv-2vf2 — токен бота в тексте `TelegramNetworkError`/aiohttp-ошибок.
  **Актуально для нас:** `bot/middleware/sentry_error_handler.py:44` логирует
  исключение через `logger.opt(exception=...)` и шлёт `capture_exception(...)` в
  Sentry, то есть токен мог попадать в логи и Sentry.
- GHSA-fvpw-9jw8-rj3h — обходы фильтров (кастомный `sep` в `CallbackData`,
  `StateFilter` для `StatesGroup` глубже 2 уровней, `and_f`, `dp.update.filter`,
  Scene-entry фильтры). У нас ничего из перечисленного не используется.
- GHSA-hv98-r5fx-wc83 — webhook-путь и стоимость валидации union'ов. Мы на
  polling, aiogram-webhook не запускаем; закрывается бесплатно как побочный эффект.

Плюс 3.31/3.32 дали Bot API 10.3/10.4 и фикс `parse_mode` из
`DefaultBotProperties` для новых entities (у нас `DefaultBotProperties(parse_mode="HTML")`).

Вторая часть задачи — пилот нового `aiogram.test` (экспериментальный тулкит:
фейковый Telegram + реальный `Dispatcher`, акторы, клики по настоящим кнопкам,
routing-диагностика). Пилот нужен, чтобы решить, стоит ли постепенно переводить
на него e2e-слой (`just test-e2e-smoke`), не трогая существующие 26 файлов
`tests/routers/` и правило 5 из `AGENTS.md`.

Решение из обсуждения: сначала апгрейд, потом 2–3 пилотных теста в отдельной
директории; массовую миграцию не делаем.

## Files/Directories To Change

- `bot/pyproject.toml` — пин `aiogram>=3.33.0`, dev-группа получает `aiogram[test]`.
- `uv.lock` — перерезолв aiogram и его транзитивных зависимостей.
- `bot/tests/aiogram_test_pilot/` (новая директория) — пилот: `conftest.py`
  (блюпринт + `Detach`-обвязка), `pilot_router.py` (мини-роутер для показа
  клика), `test_screens.py` (4 теста).
- `bot/tests/README.md` — короткий раздел про пилот и его границы.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> "ок давай попробуем. обновление на 33 и потом тестовых пару тестов" — после
> явного перечисления путей: `bot/pyproject.toml`, `uv.lock`, новые файлы
> пилотного теста в `bot/tests/`.

## Change Plan

1. [x] Бамп `aiogram>=3.33.0` в `bot/pyproject.toml`, `aiogram[test]` в dev-группу.
2. [x] `uv lock --upgrade-package aiogram` + `uv sync`: `3.30.0 -> 3.33.0`,
   других пакетов перерезолв не задел (`git diff uv.lock` — только aiogram).
3. [x] Плагин не отключали: pytest11-автозагрузка безопасна (хуки срабатывают
   только при наличии `bot_env` в тесте), поэтому `bot/pytest.ini` не менялся.
4. [x] `bot/tests/aiogram_test_pilot/conftest.py`: блюпринт с
   `DefaultBotProperties(parse_mode="HTML")`, `bot_dispatcher` с реальными
   `common_start`/`common_setting`/`common_end`, middleware с мок-сессией и
   мок-`app_context`, `detach_router` в teardown.
5. [x] Пилот-тест 1: `/about` рендерится реальным роутером, HTML +
   кнопка `Return`, `assert_handled_by("cmd_about")`.
6. [x] Пилот-тест 2: повторный `/about` редактирует то же сообщение
   (`EditMessageText`, одно бот-сообщение, `last_message_id` не меняется).
7. [x] Пилот-тест 3: клик по кнопке (`click` находит её в сообщении, которое
   реально отправил бот) → следующий экран редактируется на месте.
8. [x] Пилот-тест 4: неизвестный текст уходит в `common_end.cmd_last_route`
   и удаляется — routing-диагностика вместо ручного вызова.
9. [x] Прогоны: `pytest tests` (1140 passed), `just test-e2e-smoke`
   (145 passed), `just fmt`, `just lint`, `just arch-test` — чисто.
10. [x] Выводы по эргономике записаны в `Verification` и в
    `bot/tests/README.md`.

## Risks / Open Questions

- API тулкита экспериментальный: до 4.0 могут меняться внутренности роутинга и
  фоновых задач. Пилот должен это пережить, потому что использует только
  «стабильную» часть (env, акторы, `CallLog`, `assert_handled_by`).
- `aiogram.test` подменяет `dispatcher.fsm.storage` на `MemoryStorage` — это
  меняет поведение нашего `send_message`, который читает `last_message_id` из
  `app_context.dispatcher.storage`. Пилот проверяет именно этот путь.
- Бот-API-апгрейд 3.30 → 3.33 меняет текст ошибок валидации (первый невалидный
  элемент списка) и применяет `parse_mode` к новым entities — возможны правки
  существующих router-тестов, это выяснится на прогоне `test-fast`.

## Verification

Апгрейд:

- `uv lock --upgrade-package aiogram` — `3.30.0 -> 3.33.0`, остальные пакеты не
  двигались; `pydantic 2.9.2` и `typing-extensions 4.15.0` уже выше минимумов
  (`>=2.8.0`, `>=4.12.1`), каскада нет.
- `pytest tests` — **1140 passed**, включая 325 router-тестов и 4 пилотных;
  ни один существующий тест не пришлось править под новую валидацию.
- `just test-e2e-smoke` — 145 passed.
- `just fmt`, `just lint`, `just arch-test` — чисто.

Пилот `aiogram.test`:

- 4 теста, весь файл проходит за **0.06 s** (сети нет вообще).
- `click()` находит кнопку в сообщении, которое реально отправил бот: опечатка в
  `callback_data` падает как `WorldLookupError`, а не «зелёный» тест.
- `assert_handled_by(...)` и `last_route.exception` дают routing-диагностику
  бесплатно: в тесте 4 видно, что апдейт ушёл в `common_end.cmd_last_route`.
- Инварианты правил 9/10 проверяются напрямую: `last_message_id` живёт в fake
  `MemoryStorage`, второй рендер реально вызывает `EditMessageText` с тем же
  `message_id`.
- Грабли, зафиксированы в `bot/tests/README.md`:
  1. роутеры — модульные синглтоны, второй `include_router` падает с
     `RuntimeError: Router is already attached` → нужен `detach_router()` в
     teardown (или session-scoped dispatcher, но тогда ломаются чужие тесты,
     которые собирают свой `Dispatcher`);
  2. вложенный `conftest.py` без `__init__.py` перетирает `sys.modules["conftest"]`
     и ломает `from conftest import ...` в `tests/routers/` → в пилотной
     директории лежит `__init__.py`;
  3. `bot_env.state(actor)` для этого сценария возвращает пустой ключ — используйте
     `bot_env.state(user, chat)` со спеками блюпринта;
  4. тулкит строгий: `click("ChangeLang")` падает, если такой кнопки нет ни в
     одном отправленном сообщении — это фича, а не баг.

Вердикт: пилот удался. Новые сценарные тесты (клик → следующий экран,
router-order, edit-in-place) пишем в `tests/aiogram_test_pilot/` (переименовать в
`tests/scenarios/` при желании); `tests/routers/` с `mock_telegram` оставляем как
есть — он проверяет транспорт, который фейк не воспроизводит.
