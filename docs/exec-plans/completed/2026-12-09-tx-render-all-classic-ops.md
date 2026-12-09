# tx-render-all-classic-ops: tx_render: все классические операции

## Context

После `tx-render-pool-ops` fallback «Неизвестная операция» перестал прятать
неизвестные типы, и сразу проявился частый случай: редактирование оффера
(`ManageSellOffer`) в превью `eurmtl.me/sign_tools` показывается как
«Неизвестная операция». Аудит SDK 11.1.0 (27 типов операций) против
`_render_op`: не рендерятся 12 классических типов — офферы
(`ManageSellOffer`, `ManageBuyOffer`, `CreatePassiveSellOffer`),
`ClaimClaimableBalance`, `SetTrustLineFlags`, `AllowTrust`, `Clawback`,
`ClawbackClaimableBalance`, `BeginSponsoringFutureReserves`,
`EndSponsoringFutureReserves`, `RevokeSponsorship`, `BumpSequence`.

Попутно найден ещё один молчаливый пропуск в том же файле: `_asset_str`
вызывает `asset.is_native()` без проверки, а `LiquidityPoolId` (trustline на
доли пула — обычный шаг перед LP-deposit) этого метода не имеет →
исключение → строка `ChangeTrust` к пулу выбрасывается.

Решение (подтверждено владельцем): закрыть все 12 типов + сделать
`_asset_str` устойчивым к `LiquidityPoolId`. Редкие/устаревшие
`ExtendFootprintTTL`, `RestoreFootprint`, `Inflation` остаются на fallback.
Смешанные Soroban+classic транзакции в `routers/sign.py` — вне рамок
(не подтверждено).

## Files/Directories To Change

- `bot/other/tx_render.py` — ветки рендера для 12 типов операций; helper
  `_price_str` (десятичная цена, унификация с пулом), `_balance_id_str`,
  `_trustline_flags_str`; `_asset_str` устойчив к `LiquidityPoolId`.
- `bot/tests/other/test_tx_render.py` — тесты на каждый новый тип (через
  `TransactionBuilder` → XDR → `render_classic_ops`), на `RevokeSponsorship`
  по каждому виду записи, на `ChangeTrust` к пулу.

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Вот то, что в один два и в один три есть, как бы да, они все нужны.» — на
> вопрос 3.1 «Делаю весь список … в `bot/other/tx_render.py` + тесты в
> `bot/tests/other/test_tx_render.py`».

## Change Plan

1. [x] `tx_render.py`: офферы (`ManageSellOffer` / `ManageBuyOffer` /
       `CreatePassiveSellOffer`) с десятичной ценой; `цена` пула унифицирована.
2. [x] `tx_render.py`: `ClaimClaimableBalance`, `BumpSequence`, `Clawback`,
       `ClawbackClaimableBalance`, `AllowTrust`, `SetTrustLineFlags`,
       `BeginSponsoringFutureReserves`, `EndSponsoringFutureReserves`.
3. [x] `tx_render.py`: `RevokeSponsorship` по виду записи (аккаунт, trustline,
       оффер, data, баланс, подписант, пул).
4. [x] `tx_render.py`: `_asset_str` не падает на `LiquidityPoolId`.
5. [x] Тесты на все новые ветки.
6. [x] Документация: публичный контракт не меняется — не требуется.
7. [x] Run `just lint`, `just arch-test`, `just test-fast`, `tests/routers/test_sign.py`.

## Risks / Open Questions

- `RevokeSponsorship` диспатчится по непустому под-объекту (account_id /
  trustline / offer / data / claimable_balance_id / signer /
  liquidity_pool_id), без импорта enum — при пустом виде остаётся только имя.
- Цена оффера — десятичная с 7 знаками (Stellar amounts), не дробь n/d.

## Verification

- `uv run --package mmwb-bot pytest tests/other/test_tx_render.py -q` — зелёный.
- `just lint`, `just arch-test`, `just test-fast` — зелёные.
