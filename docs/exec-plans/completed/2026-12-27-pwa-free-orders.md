# Ордера, трастлайны и собственные активы Testnet
## Files/Directories To Change
- pwa/, wallet_api/, bot/other/stellar_xdr.py, bot/tests/, docs/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
## Change Plan
1. [x] Подпись ордеров и трастлайнов бесплатных кошельков.
2. [x] Свободный резерв XLM и отображение собственных активов.
3. [x] Проверки Testnet и документация.

## Verification

- 123 теста Wallet API, 41 тест правил и подписи Telegram.
- 33 модульных и 32 браузерных проверки PWA.
- Playwright на локальном стенде с виртуальным Passkey. Два бесплатных
  кошелька открыли и закрыли линию, создали, изменили и отменили ордер.
  Все десять транзакций подтверждены Stellar Testnet.
- Продажа и расчёт обмена собственного токена без линии проверены
  модульно. Для реального обмена необходим маршрут.
- changeTrust e5bdd363ea4cfee95c22c34c78c7108cbb9f72efe24876222f3ac2f1c937c809
- changeTrust 8a9298875f7f051af4840600d516f123346f4a78af0a672a8679aca9c99870b1
- manageSellOffer 05508f25dea164ef3f4aea67a8eb102b145c656437f13e6cfac28ade3a1ea61a
- manageSellOffer 4048ae429385bf0503bf26b36df0844f5a9e14fbe8416ac7cf1c6db1ec68b828
- manageSellOffer a590f524afca352c62553ebe8b1408461b1729160a9aba8479e4dc2f3f718d17
- changeTrust cad42abde31248cbdf84e4dc64207ce03d14846530e761c55e7ef36fd40f322c
- changeTrust d3a47d60c3febde5510816a57cdd6167c9af68128cada882e8d1d4a31f676aab
- manageSellOffer 6fc660b9969465fa4fa87a252c9c14c9b7d583d9700daea3b0b61ce03c2696c8
- manageSellOffer 7f450994b8ac62e3f652a5640b501fe7aedf1c20d34963c7a5d6c8b9eeac58c9
- manageSellOffer d9b5a7ac9f6cd5fae634302e9c5202887f7321cefc3fffab07b067ed262a947b
