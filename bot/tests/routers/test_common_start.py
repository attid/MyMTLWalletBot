import os
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.fsm.storage.base import StorageKey

from infrastructure.services.localization_service import LocalizationService
from middleware.localization import LocalizationMiddleware
from routers.common_start import (
    router as start_router,
    SettingState,
)
from core.use_cases.user.update_profile import UpdateUserProfile
from middleware.notification_activity import NotificationActivityMiddleware
from core.domain.value_objects import Balance
from infrastructure.services.free_wallet_provisioning import MasterWallet
from tests.conftest import (
    RouterTestMiddleware,
    create_callback_update,
    create_message_update,
)


@pytest.fixture(autouse=True)
def cleanup_router():
    """Ensure router is detached after each test."""
    yield
    if start_router.parent_router:
        start_router._parent_router = None


@pytest.fixture
def setup_common_start_mocks(router_app_context):
    """
    Common mock setup for common_start router tests.
    """

    class CommonStartMockHelper:
        def __init__(self, ctx):
            self.ctx = ctx
            self._setup_defaults()

        def _persist_user_update(self, user):
            """Emulate repository update(): the next get_by_id() must see it."""
            self.user_repo.update.return_value = user
            return user

        def _setup_defaults(self):
            # User Repo
            self.user = MagicMock()
            self.user.user_id = 123
            self.user.lang = "en"
            self.user.can_5000 = 0
            self.user.default_address = None
            self.user_repo = MagicMock()
            self.user_repo.get_by_id = AsyncMock(return_value=self.user)
            self.user_repo.update = AsyncMock(side_effect=self._persist_user_update)

            # Wallet Repo
            self.wallet = MagicMock()
            self.wallet.public_key = (
                "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
            )
            self.wallet.is_free = False
            self.wallet.assets_visibility = "{}"
            self.wallet_repo = MagicMock()
            self.wallet_repo.get_default_wallet = AsyncMock(return_value=self.wallet)
            self.wallet_repo.get_info = AsyncMock(return_value="[Info]")
            self.wallet_repo.reset_balance_cache = AsyncMock()
            self.wallet_repo.normalize_default_wallets = AsyncMock(return_value=False)

            # Capture session to verify commit
            self.captured_session = None

            def get_wallet_repo(session):
                self.captured_session = session
                return self.wallet_repo

            self.ctx.repository_factory.get_wallet_repository.side_effect = (
                get_wallet_repo
            )

            def get_user_repo(session):
                return self.user_repo

            self.ctx.repository_factory.get_user_repository.side_effect = get_user_repo

            # Secret Service
            self.secret_service = AsyncMock()
            self.secret_service.is_ton_wallet.return_value = False
            self.ctx.use_case_factory.create_wallet_secret_service.return_value = (
                self.secret_service
            )

            # Balance Use Case
            self.balances = [
                Balance(
                    asset_code="EURMTL",
                    balance="100.0",
                    asset_issuer="GISS",
                    asset_type="credit_alphanum12",
                ),
            ]
            self.balance_uc = MagicMock()
            self.balance_uc.execute = AsyncMock(return_value=self.balances)
            self.ctx.use_case_factory.create_get_wallet_balance.return_value = (
                self.balance_uc
            )

            # Update Profile Use Case
            self.update_profile_uc = MagicMock()
            self.update_profile_uc.execute = AsyncMock()
            self.ctx.use_case_factory.create_update_user_profile.return_value = (
                self.update_profile_uc
            )

            # Register User Use Case
            self.register_uc = MagicMock()
            self.register_uc.execute = AsyncMock()
            self.ctx.use_case_factory.create_register_user.return_value = (
                self.register_uc
            )

            # Encryption Service
            self.ctx.encryption_service.encrypt = MagicMock(return_value="ENCRYPTED")

            # Notifier: provisioning never subscribes; /start subscribes once the
            # main screen is rendered.
            self.ctx.notification_service = MagicMock()
            self.ctx.notification_service.subscribe = AsyncMock()

            # Languages the bot ships (file stems in bot/langs/).
            self.ctx.localization_service.lang_dict = {"en": {}, "ru": {}, "ua": {}}

    return CommonStartMockHelper(router_app_context)


