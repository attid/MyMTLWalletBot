# Testing Guidelines / Правила тестирования

**Запуск тестов:** `uv run pytest`

## ⚠️ Критическое правило: Database Commits

**ВАЖНО:** `db_pool.get_session()` **НЕ делает автокоммит**. Все тесты, которые проверяют сохранение данных, **ДОЛЖНЫ** включать проверку commit.

### Обязательная проверка persist после изменений:

```python
@pytest.mark.asyncio
async def test_data_persists():
    # Modify data in one session
    async with db_pool.get_session() as session:
        repo = factory.get_user_repository(session)
        await repo.update_lang(user_id, "en")
        await session.commit()  # ОБЯЗАТЕЛЬНО!
    
    # Verify in NEW session (simulates separate read)
    async with db_pool.get_session() as session:
        repo = factory.get_user_repository(session)
        user = await repo.get(user_id)
        assert user.lang == "en"  # Данные должны сохраниться
```

**Если тест НЕ проверяет persist через новую сессию - он неполный!**

## Принципы ("философия тестов")

### 1. Минимум моков — Максимум реального кода

**Мокать только "последнюю милю":**
- ✅ БД (репозитории, session)
- ✅ Stellar Network (StellarService)
- ✅ Telegram API (bot.send_message)
- ❌ НЕ мокать клавиатуры — пусть отработает реальный код
- ❌ НЕ мокать утилиты (float2str, my_round)
- ❌ НЕ мокать локальную бизнес-логику

```python
# ❌ ПЛОХО: мокаем всё подряд
with patch("routers.swap.jsonpickle.decode"), \
     patch("routers.swap.stellar_get_market_link"), \
     patch("keyboards.common_keyboards.get_return_button"):
    ...

# ✅ ХОРОШО: мокаем только внешние зависимости
mock_app_context.stellar_service.get_balances.return_value = [...]
mock_app_context.repository_factory.get_wallet_repository.return_value = mock_repo
await handler(message, state, session, app_context=mock_app_context)
# Клавиатуры и утилиты работают по-настоящему
```

### 2. Dependency Injection вместо patch()

**Новые тесты должны:**
- Использовать `app_context` для получения зависимостей
- Передавать моки через параметры, а не патчить модули
- Быть устойчивы к рефакторингу импортов

### 3. Запрет на мокирование StellarService (Используйте mock_horizon)

**Проблема:** Мокирование методов `StellarService` (например, `build_payment_transaction`) скрывает ошибки в бизнес-логике формирования транзакций.

**Решение:** Вместо мока сервиса, используйте **реальный** `StellarService`, подключенный к `mock_horizon`.

```python
# ❌ ПЛОХО: Тестируем мок, а не код
ctx.stellar_service.build_payment_transaction.return_value = "XDR"

# ✅ ХОРОШО: Тестируем реальный сервис с эмулятором сети
# (В conftest.py router_app_context уже настроен так)
mock_horizon.set_account(source_pub, balances=[...])
await handler(...)
# Проверяем, что ушло в сеть
reqs = mock_horizon.get_requests("transactions")
```

```python
# ❌ ПЛОХО: хрупкий patch по пути модуля
with patch("routers.swap.SqlAlchemyUserRepository") as MockRepo:
    ...

# ✅ ХОРОШО: DI через app_context
mock_app_context = create_mock_app_context()
mock_app_context.repository_factory.get_user_repository.return_value = mock_user_repo
await cmd_swap_sum(message, state, session, app_context=mock_app_context)
```

### 3. Строгие моки (Strict Mocks) — `spec=...`

**Проблема:** Обычный `AsyncMock` "всеяден" — он примет любые аргументы, даже если они не существуют в реальном классе. Это скрывает баги (например, `TypeError: unexpected argument`).

**Правило:** При создании моков для Сервисов, Репозиториев и Сущностей **ОБЯЗАТЕЛЬНО** указывайте `spec`.

