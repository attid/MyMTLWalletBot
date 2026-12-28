# Wallet API Mainnet

## Files/Directories To Change
- wallet_api/, bot/, pwa/, docs/, Dockerfile.wallet-api, docker-compose.yml, docker-compose.testnet.yml, .github/workflows/, .env.template

## Edit Permission
- [x] Allowed paths confirmed by user. «Да, все перечисленные пути»
- [x] No edits outside listed paths.

## Change Plan
- [x] Отдельный режим Mainnet для привязки, просмотра и отзыва. Без серверной подписи.
- [x] Подключить бот и PWA к серверной привязке.
- [x] Образ, Compose, миграция, инструкция.
- [x] Проверки изоляции, тесты и сборки.

## Verification
- just wallet-api-check (141), just check-fast (786), 28 router tests,
  just pwa-check (35 unit, 44 browser), production PWA build.
- Локальный стенд с кодом из рабочей копии, существующим контейнером
  зависимостей API, Caddy, изолированной Firebird 4, Redis, mTLS и Chromium
  с виртуальным Passkey. Команды бота имитированы клиентом mTLS.
  Два кошелька владельца доступны, чужой исключён. Проверены имя из
  адресной книги, отзыв отдельного адреса и 401 после отзыва устройства.
- Рабочая БД не изменялась. Развёртывание и проверка с реальным Telegram
  описаны в [инструкции](../../runbooks/wallet-mainnet.md).