def get_latest_msg(mock_telegram):
    """Helper to get latest message or edit from mock_telegram."""
    msgs = [
        r for r in mock_telegram if r["method"] in ("sendMessage", "editMessageText")
    ]
    return msgs[-1] if msgs else None


def get_all_texts(mock_telegram):
    """Helper to get all texts from mock_telegram."""
    return " ".join(
        [
            m["data"].get("text", "")
            for m in mock_telegram
            if m["method"] in ("sendMessage", "editMessageText")
        ]
    )


def record_screen_when_subscribed(mock_telegram, subscribe):
    """Make the notifier subscription remember the screen on top at that moment."""
    screens: list[str] = []

    def _subscribe(public_key):
        latest = get_latest_msg(mock_telegram)
        screens.append(latest["data"]["text"] if latest else "")

    subscribe.side_effect = _subscribe
    return screens


def create_start_update_with_language(user_id: int, language_code):
    """`/start` update whose Telegram user carries a `language_code`.

    aiogram models are frozen, so the shared `create_message_update` result is
    rebuilt with `model_copy` instead of being mutated.
    """
    update = create_message_update(user_id, "/start")
    message = update.message
    return update.model_copy(
        update={
            "message": message.model_copy(
                update={
                    "from_user": message.from_user.model_copy(
                        update={"language_code": language_code}
                    )
                }
            )
        }
    )


@pytest.mark.asyncio
async def test_cmd_start_existing_user(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Test /start for existing user: should show balance."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123

    with patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")):
        await dp.feed_update(
            router_app_context.bot, create_message_update(user_id, "/start")
        )

    texts = get_all_texts(mock_telegram)
    assert "your_balance" in texts
    assert "EURMTL" in texts


@pytest.mark.asyncio
async def test_cmd_start_new_user(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """New user: register, activate, then straight to the main screen.

    There is no language picker any more (Telegram's `language_code` picks the
    language) and the notifier subscription waits until the main screen is
    rendered: notifications about the wallet's own setup used to land on the
    first screen and turn its buttons into old buttons.
    """
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123
    subscribe = setup_common_start_mocks.ctx.notification_service.subscribe
    screens_when_subscribed = record_screen_when_subscribed(mock_telegram, subscribe)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(user_id, "/start")
        )

    # Verify registration called, with the language picked from Telegram
    setup_common_start_mocks.register_uc.execute.assert_called_once()
    register_kwargs = setup_common_start_mocks.register_uc.execute.await_args.kwargs
    assert register_kwargs["language"] == "en"
    # Verify encryption called (once for secret, once for seed)
    assert setup_common_start_mocks.ctx.encryption_service.encrypt.call_count == 2
    # Verify the freshly registered wallet was provisioned on-chain
    mock_provision.assert_awaited_once()
    provision_kwargs = mock_provision.await_args.kwargs
    assert provision_kwargs["user_id"] == user_id
    assert provision_kwargs["public_key"] == register_kwargs["public_key"]
    assert provision_kwargs["secret_key"].startswith("S")
    # Freshly generated key cannot exist on-chain: no existence probe under lock.
    assert provision_kwargs["account_exists"] is False
    # Provisioning itself must not talk to the notifier
    assert "notification_service" not in provision_kwargs

    # The main screen replaced the language picker
    all_texts = get_all_texts(mock_telegram)
    assert "your_balance" in all_texts
    assert "Choose language" not in all_texts

    # Subscribed exactly once, and only with the main screen already on top
    subscribe.assert_awaited_once_with(register_kwargs["public_key"])
    assert len(screens_when_subscribed) == 1
    assert "your_balance" in screens_when_subscribed[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language_code, expected_language",
    [
        ("uk", "ua"),  # Telegram's code for Ukrainian; the bot ships ua.json
        ("ru", "ru"),
        ("pt-BR", "en"),  # language subtag only, unsupported → English
        (None, "en"),
    ],
)
async def test_cmd_start_new_user_takes_language_from_telegram_code(
    mock_telegram,
    router_app_context,
    setup_common_start_mocks,
    language_code,
    expected_language,
):
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch("routers.common_start.ensure_provisioned", AsyncMock()),
    ):
        await dp.feed_update(
            router_app_context.bot,
            create_start_update_with_language(123, language_code),
        )

    register_kwargs = setup_common_start_mocks.register_uc.execute.await_args.kwargs
    assert register_kwargs["language"] == expected_language


