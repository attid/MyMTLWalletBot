# Wallet audit fixes
## Files/Directories To Change
- pwa/, android/, bot/, wallet_api/, docker-compose.yml, .env.template, .github/workflows/, docs/
## Edit Permission
- [x] Allowed paths confirmed by user. «Да, все перечисленные пути», «Да, разрешаю android/».
- [x] No edits outside listed paths.
## Change Plan
- [x] Изоляция, лимиты, отзыв и сертификаты.
- [x] Комиссия, Android и сборка Mainnet.
- [x] CI и проверки.

## Verification
- 786 быстрых тестов, 29 тестов роутеров, 142 теста API, 36 модульных
  и 44 браузерных проверки PWA. Svelte Check и Prettier прошли.
- Локальная production-сборка с перехватом всех запросов в Chromium.
  Проверены выбор Telegram и отмена подписи при комиссии выше 0,01 XLM.
- Firebird 4 на синтетических данных, отзыв при смене и снятии пароля,
  откат и изоляция владельца. Проверены Redis с паролем и права mTLS.
- Android остаётся Testnet. Проверены debug APK и эмуляция события блокировки.
- На рабочем окружении остаются проверка доверенного прокси, прав, Telegram
  и реальных устройств. Серверная подпись Mainnet выключена.
