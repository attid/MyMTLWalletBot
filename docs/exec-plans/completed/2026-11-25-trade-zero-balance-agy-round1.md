# trade-zero-balance-agy-round1: agy-ревью фикса trade: guard на пустой asset_code + добор тестов

## Context

Внешний ревьювер `agy` (скилл `agy-review`, круг 1) отревьюил коммит `ba14dc1`
(шаг 2 ордера больше не прячет покупаемый актив с нулевым балансом).

Отчёт: `docs/drafts/agy_trade_buy_asset_zero_balance_round1_review.md`.
P1 нет, вердикт «чинить и коммитить».

Триаж после самостоятельной проверки по исходникам:

**Берём в этот коммит:**

- P2-1 `routers/trade.py` шаг 2: `BuyAssetCallbackData(answer: str)` — pydantic
  `str`, а `Balance.asset_code` в `other/mytypes.py:316` — `Optional[str]`.
  `pack()` с `None` упадёт `ValidationError` и оборвёт хендлер. Соседний хендлер
  шага 3 уже защищается (`if ... asset.asset_code is None: continue`), значит в
  этой ветке источник `None` признан возможным. Добавляем `not token.asset_code`
  в условие шага 2 — наша правка и есть место, куда этот guard логично поставить.
- Тесты (пункты 1 и 2 из отчёта): точный текст кнопки (`EURMTL (0)`,
  `XLM (18.6614923)`) и сквозная проверка шага 3 (state → `selling_sum`,
  `receive_asset_code`/`receive_asset_issuer` в FSM).

**В backlog (не в этом диффе, pre-existing и не ломает согласованный сценарий):**

- P2-2: дубликаты `asset_code` с разными issuer и отсутствие `break` в циклах
  шагов 2–3. Амбигvity существовала и до нас; дедупликация меняет выбор issuer.
- P3-1: двойной `callback.answer()` при клике по активу с нулевым балансом на
  шаге 2 (срабатывает только на крафченном callback: нулевой баланс не
  показывается на шаге 1).
- P3-2: мёртвый `if asset.asset_code is None: continue` внутри ветки
  `asset.asset_code == answer`.
- P3-3: `receive_asset_min_sum` пишется в state и нигде не читается (проверено
  `grep`: `routers/trade.py:674`, `routers/swap.py:786`, читателей нет).
- P3-4: лимит кнопок Telegram при >99 трастлайнов — нужна пагинация, это
  отдельная задача.

## Files/Directories To Change

- `bot/routers/trade.py` — guard `not token.asset_code` в шаге 2.
- `bot/tests/routers/test_trade.py` — точные тексты кнопок + шаг 3.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> "проверку аги сделай (скил такой)" — запуск скилла `agy-review`, который явно
> предписывает чинить подтверждённые must-have находки сразу и покрывать их
> тестом, в тех же путях, что и исходный фикс (`bot/routers/trade.py`,
> `bot/tests/routers/test_trade.py`).

## Change Plan

1. [x] `routers/trade.py`: `if not token.asset_code or token.asset_code ==
   asset.asset_code: continue` в шаге 2.
2. [x] `tests/routers/test_trade.py`: регрессионный тест проверяет точные
   подписи кнопок (`EURMTL (0)`, `XLM (18.6614923)`), а не вхождение подстроки.
3. [x] Тот же тест: клик по `EURMTL` на шаге 3 → state `selling_sum`,
   `receive_asset_code == "EURMTL"`, `receive_asset_issuer == VALID_ISSUER`.
4. [x] Круг 2 ревью (`agy`, только P1 и регрессии): отчёт
   `docs/drafts/agy_trade_buy_asset_zero_balance_round2_review.md` — новых P1 нет,
   регрессий нет, вердикт «коммитить». Круг 3 не нужен (диф маленький, P1 пусто).
5. [x] `just fmt`, `just lint`, `just test-fast` (712), `pytest tests/routers`
   (326), `just test-e2e-smoke` (146), `just arch-test` — чисто.

## Risks / Open Questions

- Guard `not token.asset_code` теоретически меняет поведение: актив без кода
  больше не появится в клавиатуре шага 2. Раньше он там появлялся только при
  ненулевом балансе, но всё равно падал на `pack()` — так что это чистый фикс.
- Дедупликацию по `asset_code` не делаем: она меняет выбор issuer для оффера,
  это продуктовое решение, а не ремонт бага.

## Verification

- `pytest tests/routers/test_trade.py` — зелёный, включая расширенный тест.
- Полный прогон: `just test-fast`, `pytest tests/routers`, `just test-e2e-smoke`.
- Круг 2 `agy`: новых P1 и регрессий от фиксов нет (или зафиксированы).