```python
from infrastructure.services.stellar_service import StellarService

# ❌ ПЛОХО: Пропустит ошибку service.method(wrong_arg=1)
mock_service = AsyncMock()

# ✅ ХОРОШО: Упадет с TypeError, если аргументы неверны
mock_service = AsyncMock(spec=StellarService)
```

**Критически важно для:**
- `StellarService`
- Всех Репозиториев (`IUserRepository` и т.д.)
- Сущностей (`Wallet`, `User`)

### 4. Каскадная валидация

Если функция вызывает другую локальную функцию — пусть она отработает.
Тест должен проверять конечный результат, а не промежуточные вызовы.

```python
# ❌ ПЛОХО: мокаем промежуточный вызов
with patch("routers.send.cmd_send_04") as mock:
    await cmd_send_01(...)
    mock.assert_called()  # Тестируем реализацию, а не поведение

# ✅ ХОРОШО: проверяем конечный результат
await cmd_send_01(...)
# Проверяем что отправлено правильное сообщение, правильная клавиатура
assert "expected_text" in sent_message.text
assert len(keyboard.inline_keyboard) == 3
```

---

## Что можно и нужно мокать

| Категория | Мокать? | Почему |
|-----------|---------|--------|
| БД (repositories) | ✅ Да | Внешняя зависимость, медленно |
| Stellar API | ✅ Да | Внешняя сеть, нестабильно |
| Telegram Bot API | ✅ Да | Внешняя сеть |
| config | ⚠️ Иногда | Только если нужны специфичные значения |
| Клавиатуры | ❌ Нет | Локальная логика, пусть работает |
| Утилиты (float2str) | ❌ Нет | Чистые функции, быстрые |
| jsonpickle | ❌ Нет | Локальная сериализация |
| Другие хендлеры | ❌ Нет | Интеграция важна |

---

## Структура теста

```python
@pytest.mark.asyncio
async def test_handler_name(mock_session, mock_callback, mock_state):
    # 1. Arrange: подготовка mock_app_context
    mock_app_context = MagicMock()
    mock_app_context.localization_service.get_text.return_value = "text"
    mock_app_context.repository_factory.get_wallet_repository.return_value = mock_wallet_repo
    mock_app_context.stellar_service.get_balances.return_value = [mock_balance]
    
    # 2. Act: вызов тестируемой функции
    await cmd_handler(mock_callback, mock_state, mock_session, app_context=mock_app_context)
    
    # 3. Assert: проверка результатов
    mock_callback.answer.assert_called_once()
    # Проверяем реальное поведение, не моки
```

---

## Mock Servers

### mock_telegram (Telegram API)

Фикстура для эмуляции Telegram Bot API. Запускает локальный HTTP сервер, который имитирует Telegram API.

**Использование:**
```python
@pytest.mark.asyncio
async def test_handler(mock_telegram, router_app_context):
    # mock_telegram автоматически собирает все запросы к Telegram API
    await handler(message, state, session, app_context=router_app_context)
    
    # Проверка отправленных сообщений
    sent = get_telegram_request(mock_telegram, "sendMessage")
    assert "expected_text" in sent["data"]["text"]
```

### mock_horizon (Stellar API)

Фикстура для эмуляции Stellar Horizon API. Позволяет:
- Настраивать ответы для аккаунтов, офферов, путей
- Проверять что именно отправлялось в Horizon
- Использовать реальный `StellarService` вместо моков

**Использование:**
```python
@pytest.mark.asyncio
async def test_stellar_operation(mock_horizon, router_app_context):
    # Настройка тестовых данных
    mock_horizon.set_account("GXXX...", balances=[
        {"asset_type": "native", "balance": "100.0"}
    ])
    
    # router_app_context уже содержит реальный StellarService,
    # подключенный к локальному mock_horizon.
    await handler(...)
    
    # Проверка запросов к Horizon
    requests = mock_horizon.get_requests("accounts")
    assert len(requests) == 1
```