@pytest.mark.asyncio
async def test_cmd_start_new_user_legacy_row_without_language_stores_picked_language(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """A user row without language is not a new user.

    RegisterUser leaves the existing row untouched, so /start must store the
    picked language itself; otherwise every /start lands in this branch again
    and the user is never subscribed or shown a language.
    """
    setup_common_start_mocks.user_repo.update_lang = AsyncMock()

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch("routers.common_start.check_user_id", AsyncMock(return_value=True)),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_start_update_with_language(123, "ru")
        )

    setup_common_start_mocks.user_repo.update_lang.assert_awaited_once_with(123, "ru")
    # Never fund a throwaway account for an existing wallet
    mock_provision.assert_not_awaited()
    setup_common_start_mocks.ctx.notification_service.subscribe.assert_not_awaited()
    assert "your_balance" in get_all_texts(mock_telegram)


class _NoUserDbPool:
    """`LocalizationService` reads a user's language from the DB once. On the
    first /start the user has no row yet, which the service treats as `en`."""

    @asynccontextmanager
    async def get_session(self):
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        session = MagicMock()
        session.execute = AsyncMock(return_value=result)
        yield session


@pytest.mark.asyncio
async def test_cmd_start_new_user_first_screen_uses_picked_language(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """A new user is not in the DB yet: the localization middleware caches `en`
    before the handler runs and `DbSessionMiddleware` pins it in the FSM for
    every following update. The language picked from `language_code` must reach
    both, otherwise the main screen and the whole session stay in English.
    """
    real_l10n = LocalizationService(db_pool=_NoUserDbPool())
    langs_path = os.path.join(os.path.dirname(__file__), "..", "..", "langs")
    await real_l10n.load_languages(langs_path)
    router_app_context.localization_service = real_l10n

    dp = router_app_context.dispatcher
    # Same outer middleware as in start.py: caches "en" before the handler runs
    dp.message.middleware(LocalizationMiddleware(real_l10n))
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    # What DbSessionMiddleware leaves in the FSM before the handler runs
    state_key = StorageKey(bot_id=router_app_context.bot.id, chat_id=123, user_id=123)
    await dp.storage.update_data(state_key, {"user_lang": "en"})

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch("routers.common_start.ensure_provisioned", AsyncMock()),
    ):
        await dp.feed_update(
            router_app_context.bot, create_start_update_with_language(123, "ru")
        )

    # The very first screen is already in the picked language
    all_texts = get_all_texts(mock_telegram)
    assert real_l10n.lang_dict["ru"]["your_balance"] in all_texts
    # Both places the next update reads the language from hold it too
    assert real_l10n.get_user_language(123) == "ru"
    assert (await dp.storage.get_data(state_key))["user_lang"] == "ru"


@pytest.mark.asyncio
async def test_cmd_start_new_user_warns_when_provisioning_fails(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """/start must report a failed activation but keep the registered wallet."""
    from infrastructure.services.free_wallet_provisioning import (
        WalletProvisioningError,
    )

    # The real main screen renders below: the error must be a separate message,
    # not a tracked UI message that the main screen immediately overwrites.

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch(
            "routers.common_start.ensure_provisioned",
            AsyncMock(
                side_effect=WalletProvisioningError(
                    "submit_create_account", RuntimeError("tx_bad_seq")
                )
            ),
        ),
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(user_id, "/start")
        )

    # Registration is committed before provisioning, wallet must not be dropped
    setup_common_start_mocks.register_uc.execute.assert_called_once()
    setup_common_start_mocks.captured_session.commit.assert_awaited()

    all_texts = get_all_texts(mock_telegram)
    assert "wallet_create_error" in all_texts
    assert "Choose language" not in all_texts
    # The user still gets a screen with buttons instead of a dead end.
    assert "your_balance" in all_texts

    # The warning must survive as its own sent message, not as an edited screen.
    error_messages = [
        record
        for record in mock_telegram
        if "wallet_create_error" in record["data"].get("text", "")
    ]
    assert error_messages, "wallet_create_error was never sent"
    assert all(record["method"] == "sendMessage" for record in error_messages)

    # A DB-only wallet is never subscribed to the notifier.
    setup_common_start_mocks.ctx.notification_service.subscribe.assert_not_awaited()

    # Operator is alerted with the failing step
    admin_messages = [
        record
        for record in mock_telegram
        if record["method"] == "sendMessage"
        and str(record["data"].get("chat_id")) == str(router_app_context.admin_id)
    ]
    assert admin_messages, "admin was not alerted"
    assert "submit_create_account" in admin_messages[0]["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_start_existing_free_wallet_retries_missing_account(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Existing free wallet without on-chain account is provisioned on /start."""
    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value="SECRET"
    )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        return_value=None
    )

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_provision.assert_awaited_once()
    assert (
        mock_provision.await_args.kwargs["public_key"]
        == "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
    )
    assert mock_provision.await_args.kwargs["secret_key"] == "SECRET"
    # The repaired wallet is subscribed to the notifier, after the main screen.
    subscribe = setup_common_start_mocks.ctx.notification_service.subscribe
    subscribe.assert_awaited_once_with(
        "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
    )


