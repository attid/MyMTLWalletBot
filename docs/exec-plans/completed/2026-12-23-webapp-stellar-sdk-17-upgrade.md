# webapp-stellar-sdk-17-upgrade: stellar-sdk 17.5 в мини-аппе

## Context

После обновления бота (`ec42b98`, stellar-sdk 11.1 → 17.1) транзакция по ссылке
`eurmtl.me/sign_tools/<hash>` доходит до мини-аппа, но в нём не подписывается.

- Мини-апп парсит и подписывает XDR не ботом, а JS-SDK в браузере:
  `webapp/templates/base.html` подключал `stellar-sdk 12.3.0` с cdnjs,
  `sign.html` (`doSign`) и `decode.html` вызывают `new StellarSdk.Transaction(...)`.
- JS 12.3.0 не знает host-функцию типа 3 (`HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2`):
  `XDR Read Error: unknown HostFunctionType member for value 3` — на экране
  подписи тост, подпись не создаётся.
- Пакет `stellar-sdk` (unscoped) заморожен на 13.3.0 (апрель 2025, XDR
  Protocol 23), на cdnjs более новых версий нет. SDK переехал в
  `@stellar/stellar-sdk`, актуальная версия — 17.5.0.

Выбор владельца — вариант Б: `@stellar/stellar-sdk@17.5.0` через jsDelivr
(актуальный SDK на уровне бота, бандл меньше; минус — другой внешний хост
для этого тега). Альтернатива А (`stellar-sdk 13.3.0` на cdnjs) и В (положить
бандл в `webapp/static/`) отклонены.

## Files/Directories To Change

- `webapp/templates/base.html` — URL подключаемого JS-SDK (одна строка).

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> «Б» — выбор варианта Б в ответ на вопрос 13.1, где было названо: «правка одна
> строка в `webapp/templates/base.html`, затем план, коммит, пуш и публикация
> образа `mmwb-webapp`».

## Change Plan

1. [x] `webapp/templates/base.html`: `stellar-sdk/12.3.0/stellar-sdk.min.js`
   (cdnjs) → `@stellar/stellar-sdk@17.5.0/dist/stellar-sdk.min.js` (jsDelivr).
2. [x] Проверить, что бандл по этому URL совпадает с npm-пакетом и что в
   браузере загружается глобальный `StellarSdk`, парсит и подписывает фикстуры.
3. [x] Прогоны: существующие тесты шаблонов мини-аппа, `just check-fast`;
   секция Verification заполнена фактическими результатами.

## Risks / Open Questions

- Внешний хост для этого тега сменился с cdnjs на jsDelivr. Сам мини-апп уже
  грузит скрипты с jsDelivr с 12.08.2026 (`sealedbox.html`, libsodium), то есть
  хост в эксплуатации не новый. URL мини-аппа в репозитории нет (только
  `WEBAPP_URL` в окружении сервера), заголовки боевого прокси не смотрел; в коде
  мини-аппа CSP нет.
- В реальном Telegram-клиенте не проверялось — только headless Chromium.
- Бандл грузится с CDN без SRI (как и раньше с cdnjs): это код, который
  работает с приватными ключами в браузере. SRI для 17.5.0:
  `sha384-aNdKfB2RHoGc/Ywyjf+Uuen9CehQ/YPSLNiD8kYm1EyaTmGwXOwKeou7PYdo1rqm`.
- Регрессионного теста на версию SDK в `base.html` нет: существующие тесты
  шаблонов проверяют только `decode.html`, `i18n.js` и `sealedbox`.

## Verification

Выполнено на рабочем дереве (HEAD `ec42b98` + правка).

- `git diff`: одна строка в `webapp/templates/base.html`.
- Бандл по новому URL побайтово совпадает с `dist/stellar-sdk.min.js` из
  npm-пакета `@stellar/stellar-sdk@17.5.0`: 838 978 байт, sha256
  `22e181ee26d454b446b6ce1906842d007d59a3747d9e6a87109c45749eb367d7`
  (12.3.0 с cdnjs — 888 144 байта).
- Все пять страниц мини-аппа (`/sign`, `/decode`, `/import`, `/settings`,
  `/sealedbox`) рендерятся с новым тегом (`TestClient`, HTTP 200).
- Headless Chromium 156, страница с тем же `<script>`, что в отрендеренном
  шаблоне: глобальный `StellarSdk` есть; парсинг + подпись + обратный разбор
  всех 9 фикстур `bot/tests/fixtures` (6 Soroban, включая
  `tx8_deny_create_contract_v2`, и 3 классических). На JS 12.3.0 фикстура
  `tx8` не разбирается (ошибка выше).
- `just check-fast`: `ruff` и `mypy core` чисто, `test-fast` — 778 passed,
  `arch-test` прошёл.