---

## Общие фикстуры (conftest.py)

### mock_app_context

Создаёт стандартный mock AppContext для DI-based тестов.

```python
@pytest.fixture
def mock_app_context():
    """Создаёт стандартный mock AppContext для тестов."""
    ctx = MagicMock()
    ctx.localization_service = MagicMock()
    ctx.stellar_service = AsyncMock() # Default mock, overridden in router_app_context
    ctx.repository_factory = MagicMock()
    ctx.use_case_factory = MagicMock()
    ctx.bot = AsyncMock()
    return ctx
```

### RouterTestMiddleware

Стандартный middleware для тестов роутеров. Автоматически инжектит `session` и `app_context` в обработчики.

```python
class RouterTestMiddleware(BaseMiddleware):
    def __init__(self, app_context):
        self.app_context = app_context

    async def __call__(self, handler, event, data):
        data["session"] = mock_session
        data["app_context"] = self.app_context
        return await handler(event, data)
```

### router_bot

Создаёт реальный экземпляр `Bot`, подключенный к `mock_telegram`.

```python
@pytest.fixture
async def router_bot(mock_telegram, telegram_server_config):
    """Creates a Bot instance connected to mock Telegram server."""
    session = AiohttpSession(api=TelegramAPIServer.from_base(telegram_server_config["url"]))
    local_http_session = await session.create_session()
    bot = Bot(token=TEST_BOT_TOKEN, session=session)
    yield bot
    # The mock server is plain HTTP; bypass Aiogram's SSL shutdown delay.
    await local_http_session.close()
```

Router modules must not create their own `Bot` or `AiohttpSession` fixtures.
Use `router_bot`/`router_app_context`. When a test must assert database calls,
pass the shared `mock_session` to `RouterTestMiddleware(app_context, session)`.

### router_app_context

Комбинирует `mock_app_context` с реальным `bot` и реальным `StellarService`, подключенными к мок-серверам.

```python
@pytest.fixture
async def router_app_context(mock_app_context, router_bot, horizon_server_config, mock_horizon):
    """Standard app_context for router tests."""
    from infrastructure.services.stellar_service import StellarService
    mock_app_context.bot = router_bot
    mock_app_context.dispatcher = Dispatcher()
    mock_app_context.stellar_service = StellarService(horizon_url=horizon_server_config["url"])
    return mock_app_context
```

---

## Helper функции

### create_callback_update

Создаёт Update с callback query для тестов.

```python
def create_callback_update(
    user_id: int, 
    callback_data: str, 
    update_id: int = 1,
    message_id: int = 1, 
    username: str = "test"
) -> types.Update
```

### create_message_update

Создаёт Update с сообщением для тестов.

```python
def create_message_update(
    user_id: int, 
    text: str, 
    update_id: int = 1,
    message_id: int = 1, 
    username: str = "test"
) -> types.Update
```

### get_telegram_request

Извлекает запросы из `mock_telegram` по методу API.

```python
def get_telegram_request(mock_telegram: list, method: str, last: bool = True):
    """
    Args:
        mock_telegram: List of received requests from mock_telegram fixture
        method: Telegram API method name (e.g. "sendMessage", "answerCallbackQuery")
        last: If True, return only the last matching request. Otherwise return all.
    
    Returns:
        Single request dict if last=True, list of requests otherwise, or None if not found.
    """
```

---

## Эталонный пример

**`tests/routers/test_send.py`** — образцовый файл, демонстрирующий правильное тестирование:

- ✅ Использует `mock_telegram` для Telegram API
- ✅ Использует `mock_horizon` для Stellar API
- ✅ Применяет Dependency Injection через `app_context`
- ✅ Минимум моков — максимум реального кода
- ✅ Проверяет конечные результаты, а не промежуточные вызовы
- ✅ Использует helper функции для создания Update объектов

**Рекомендуется изучить этот файл перед написанием новых тестов.**