@pytest.mark.asyncio
async def test_cmd_start_existing_free_wallet_retries_missing_trustlines(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Account exists but trustline creation failed earlier: provision again."""
    from core.constants import MTL_ASSET

    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value="SECRET"
    )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        return_value={
            "account_id": "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI",
            "balances": [
                {"asset_type": "native", "balance": "5.0"},
                {
                    "asset_type": "credit_alphanum4",
                    "asset_code": MTL_ASSET.code,
                    "asset_issuer": MTL_ASSET.issuer,
                    "balance": "0.0",
                },
            ],
        }
    )

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_provision.assert_awaited_once()
    kwargs = mock_provision.await_args.kwargs
    assert kwargs["account_exists"] is True
    passed_codes = [asset.code for asset in kwargs["assets"]]
    # MTL trustline is already present and must not be resubmitted.
    assert "MTL" not in passed_codes
    assert len(passed_codes) == 3
    # The repaired wallet is subscribed to the notifier, after the main screen.
    subscribe = setup_common_start_mocks.ctx.notification_service.subscribe
    subscribe.assert_awaited_once_with(
        "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
    )


@pytest.mark.asyncio
async def test_cmd_start_retry_skips_provisioning_when_secret_decrypt_fails(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Undecryptable wallet must never be funded with the master wallet."""
    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value=None
    )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        return_value=None
    )

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()) as mock_balance,
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_provision.assert_not_awaited()
    mock_balance.assert_awaited_once()
    # An undecryptable wallet was never activated: nothing to subscribe.
    setup_common_start_mocks.ctx.notification_service.subscribe.assert_not_awaited()


@pytest.mark.asyncio
async def test_cmd_start_new_user_releases_db_connection_before_provisioning(
    mock_telegram, mock_session, router_app_context, setup_common_start_mocks
):
    """Registration flow: the pool connection goes back before the lock queue.

    The master wallet read opens a transaction on the handler session; without
    the commit it stays checked out through the lock wait and every Horizon
    request of `ensure_provisioned`.
    """
    events: list[str] = []
    mock_session.commit.side_effect = lambda: events.append("commit")
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value="MASTER_SECRET"
    )

    mock_lock = MagicMock()
    mock_lock.__aenter__ = AsyncMock(side_effect=lambda: events.append("lock"))
    mock_lock.__aexit__ = AsyncMock()

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context, mock_session))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value=None)),
        patch("routers.common_start.new_wallet_lock", mock_lock),
        patch(
            "routers.common_start.ensure_provisioned",
            AsyncMock(side_effect=lambda **kwargs: events.append("provision")),
        ) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    # Registration commit, master wallet read commit, then lock and provisioning
    # with no DB access of its own. Later commits (main screen, username sync)
    # may follow.
    assert events[:4] == ["commit", "commit", "lock", "provision"]
    assert mock_provision.await_args.kwargs["master_wallet"] == MasterWallet(
        public_key=setup_common_start_mocks.wallet.public_key,
        secret="MASTER_SECRET",
    )
    assert "wallet_repository" not in mock_provision.await_args.kwargs


