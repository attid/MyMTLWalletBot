# trade-buy-asset-zero-balance: Шаг 2 ордера: показывать покупаемый актив с нулевым балансом

## Context

Репорт: нельзя выставить ордер на продажу MTLANDY за EURMTL — на втором шаге
(«за что покупаем») EURMTL не появляется в списке, хотя трастлайн открыт.

Проверено по сети и по коду:

- `GD5JE7SL…MTLANDY` — эмитент MTLANDY, его балансы: XLM 18.66, EURMTL **0.0**,
  USD/USDC/USDM 0.0, MTLANDY показывается ботом как `unlimited`
  (`core/use_cases/wallet/get_balance.py:132-143` добавляет self-issued активы).
- Шаг 2, `routers/trade.py:603-606`, отбрасывает кандидатов с балансом `<= 0`:
  `if my_float(token.balance) <= 0.0 or token.asset_code == asset.asset_code`.
  EURMTL = 0 → кнопка не рисуется. Для **покупаемого** актива баланс не важен,
  достаточно трастлайна: текстовый флоу `/trade` (`routers/trade.py:395`)
  проверяет только наличие линии.

История: фильтр пришёл из коммита `4d7d7a1` (19.01.2026, автор — владелец),
«hide tokens with zero balance from asset selection keyboards». В `send.py` и в
списке «что отдаём» у `swap.py` это правило корректно, на шаге 2 ордера —
коллатеральный ущерб: клавиатура «что получаем» получила фильтр «что отдаём».

Баг не свежий (январь 2026), агентской регрессии нет.

## Files/Directories To Change

- `bot/routers/trade.py` — `cq_trade_choose_token_sell`: убрать условие по
  балансу, оставить только исключение продаваемого актива.
- `bot/tests/routers/test_trade.py` — регрессионный тест: продаём self-issued
  актив (`balance="unlimited"`) у эмитента, EURMTL с нулевым балансом должен
  быть в клавиатуре шага 2, сам продаваемый актив — нет.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> "да это явная бага, надо исправлять" — после явного перечисления путей
> `bot/routers/trade.py` + `bot/tests/routers/test_trade.py` и описания фикса.

## Change Plan

1. [x] `routers/trade.py`: в шаге 2 осталось только `token.asset_code ==
   asset.asset_code`; подпись кнопки не менялась (нулевой баланс показывается
   как `(0)`).
2. [x] `tests/routers/test_trade.py`: тест
   `test_cq_trade_choose_token_sell_lists_zero_balance_buy_asset` —
   `MTLANDY unlimited` + `EURMTL 0.0` + `XLM 18.66`, клик по MTLANDY →
   в `reply_markup` есть `EURMTL` и `XLM`, нет `MTLANDY`.
3. [x] Шаг 1 (`cmd_sale_new_order`) не тронут: фильтр по балансу там корректен,
   эмитент получает `unlimited`.
4. [x] `just fmt`, `just lint`, `just arch-test`, `just test-fast` (712),
   `pytest tests/routers` (326), `just test-e2e-smoke` (146).

## Risks / Open Questions

- Пользователь теперь может выбрать покупаемый актив, которого у него нет вовсе
  (только трастлайн) — это ожидаемое поведение для оффера, но в списке появятся
  пары, по которым нет стакана. Свёрнутость/порядок не меняем, чтобы не
  расширять скоуп.
- Если когда-нибудь решим помечать такие кнопки `(0)`, это уже UX-задача.

## Verification

- `pytest tests/routers/test_trade.py` — 19 passed (18 старых + новый).
- `pytest tests/routers` — 326 passed.
- `just test-fast` — 712 passed; `just test-e2e-smoke` — 146 passed.
- `just fmt`, `just lint`, `just arch-test` — чисто.
- Before/after на данных из репорта: кошелёк-эмитент `GD5JE7SL…MTLANDY`
  (`MTLANDY unlimited`, `EURMTL 0.0`, `XLM 18.66`) — раньше шаг 2 рисовал
  пустой список, теперь `EURMTL (0)` и `XLM (18.6614923)`.
