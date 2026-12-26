# B4.2–B4.7b · Локальный Testnet

Реализован первый слой [контракта](../api/wallet-b4.md). Использовать только
одноразовые тестовые аккаунты. Проект Compose mmwb-wallet-testnet отделён
от основного compose. Нужны Docker Compose v2 с --wait или новее, Bash,
just, uv, CPython 3.12, Node 24, pnpm 11.23.0, OpenSSL, curl и jq.

## Запуск из корня

~~~sh
cd pwa
pnpm install --frozen-lockfile --ignore-scripts
pnpm exec playwright install chromium
cd ..
just wallet-testnet-up
~~~

Команда проверяет API, собирает статический клиент, создаёт отдельный
случайный пароль тестового Firebird при первом запуске, поднимает контейнеры
и проверяет HTTPS и сети. Во время пересборки статические файлы меняются.
Не запускать во время операции в кошельке. Локальный каталог wallet_api/.local
исключён из Git и контекста сборки API. Не копировать туда production secrets.

| Контейнер | Назначение | Сети |
|---|---|---|
| gateway | Caddy, TLS для localhost, единственная привязка к хосту 127.0.0.1:8443 | edge, frontend, api_net |
| static | Caddy, pwa/build только для чтения | frontend |
| api | FastAPI без токена бота, ключей и доступа к хранилищам | api_net, device |
| link-device | Регистрация, сессии и подпись с отдельным ключом Testnet | device, data, lookup |
| link-telegram | Выбор прав и отзыв от имени Telegram, создание заявок | telegram, data, lookup |
| horizon | Только GET публичного аккаунта в Horizon Testnet | lookup, edge |
| dispatch | Отправка подписанного Testnet XDR в Horizon, без ключей кошельков | data, dispatch_net |
| redis | Отдельное временное хранилище, без данных бота | data |
| firebird | Временная БД регистрации, проверка SQL | data |

Все сети кроме edge и dispatch_net внутренние. API обращается к link-device, бот — к
link-telegram. Эти два контейнера имеют доступ к data. По умолчанию внешние
POST отключены. Условия запуска и проверки привязки описаны в
[B4.3–B4.7b](wallet-link-testnet.md). Для сессии API передаёт в link-device
только cookie __Host-mtl. Серверная подпись по умолчанию отключена.

## Проверка и остановка

~~~sh
just wallet-api-check
just wallet-testnet-smoke
curl --cacert wallet_api/.local/ca.crt https://localhost:8443/api/v1/health
curl --cacert wallet_api/.local/ca.crt https://localhost:8443/api/v1/capabilities
just wallet-testnet-offline
just wallet-testnet-down
~~~

Ожидаем status=ok, network=testnet, linking=false и signing=false.
Health относится к процессу API. Smoke дополнительно проверяет публикацию
портов, членство в сетях, статическую страницу, запрет чужого Origin, POST
и несуществующих маршрутов. Offline останавливает только тестовый API,
проверяет 502, в одноразовом Chromium создаёт локальный кошелёк и открывает
его повторно без сети. Обработчик EXIT восстанавливает API. При аварийном
прерывании повторить wallet-testnet-up. Down удаляет контейнеры и сети,
данные Redis и тестовой БД временные. Именованный том локального CA остаётся.

HTTPS имеет собственный origin, поэтому кошельки с http://127.0.0.1:4173
там не появятся. CA Caddy не устанавливается в ОС. Обычный браузер может
не доверять сертификату. Smoke получает публичный сертификат CA из локального
контейнера. Для одноразового Chromium проверяет цепочку и имя через Node TLS
и разрешает конкретный открытый ключ сертификата только в этом процессе.
Не отключать проверку TLS глобально.

## Зависимости

У wallet_api независимый uv workspace. Изменение корневого workspace
потребовало бы также изменить перечень манифестов в существующих Dockerfile.
При обновлении зависимостей в wallet_api синхронизировать uv.lock и
requirements.txt через uv lock и uv export --frozen --no-dev --no-emit-project
--no-header -o requirements.txt. Контейнер устанавливает колёса и собирает firebirdsql из исходного архива
с обязательной проверкой хешей. Отдельные проверки стенда запускаются локально.
