# tx-render-pool-ops: tx_render: pool ops + unknown-op fallback

## Context

Превью `eurmtl.me/sign_tools` в боте для транзакции «Вывод XLM и XRP из пулов,
обмен на 10 000 USDC» показало только две `PathPaymentStrictReceive`; операции
вывода из пулов (`LiquidityPoolWithdraw`) исчезли молча.

Причина: `bot/other/tx_render.py::_render_op` знает ограниченный набор типов
операций и для остальных возвращает `None`, а `render_classic_ops` фильтрует
`None` (`if line:`). Ни строки пула, ни «неизвестная операция» в превью не
попадает. Сайт отдаёт полное XDR — это недочёт бота.

Решение (выбран владельцем, вариант 3.1): добавить ветки
`LiquidityPoolWithdraw` / `LiquidityPoolDeposit` и заменить `return None` на
fallback `Неизвестная операция: <тип>`, чтобы ни одна операция не пропадала
из превью без следа.

## Files/Directories To Change

- `bot/other/tx_render.py` — импорт `LiquidityPoolWithdraw`,
  `LiquidityPoolDeposit`; ветки рендера в `_render_op`; fallback для
  неизвестных типов вместо `return None`.
- `bot/tests/other/test_tx_render.py` — новые тесты на withdraw/deposit и на
  fallback; обновить `test_unsupported_operation_is_skipped`, который фиксировал
  старое поведение (молчаливый пропуск) — теперь ожидается строка fallback.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «31» — выбор варианта 3.1 («Полная: добавить в `_render_op` ветки
> `LiquidityPoolWithdraw` / `LiquidityPoolDeposit` (пул + суммы активов) и
> заменить `return None` на fallback `Неизвестная операция: <тип>` — ничего не
> пропадает молча. Файлы: `bot/other/tx_render.py` + тест в `bot/tests/`»).

## Change Plan

1. [x] `bot/other/tx_render.py`: ветки `LiquidityPoolWithdraw` (пул, min A / min B)
       и `LiquidityPoolDeposit` (пул, max A / max B, диапазон цены).
2. [x] `bot/other/tx_render.py`: fallback `Неизвестная операция: <тип>` вместо
       `return None`; обновить docstring `render_classic_ops`.
3. [x] `bot/tests/other/test_tx_render.py`: тесты withdraw / deposit / fallback;
       обновить тест на молчаливый пропуск.
4. [x] Документация: контракт публичных API не меняется — не требуется.
5. [x] Run `just check-fast` (lint + test-fast + arch-test).

## Risks / Open Questions

- В `LiquidityPoolWithdraw`/`Deposit` нет кодов активов пула — только хэш
  pool id. Строка показывает короткий id пула и суммы; названия активов можно
  добавить отдельной задачей (подсчёт pool id из пар активов транзакции или
  запрос к Horizon) — вне рамок этой правки.
- Fallback теперь выдаёт строку и для `InvokeHostFunction`, если
  `render_soroban_sub_invocations` ничего не вернуло (sign.py вызывает
  `render_classic_ops` только при пустом soroban-превью). Это ожидаемо:
  лучше явно видеть неизвестную операцию, чем пустое превью.

## Verification

- `uv run pytest bot/tests/other/test_tx_render.py -q` — все тесты зелёные.
- `just check-fast` — зелёный.
