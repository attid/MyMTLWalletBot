# sep7-callback-host: SEP-7 callback: show destination host on button and screen

## Context

Сайты с кнопкой «Подписать в MMWB» открывают кошелёк по SEP-7 ссылке
`web+stellar:tx?xdr=...&callback=...` (внутри XDR — SEP-10 challenge). После
подписи бот показывает кнопку «Отправить в callback»: в
`infrastructure/utils/telegram_utils.py::cmd_show_sign` в
`get_kb_send(..., tool_name="callback", ...)` передаётся литерал `callback`, хотя
полный `callback_url` уже лежит в FSM. Пользователь не видит, кому уйдёт
подписанная транзакция.

Решение (выбран владельцем: пункты 2.1 и 2.2 из исследования):

- 2.1 — в кнопку подставлять hostname из `callback_url`
  («Отправить в euromtl.me»), без пути и query.
- 2.2 — над контентом экрана подписи добавлять строку
  «Подпись будет отправлена на <host>».

## Files/Directories To Change

- `bot/other/sep7_callback.py` (new) — `callback_host()`,
  `callback_button_name()`, сюда переезжает `safe_callback_destination()`
  из `routers/sign.py` (без этого `telegram_utils` не может импортировать
  хелпер из-за цикла `routers.sign` → `telegram_utils`).
- `bot/routers/sign.py` — убрать локальный `safe_callback_destination`,
  импортировать из `other.sep7_callback`.
- `bot/infrastructure/utils/telegram_utils.py` — `cmd_show_sign`: имя кнопки =
  host; строка назначения в тексте сообщения.
- `bot/langs/ru.json`, `en.json`, `ua.json`, `me.json`, `hy.json`, `am.json` —
  новый ключ `callback_destination`.
- `bot/tests/other/test_sep7_callback.py` (new) — тесты хелперов.
- `bot/tests/infrastructure/test_telegram_utils.py` — тесты `cmd_show_sign`
  (кнопка с host, строка назначения, fallback при невалидном URL).

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Да давай 21 и 22» — согласие на варианты 2.1 (кнопка «Отправить в <host>»:
> `bot/infrastructure/utils/telegram_utils.py`, хелпер рядом с
> `safe_callback_destination` в `bot/routers/sign.py`, тест в
> `bot/tests/routers/test_sign.py`) и 2.2 (строка с доменом в тексте экрана,
> новый ключ × 6 языков `bot/langs/*.json`).

Уточнение по путям против исследования: тесты экрана кладу в
`bot/tests/infrastructure/test_telegram_utils.py` (там уже тестируется
`telegram_utils` с реальным `Dispatcher`/`MemoryStorage`), тесты хелперов — в
`bot/tests/other/test_sep7_callback.py` по правилу зеркальной структуры из
`bot/tests/README.md`.

## Change Plan

1. [x] `bot/other/sep7_callback.py`: `callback_host`, `callback_button_name`,
       `safe_callback_destination` (перенос).
2. [x] `bot/routers/sign.py`: импорт `safe_callback_destination` из нового модуля.
3. [x] `bot/infrastructure/utils/telegram_utils.py`: кнопка `Отправить в <host>`,
       строка назначения в сообщении.
4. [x] `bot/langs/*.json`: ключ `callback_destination` (6 языков).
5. [x] Тесты: `tests/other/test_sep7_callback.py`,
       `tests/infrastructure/test_telegram_utils.py`.
6. [x] Документация: контракт публичных API не меняется — не требуется.
7. [x] Run `just check-fast` (lint + test-fast + arch-test).

## Risks / Open Questions

- Берётся `urlsplit().hostname` целиком (`auth.example.co.uk` →
  `auth.example.co.uk`), не eTLD+1 — без зависимости от public-suffix списка.
- Host длиннее 50 символов не влезает в лимит Telegram 64 символа на текст
  inline-кнопки → fallback на прежний литерал `callback` (на практике не
  встречается).
- Экран «xdr не помещается» (`big_xdr`) заменяет текст целиком — строка
  назначения там не показывается, кнопка с host остаётся.
- WalletConnect-ветка (`tool_name="wallet_connect"`) не трогается.

## Verification

- `uv run pytest tests/other/test_sep7_callback.py tests/infrastructure/test_telegram_utils.py -q`
  — 29 passed.
- `uv run pytest tests/routers/test_sign.py -q` (SEP-7 callback error paths после
  переноса `safe_callback_destination`) — 18 passed.
- `just check-fast` (lint + 735 tests + arch-test) — зелёный.
- Локальный `bot/.env` был устаревшим (нет `HORIZON_URLS`), из-за чего конфиг не
  грузился. По согласованию в конец файла дописана строка 19
  `HORIZON_URLS=https://horizon.stellar.org` (значения остальных ключей не
  читались); после этого тесты идут без переопределения env.
