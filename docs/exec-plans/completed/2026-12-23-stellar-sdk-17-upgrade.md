# stellar-sdk-17-upgrade: stellar-sdk 17.1 (Protocol 30)

## Context

Пользователь не может подписать транзакцию по ссылке
`https://eurmtl.me/sign_tools/<hash>` — бот отвечает «Не удалось загрузить
транзакцию» (`bad_xdr`).

- eurmtl.me отдаёт XDR нормально (`/remote/get_xdr/<hash>` → 200).
- `TransactionEnvelope.from_xdr()` в `bot/other/stellar_tools.py`
  (`stellar_check_xdr`) падает с `ValueError: 3 is not a valid HostFunctionType`;
  исключение глотается, `stellar_check_xdr` возвращает `None`, роутер показывает
  `bad_xdr`.
- Транзакция — `InvokeHostFunction` с типом host-функции 3
  (`HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2`). Бот держал `stellar-sdk~=11.1.0`,
  где известны только типы 0–2; тип 3 есть в SDK начиная с ветки 12.x.
- Актуальный релиз — `17.1.0` (Protocol 30). Целевая версия — она.

Что ещё меняется в 17.1.0 и касается бота (по changelog, проверено на черновой
копии репозитория):

- `AiohttpClient` (а значит `ServerAsync`) бросает SDK-шный `ConnectionError`
  на таймаут запроса; раньше проходил `asyncio.TimeoutError`. Ветка
  `except TimeoutError` в `routers/sign.py` перестаёт ловить таймаут Horizon, и
  он уходит в общий `except Exception` → пользователь видит `bad_password`.
- `SCAddress.contract_id` стал обёрткой `ContractID` (внутри `.contract_id.hash`),
  а не голым `Hash` → `AttributeError` в `other/soroban_render.py` (3 места):
  падают превью Soroban и проверка free-кошелька (12 тестов).
- Остальные breaking changes 12→17 в коде бота не используются
  (`stellar_sdk.auth`, `SorobanDataBuilder`, `EventInfo`, `txrep`,
  `encode/decode_muxed_account`, кастомные HTTP-клиенты). Federation и
  `MuxedAccount.from_account` вызываются под `except Exception`.
- Следующая мажорная версия SDK (18, пока в «Pending») убирает `StrKey` и
  меняет XDR-классы — пин `~=17.1.0` её не подпустит.

## Files/Directories To Change

- `bot/pyproject.toml` — пин `stellar-sdk~=17.1.0`.
- `uv.lock` — перерезолв stellar-sdk.
- `bot/other/soroban_render.py` — путь к байтам адреса контракта (3 строки).
- `bot/routers/sign.py` — ветка таймаута ловит `ConnectionError` из
  `stellar_sdk.exceptions`.
- `bot/tests/fixtures/soroban/tx8_deny_create_contract_v2.xdr` — фикстур
  (та самая транзакция eurmtl.me).
- `bot/tests/other/test_stellar_tools.py` — регрессионный тест.
- `bot/tests/routers/test_sign.py` — тест на таймаут Horizon в sign-and-send.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Ок го» — в ответ на вопрос, где перечислялись ровно эти пути:
> `bot/pyproject.toml`, `uv.lock`, `bot/other/soroban_render.py`,
> `bot/routers/sign.py`, `bot/tests/fixtures/soroban/`,
> `bot/tests/other/test_stellar_tools.py`, `bot/tests/routers/test_sign.py`
> плюс план в `docs/exec-plans/`.

## Change Plan

1. [x] `bot/pyproject.toml`: `stellar-sdk~=11.1.0` → `~=17.1.0`;
   `uv lock --upgrade-package stellar-sdk` — в lock меняется только
   stellar-sdk, исчезает транзитивный `toml`.
2. [x] `bot/other/soroban_render.py`: `.contract_id.hash` →
   `.contract_id.contract_id.hash` в `_decode_contract_address` (2 места) и
   `_decode_address_arg`.
3. [x] `bot/routers/sign.py`: импорт `ConnectionError as HorizonConnectionError`,
   `except (TimeoutError, HorizonConnectionError)` в `sign_xdr`.
4. [x] Фикстур `tx8_deny_create_contract_v2.xdr` + тест
   `test_create_contract_v2_host_function_parses_and_stays_denied` в
   `TestStellarCheckXdrFreeAccountSoroban` (регрессия на сам баг).
5. [x] Тест `test_sign_and_send_unreachable_horizon_shows_timeout_message` в
   `tests/routers/test_sign.py` (обе формы исключения о таймауте).
6. [x] Прогоны: `just fmt`, `just lint`, `just test-fast`, `just test-e2e-smoke`,
   `just arch-test`; секция Verification заполнена фактическими цифрами.

## Risks / Open Questions

- Внешние интеграционные прогоны (`just test-external`, ночной testnet-canary)
  локально не запускаются — их гоняет CI.
- Для free-кошелька `CreateContractV2` отклоняется политикой
  (`bad_xdr_free_wallet`) — это существующее правило, не меняется.
- `StreamClientError` (с 17.1.0 — ошибка HTTP в стриме Horizon) в
  `classify_horizon_error` не классифицируется, как и встроенный `ConnectionError`
  до обновления: failover на стримах не происходит. Вне рамок задачи.

## Verification

Выполнено на рабочем дереве (HEAD `2cc3d6d` + правки), окружение синхронизировано
с новым lock (`stellar-sdk 17.1.0`, Python 3.12.3), переменные окружения — как в
`ci.yml`.

- `just fmt` — 247 файлов без изменений; `just lint` — `ruff` чисто,
  `mypy core` чисто.
- `just test-fast` — **778 passed**; `just test-e2e-smoke` — **159 passed**
  (+3 к прежним 777/157: 1 регрессионный, 2 параметризованных).
- `pytest tests/ --ignore=tests/external --ignore=tests/e2e` — **1220 passed**.
- `just arch-test` — прошёл.
- Сценарий из обращения: `stellar_check_xdr("https://eurmtl.me/sign_tools/<hash>")`
  → возвращает XDR (на 11.1.0 был `None`), операция `InvokeHostFunction` /
  `HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2`.
- Красное → зелёное подтверждено на черновой копии: без правки `soroban_render.py`
  — 12 падений в `test_soroban_render.py` / `test_stellar_tools.py`; без правки
  `sign.py` — падает случай `sdk-connection-error` нового роутер-теста.
- `just secret-scan`: на чистом дереве (черновая копия из `git archive`) —
  утечек нет. Локально рецепт падает на 1 finding в игнорируемом
  `.belief_map_cache.json` (не в git, создан 21.12.2026) — к задаче отношения
  не имеет, в CI такого файла нет.