@pytest.mark.asyncio
async def test_cmd_start_retry_releases_db_connection_before_horizon_and_lock(
    mock_telegram, mock_session, router_app_context, setup_common_start_mocks
):
    """Retry flow: commit precedes the Horizon probe, the lock wait and provisioning."""
    events: list[str] = []
    mock_session.commit.side_effect = lambda: events.append("commit")
    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value="SECRET"
    )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        side_effect=lambda public_key: events.append("horizon")
    )

    mock_lock = MagicMock()
    mock_lock.__aenter__ = AsyncMock(side_effect=lambda: events.append("lock"))
    mock_lock.__aexit__ = AsyncMock()

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context, mock_session))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()),
        patch("routers.common_start.new_wallet_lock", mock_lock),
        patch(
            "routers.common_start.ensure_provisioned",
            AsyncMock(side_effect=lambda **kwargs: events.append("provision")),
        ) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    assert events.index("commit") < events.index("horizon")
    assert events.index("horizon") < events.index("lock") < events.index("provision")
    assert mock_provision.await_args.kwargs["account_exists"] is False
    assert mock_provision.await_args.kwargs["master_wallet"] == MasterWallet(
        public_key=setup_common_start_mocks.wallet.public_key,
        secret="SECRET",
    )


@pytest.mark.asyncio
async def test_notify_admin_swallows_telegram_errors(router_app_context):
    """Broken Telegram delivery must not raise from the alert helper."""
    from routers.common_start import _notify_admin_provisioning_failed
    from infrastructure.services.free_wallet_provisioning import (
        WalletProvisioningError,
    )

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock(side_effect=RuntimeError("chat not found"))
    router_app_context.bot = fake_bot

    await _notify_admin_provisioning_failed(
        123,
        "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI",
        WalletProvisioningError("submit_create_account", RuntimeError("tx_bad_seq")),
        router_app_context,
    )

    fake_bot.send_message.assert_awaited_once()
    assert fake_bot.send_message.await_args.kwargs["parse_mode"] is None


@pytest.mark.asyncio
async def test_notify_admin_truncates_huge_error(router_app_context):
    from routers.common_start import _notify_admin_provisioning_failed
    from infrastructure.services.free_wallet_provisioning import (
        WalletProvisioningError,
    )

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock()
    router_app_context.bot = fake_bot

    await _notify_admin_provisioning_failed(
        123,
        "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI",
        WalletProvisioningError("submit_create_account", RuntimeError("x" * 20000)),
        router_app_context,
    )

    sent_text = fake_bot.send_message.await_args.args[1]
    assert len(sent_text) < 4096