---

## Миграция существующих тестов

Существующие тесты с `patch()` продолжат работать.
При изменении тестов — переводить на новый подход.

**Приоритет миграции:**
1. Тесты, которые часто ломаются при рефакторинге
2. Тесты с большим количеством patch (>3)
3. Новые тесты для роутеров без покрытия


**Any router tests without `mock_telegram` are considered invalid.**

---

# Правила тестирования и именования

## 1. Структура Директорий

Мы используем вложенную структуру, зеркальную исходному коду:

- `tests/routers/` — Тесты для роутеров (`routers/*.py`)
- `tests/core/` — Тесты бизнес-логики (`core/`)
- `tests/infrastructure/` — Тесты репозиториев и адаптеров (`infrastructure/`)
- `tests/other/` — Тесты утилит и прочего (`other/`)

**Соглашение об именовании:**
`routers/<name>.py` -> `tests/routers/test_<name>.py`

**Примеры:**
- `routers/admin.py` -> `tests/routers/test_admin.py`
- `routers/send.py` -> `tests/routers/test_send.py`
- `routers/wallet_setting.py` -> `tests/routers/test_wallet_setting.py`

## 2. Изоляция контента

Файл тестов `tests/routers/test_<name>.py` должен содержать **ТОЛЬКО** тесты, относящиеся к функционалу, определенному в `routers/<name>.py`.
- Не смешивайте тесты для нескольких роутеров в одном файле (например, избегайте `test_trade_swap.py`).
- Если нужно протестировать общую логику, поместите её в `tests/routers/test_common.py` или в отдельный файл тестов.

## 3. Обязательное изучение и Правило mock_telegram

**Агенты и Разработчики:** Вы обязаны следовать этой структуре при добавлении или рефакторинге тестов. Если вы видите нарушение этого правила (например, `test_send_receive.py`), ваша цель — разбить его на отдельные файлы (`test_send.py` и `test_receive.py`) при работе над этими компонентами.

**ВАЖНО: Правило `mock_telegram`**

Любой тест роутера (интеграционный тест), который не использует фикстуру `mock_telegram`, считается **недействительным**.

**Почему?**
Фикстура `mock_telegram` (в `conftest.py`) запускает локальный эмулятор Telegram Bot API. Это критически важно, потому что:
1.  **Изоляция:** Тесты не должны пытаться делать запросы к реальным серверам Telegram.
2.  **Надежность:** Без мока `aiogram` может зависнуть на попытках соединения или упасть с сетевыми ошибками.
3.  **Верификация:** `mock_telegram` позволяет проверить, что именно бот "отправил" (какой текст, какие кнопки), анализируя перехваченные запросы.

Если ваш тест просто вызывает хендлер, но не мокает сервер, он либо сломается при попытке `answer()`, либо не проверит реальный сайд-эффект отправки сообщения.

## 4. Пилот `aiogram.test` (экспериментально)

`tests/aiogram_test_pilot/` — пилот `aiogram.test` (фейковый Telegram внутри
`aiogram`, без HTTP). Он не заменяет правило `mock_telegram` выше и не заменяет
`tests/routers/`: там проверяется транспорт (какие именно запросы ушли), здесь —
сценарий (юзер нажал кнопку из реальной клавиатуры, что стало с сообщениями).

- Тулкит экспериментальный (`aiogram[test]`, dev-зависимость), API может меняться
  до aiogram 4.0 — держитесь стабильной части: `bot_env`, `bot_user`, `bot_chat`,
  `BluePrint`, `CallLog`, `assert_handled_by`.
- Роутеры в проекте модульные синглтоны, поэтому в `conftest` пилота после теста
  вызывается `aiogram.test.detach_router(...)`, иначе следующий тест получит
  `RuntimeError: Router is already attached`.
- Новые сценарные тесты (клик по кнопке → следующий экран) стоит писать здесь;
  `tests/routers/` не мигрируем.