@pytest.mark.asyncio
async def test_cmd_start_existing_free_wallet_with_trustlines_is_not_reprovisioned(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Fully provisioned free wallet must not be touched on /start."""
    from core.constants import EURMTL_ASSET, MTL_ASSET, SATSMTL_ASSET, USDM_ASSET

    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    balances = [{"asset_type": "native", "balance": "5.0"}]
    for asset in (MTL_ASSET, EURMTL_ASSET, SATSMTL_ASSET, USDM_ASSET):
        balances.append(
            {
                "asset_type": "credit_alphanum12",
                "asset_code": asset.code,
                "asset_issuer": asset.issuer,
                "balance": "0.0",
            }
        )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        return_value={"account_id": "G", "balances": balances}
    )

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_provision.assert_not_awaited()
    # Nothing was activated on-chain: no notifier subscription.
    setup_common_start_mocks.ctx.notification_service.subscribe.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "secret_key, use_pin",
    [("TON", 0), ("ENC_SECRET", 1), ("ENC_SECRET", 2), ("ENC_SECRET", 10)],
)
async def test_cmd_start_skips_provisioning_for_non_free_wallets(
    mock_telegram,
    router_app_context,
    setup_common_start_mocks,
    secret_key,
    use_pin,
):
    """TON, PIN, password and read-only wallets must never be reprovisioned."""
    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = use_pin
    setup_common_start_mocks.wallet.secret_key = secret_key

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()),
        patch("routers.common_start.ensure_provisioned", AsyncMock()) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_provision.assert_not_awaited()


@pytest.mark.asyncio
async def test_cmd_start_retry_failure_does_not_block_balance_screen(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """A failed repair attempt must not break the main screen."""
    from infrastructure.services.free_wallet_provisioning import (
        WalletProvisioningError,
    )

    setup_common_start_mocks.wallet.is_free = True
    setup_common_start_mocks.wallet.use_pin = 0
    setup_common_start_mocks.wallet.secret_key = "ENC_SECRET"
    setup_common_start_mocks.ctx.encryption_service.decrypt = MagicMock(
        return_value="SECRET"
    )
    setup_common_start_mocks.ctx.stellar_service.get_account_details = AsyncMock(
        return_value=None
    )

    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    with (
        patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")),
        patch("routers.common_start.cmd_show_balance", AsyncMock()) as mock_balance,
        patch(
            "routers.common_start.ensure_provisioned",
            AsyncMock(
                side_effect=WalletProvisioningError(
                    "trustline_MTL", RuntimeError("timeout")
                )
            ),
        ),
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    mock_balance.assert_awaited_once()
    # A failed repair activated nothing: no notifier subscription.
    setup_common_start_mocks.ctx.notification_service.subscribe.assert_not_awaited()


@pytest.mark.asyncio
async def test_cmd_start_sign_flow(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Test /start sign_... flow: should transition to signing."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123

    with (
        patch("routers.common_start.check_user_id", AsyncMock(return_value=True)),
        patch("routers.common_start.cmd_check_xdr", AsyncMock()) as mock_check,
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(user_id, "/start sign_12345")
        )

    mock_check.assert_called_once()


@pytest.mark.asyncio
async def test_start_sign_command_starts_notification_hold_after_activating_fsm(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    dp = router_app_context.dispatcher
    coordinator = MagicMock(touch=AsyncMock(), complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.message.middleware(NotificationActivityMiddleware())
    dp.include_router(start_router)
    user_id = 123

    async def activate_signing_flow(_session, _url, _user_id, state, *, app_context):
        await state.set_state("Signing:awaiting_confirmation")

    with (
        patch("routers.common_start.check_user_id", AsyncMock(return_value=True)),
        patch("routers.common_start.cmd_check_xdr", side_effect=activate_signing_flow),
    ):
        await dp.feed_update(
            router_app_context.bot, create_message_update(user_id, "/start sign_12345")
        )

    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    assert await dp.storage.get_state(state_key) == "Signing:awaiting_confirmation"
    coordinator.touch.assert_awaited_once_with(user_id)


@pytest.mark.asyncio
async def test_plain_start_completes_notification_flow_without_touching_hold(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    dp = router_app_context.dispatcher
    coordinator = MagicMock(touch=AsyncMock(), complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.message.middleware(NotificationActivityMiddleware())
    dp.include_router(start_router)

    with patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )

    coordinator.touch.assert_not_awaited()
    coordinator.complete_flow.assert_awaited_once_with(123)


@pytest.mark.asyncio
async def test_cb_return_to_main(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Test clicking 'Return' button: should show balance."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    await dp.feed_update(router_app_context.bot, create_callback_update(123, "Return"))

    req = get_latest_msg(mock_telegram)
    assert "your_balance" in req["data"]["text"]


@pytest.mark.asyncio
async def test_start_and_return_complete_notification_flow(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Terminal navigation releases queued blockchain notifications immediately."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)
    coordinator = MagicMock(complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator

    with patch("routers.common_start.check_user_lang", AsyncMock(return_value="en")):
        await dp.feed_update(
            router_app_context.bot, create_message_update(123, "/start")
        )
    await dp.feed_update(router_app_context.bot, create_callback_update(123, "Return"))

    assert coordinator.complete_flow.await_count == 2


@pytest.mark.asyncio
async def test_delete_return_renders_main_menu_before_flushing_notifications(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)
    coordinator = MagicMock(complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator

    async def deliver_queued_notification(user_id):
        await router_app_context.bot.send_message(
            user_id, "queued blockchain notification"
        )

    coordinator.complete_flow.side_effect = deliver_queued_notification
    await dp.feed_update(
        router_app_context.bot, create_callback_update(123, "DeleteReturn")
    )

    terminal_texts = [
        request["data"]["text"]
        for request in mock_telegram
        if request["method"] in ("sendMessage", "editMessageText")
    ]
    assert "your_balance" in terminal_texts[-2]
    assert terminal_texts[-1] == "queued blockchain notification"


@pytest.mark.asyncio
async def test_cmd_donate_start(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Test /donate command."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123
    await dp.feed_update(
        router_app_context.bot, create_message_update(user_id, "/donate")
    )

    req = get_latest_msg(mock_telegram)
    assert "Choose how much you want to send" in req["data"]["text"]

    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    assert await dp.storage.get_state(state_key) == SettingState.send_donate_sum


@pytest.mark.asyncio
async def test_cb_set_limit_toggle(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """OffLimits callback must persist can_5000 through UpdateUserProfile.

    The mock repo keeps the state on the helper object: update() applies and
    get_by_id() re-reads it, mimicking a second DB read after the toggle.
    """
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    mocks = setup_common_start_mocks
    user_id = 123
    mocks.user.can_5000 = 0

    mocks.update_profile_uc.execute = AsyncMock(
        side_effect=UpdateUserProfile(mocks.user_repo).execute
    )

    # 1. Toggle ON: use case writes through the repo
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "OffLimits")
    )
    assert mocks.user.can_5000 == 1
    sent = get_latest_msg(mock_telegram)["data"]["reply_markup"]
    assert '"callback_data": "OffLimits"' in sent
    assert '"callback_data": "Return"' in sent

    # 2. Fresh read still shows the persisted value (limit disabled)
    await dp.feed_update(
        router_app_context.bot,
        create_callback_update(user_id, "SetLimit", update_id=2),
    )
    assert get_latest_msg(mock_telegram)["data"]["text"] == "limits"

    # 3. Toggle OFF
    await dp.feed_update(
        router_app_context.bot,
        create_callback_update(user_id, "OffLimits", update_id=3),
    )
    assert mocks.user.can_5000 == 0
    sent = get_latest_msg(mock_telegram)["data"]["reply_markup"]
    assert '"callback_data": "OffLimits"' in sent

    # 4. Use case wrote through the repository exactly once per toggle
    assert mocks.user_repo.update.await_count == 2


@pytest.mark.asyncio
async def test_cmd_refresh_balances(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """
    Test Refresh button: should reset cache, show balance, AND COMMIT.
    Commit is crucial to persist the cache reset and any balance updates.

    Note: May call commit twice:
    1. Once in cmd_refresh (always)
    2. Once in check_update_username (if username changed)
    """
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    await dp.feed_update(router_app_context.bot, create_callback_update(123, "Refresh"))

    setup_common_start_mocks.wallet_repo.reset_balance_cache.assert_not_called()
    setup_common_start_mocks.balance_uc.execute.assert_awaited_once_with(
        user_id=123, force_refresh=True
    )

    # Verify session.commit() was called at least once (may be twice if username updated)
    assert setup_common_start_mocks.captured_session is not None
    assert setup_common_start_mocks.captured_session.commit.call_count >= 1, (
        "commit should be called at least once"
    )

    texts = get_all_texts(mock_telegram)
    assert "your_balance" in texts


@pytest.mark.asyncio
async def test_cq_show_more_toggle(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Test ShowMoreToggle callback."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    # Initial: False
    await dp.storage.update_data(state_key, {"show_more": False})

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "ShowMoreToggle")
    )

    data = await dp.storage.get_data(state_key)
    assert data["show_more"] is True

    # Verify message was edited (editMessageText)
    req = get_latest_msg(mock_telegram)
    assert req["method"] == "editMessageText"


@pytest.mark.asyncio
async def test_delete_all_does_not_pretend_to_delete(
    mock_telegram, router_app_context, setup_common_start_mocks
):
    """Legacy /delete_all must be honest: it deletes nothing."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(start_router)

    await dp.feed_update(
        bot=router_app_context.bot,
        update=create_message_update(123, "/delete_all"),
        app_context=router_app_context,
    )

    texts = get_all_texts(mock_telegram)
    assert "Nothing was deleted" in texts
    assert "/start" in texts
    # No registration/wallet side effects.
    setup_common_start_mocks.register_uc.execute.assert_not_called()
