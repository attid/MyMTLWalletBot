import base64

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from aiogram.fsm.storage.base import StorageKey
from loguru import logger
from stellar_sdk import Keypair

from infrastructure.services.free_wallet_provisioning import (
    FREE_WALLET_ASSETS,
    MasterWallet,
)

from routers.add_wallet import (
    router as add_wallet_router,
    StateAddWallet,
)
from routers.sign import PinState
from tests.conftest import (
    RouterTestMiddleware,
    create_callback_update,
    create_message_update,
)
from core.interfaces.repositories import IWalletRepository, IUserRepository
from core.use_cases.wallet.add_wallet import AddWallet
from core.use_cases.wallet.get_balance import GetWalletBalance
from core.interfaces.services import IWalletSecretService, ITonService
from core.domain.entities import User, Wallet


@pytest.fixture(autouse=True)
def cleanup_router():
    """Ensure router is detached after each test."""
    yield
    if add_wallet_router.parent_router:
        add_wallet_router._parent_router = None


@pytest.fixture
def setup_add_wallet_mocks(router_app_context, mock_horizon):
    """
    Common mock setup for add_wallet router tests.
    """

    class AddWalletMockHelper:
        def __init__(self, ctx):
            self.ctx = ctx
            self._setup_defaults()

        def _setup_defaults(self):
            # Wallet Repo
            self.wallet_repo = MagicMock(spec=IWalletRepository)
            self.wallet_repo.count_free_wallets = AsyncMock(return_value=0)

            # Master wallet mock
            self.master_wallet = MagicMock(spec=Wallet)
            self.master_wallet.public_key = (
                "GAXLST7ZHHXGQGIIRJYICL4PRDFB4Q7KVL65HX6BN6DELPYOJEHZSPSG"
            )
            self.master_wallet.secret_key = "ENC_MASTER"
            self.master_wallet.is_free = False
            self.wallet_repo.get_default_wallet = AsyncMock(
                return_value=self.master_wallet
            )
            self.wallet_repo.get_info = AsyncMock(return_value="[Info]")
            self.ctx.repository_factory.get_wallet_repository.return_value = (
                self.wallet_repo
            )

            # Use Cases
            self.add_wallet_uc = MagicMock(spec=AddWallet)
            self.add_wallet_uc.execute = AsyncMock()
            self.ctx.use_case_factory.create_add_wallet.return_value = (
                self.add_wallet_uc
            )
            self.change_password_uc = MagicMock()
            self.change_password_uc.execute = AsyncMock(return_value=True)
            self.ctx.use_case_factory.create_change_wallet_password.return_value = (
                self.change_password_uc
            )

            # User Repo (for cmd_show_balance)
            self.user_repo = MagicMock(spec=IUserRepository)
            self.user_repo.get_by_id = AsyncMock(
                return_value=MagicMock(spec=User, lang="en")
            )
            self.ctx.repository_factory.get_user_repository.return_value = (
                self.user_repo
            )

            # Configure mock_horizon for master wallet
            mock_horizon.set_account(self.master_wallet.public_key)

            # Encryption
            self.ctx.encryption_service.encrypt = MagicMock(return_value="ENCRYPTED")
            self.ctx.encryption_service.decrypt = MagicMock(
                return_value="SCQHF2OMGXMLV2P5MW4PWL7C7VDJUXKVQFAFC73VNGQN7R2KEXNTWWUV"
            )  # Valid secret for GAXL...

            # TON Service
            self.ctx.ton_service = MagicMock(spec=ITonService)
            self.ctx.ton_service.generate_wallet = MagicMock(
                return_value=(
                    MagicMock(address=MagicMock(to_str=lambda **kwargs: "TON_ADDR")),
                    ["w1", "w2"],
                )
            )

            # Balance Use Case (for cmd_show_balance)
            self.balance_uc = MagicMock(spec=GetWalletBalance)
            self.balance_uc.execute = AsyncMock(return_value=[])
            self.ctx.use_case_factory.create_get_wallet_balance.return_value = (
                self.balance_uc
            )

            # Secret Service (for cmd_show_balance)
            self.secret_service = MagicMock(spec=IWalletSecretService)
            self.secret_service.is_ton_wallet = AsyncMock(
                return_value=False
            )  # Must be AsyncMock!
            self.ctx.use_case_factory.create_wallet_secret_service.return_value = (
                self.secret_service
            )

            # Notification Service
            from infrastructure.services.notification_service import NotificationService

            self.ctx.notification_service = MagicMock(spec=NotificationService)
            self.ctx.notification_service.subscribe = AsyncMock()

    return AddWalletMockHelper(router_app_context)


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


@pytest.mark.asyncio
async def test_cmd_add_new_menu(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Test clicking AddNew: should show options."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    await dp.feed_update(router_app_context.bot, create_callback_update(123, "AddNew"))

    req = get_latest_msg(mock_telegram)
    assert req is not None
    assert "create_msg" in req["data"]["text"]
    assert "AddWalletNewKey" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_add_wallet_have_key_flow(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Test adding wallet with existing secret key."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    # 1. Click Have Key
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "AddWalletHaveKey")
    )
    assert await dp.storage.get_state(state_key) == StateAddWallet.sending_private

    # 2. Send Secret (Valid format required for SDK)
    valid_secret = Keypair.random().secret
    await dp.feed_update(
        router_app_context.bot,
        create_message_update(user_id, valid_secret, update_id=2, message_id=2),
    )

    # Verify UC call
    setup_add_wallet_mocks.add_wallet_uc.execute.assert_called_once()

    # Should ask for protection type
    req = get_latest_msg(mock_telegram)
    assert "choose_protect" in req["data"]["text"]


@pytest.mark.asyncio
async def test_add_wallet_have_key_expert_mode_uses_supplied_wallet_address(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Expert mode should store the supplied wallet address, not signer address."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "AddWalletHaveKey")
    )

    signer_secret = "SCQHF2OMGXMLV2P5MW4PWL7C7VDJUXKVQFAFC73VNGQN7R2KEXNTWWUV"
    wallet_public_key = "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
    await dp.feed_update(
        router_app_context.bot,
        create_message_update(
            user_id,
            f"{signer_secret} {wallet_public_key}",
            update_id=2,
            message_id=2,
        ),
    )

    setup_add_wallet_mocks.add_wallet_uc.execute.assert_called_once()
    call_kwargs = setup_add_wallet_mocks.add_wallet_uc.execute.call_args.kwargs
    assert call_kwargs["public_key"] == wallet_public_key
    assert call_kwargs["secret_key"] == "ENCRYPTED"
    setup_add_wallet_mocks.ctx.notification_service.subscribe.assert_awaited_once_with(
        wallet_public_key
    )


@pytest.mark.asyncio
async def test_add_wallet_have_key_pin_prompt_does_not_reuse_key_prompt(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """PIN setup after key import should not display the private-key prompt."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    router_app_context.stellar_service.get_user_account = AsyncMock(
        return_value=MagicMock(
            account=MagicMock(
                account_id="GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
            )
        )
    )
    await dp.storage.set_data(state_key, {"user_lang": "en"})

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "AddWalletHaveKey")
    )
    valid_secret = Keypair.random().secret
    await dp.feed_update(
        router_app_context.bot,
        create_message_update(user_id, valid_secret, update_id=2, message_id=2),
    )
    await dp.feed_update(
        router_app_context.bot,
        create_callback_update(user_id, "PIN", update_id=3, message_id=3),
    )

    assert await dp.storage.get_state(state_key) == PinState.set_pin
    req = get_latest_msg(mock_telegram)
    if req is None:
        raise AssertionError("Expected PIN prompt message")
    assert "send_key" not in req["data"]["text"]
    assert "private key" not in req["data"]["text"].lower()


@pytest.mark.asyncio
async def test_add_wallet_new_key_flow(
    mock_telegram, mock_horizon, router_app_context, setup_add_wallet_mocks
):
    """Test creating a NEW free Stellar wallet."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123

    # Use MagicMock for lock
    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 0
    mock_lock.__aenter__ = AsyncMock()
    mock_lock.__aexit__ = AsyncMock()

    with patch("routers.add_wallet.new_wallet_lock", mock_lock):
        await dp.feed_update(
            router_app_context.bot, create_callback_update(user_id, "AddWalletNewKey")
        )

    # Verify UC call
    setup_add_wallet_mocks.add_wallet_uc.execute.assert_called_once()

    # Verify funding transactions were sent to mock_horizon
    tx_reqs = mock_horizon.get_requests("transactions")
    assert len(tx_reqs) >= 1

    # Success message
    all_texts = get_all_texts(mock_telegram)
    assert "send_good" in all_texts


@pytest.mark.asyncio
async def test_add_wallet_new_key_subscribes_to_notifier_after_success_screen(
    mock_telegram, mock_horizon, router_app_context, setup_add_wallet_mocks
):
    """The wallet is activated with two transactions and subscribed only once
    the success screen is on top: a subscription made during provisioning lets
    the notifier report the wallet's own setup on top of that screen."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 0
    mock_lock.__aenter__ = AsyncMock()
    mock_lock.__aexit__ = AsyncMock()

    screens_when_subscribed: list[str] = []
    subscribe = setup_add_wallet_mocks.ctx.notification_service.subscribe

    def _subscribe(public_key):
        latest = get_latest_msg(mock_telegram)
        screens_when_subscribed.append(latest["data"]["text"] if latest else "")

    subscribe.side_effect = _subscribe

    with patch("routers.add_wallet.new_wallet_lock", mock_lock):
        await dp.feed_update(
            router_app_context.bot, create_callback_update(123, "AddWalletNewKey")
        )

    created_public_key = setup_add_wallet_mocks.add_wallet_uc.execute.call_args.kwargs[
        "public_key"
    ]
    subscribe.assert_awaited_once_with(created_public_key)
    assert len(screens_when_subscribed) == 1
    assert "send_good" in screens_when_subscribed[0]

    # create_account, then ONE transaction: its source is the new wallet itself
    # and it carries every project asset with its issuer. Each change_trust
    # operation names its issuer once, so the issuers occur once per operation.
    transaction_requests = mock_horizon.get_requests("transactions")
    assert len(transaction_requests) == 2
    trustlines_xdr = base64.b64decode(transaction_requests[1]["data"]["tx"])
    assert (
        Keypair.from_public_key(created_public_key).raw_public_key() in trustlines_xdr
    )
    issuer_keys = {
        Keypair.from_public_key(asset.issuer).raw_public_key()
        for asset in FREE_WALLET_ASSETS
    }
    assert sum(trustlines_xdr.count(key) for key in issuer_keys) == len(
        FREE_WALLET_ASSETS
    )
    for asset in FREE_WALLET_ASSETS:
        assert asset.code.encode() in trustlines_xdr


@pytest.mark.asyncio
async def test_add_wallet_new_key_does_not_subscribe_when_provisioning_fails(
    mock_telegram, mock_horizon, router_app_context, setup_add_wallet_mocks
):
    """A wallet that stayed DB-only must never reach the notifier."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 0
    mock_lock.__aenter__ = AsyncMock()
    # A truthy __aexit__ result would swallow the provisioning error, which is
    # exactly what this test is about.
    mock_lock.__aexit__ = AsyncMock(return_value=None)
    mock_horizon.set_transaction_response(successful=False, error="tx_bad_seq")

    with patch("routers.add_wallet.new_wallet_lock", mock_lock):
        await dp.feed_update(
            router_app_context.bot, create_callback_update(123, "AddWalletNewKey")
        )

    setup_add_wallet_mocks.ctx.notification_service.subscribe.assert_not_awaited()
    assert "send_good" not in get_all_texts(mock_telegram)


@pytest.mark.asyncio
async def test_add_wallet_new_key_logs_creation_steps(
    mock_telegram, mock_horizon, router_app_context, setup_add_wallet_mocks
):
    """New Stellar wallet creation should leave enough step logs to diagnose gaps."""
    log_messages = []
    sink_id = logger.add(
        lambda message: log_messages.append(message.record["message"]),
        level="INFO",
    )
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 0
    mock_lock.__aenter__ = AsyncMock()
    mock_lock.__aexit__ = AsyncMock()

    try:
        with patch("routers.add_wallet.new_wallet_lock", mock_lock):
            await dp.feed_update(
                router_app_context.bot,
                create_callback_update(123, "AddWalletNewKey"),
            )
    finally:
        logger.remove(sink_id)

    assert any("wallet_create_start" in msg for msg in log_messages)
    assert any("wallet_db_committed" in msg for msg in log_messages)
    assert any("wallet_notification_subscribed" in msg for msg in log_messages)
    assert any("wallet_stellar_account_created" in msg for msg in log_messages)
    assert any("wallet_trustlines_created" in msg for msg in log_messages)
    assert any("wallet_create_completed" in msg for msg in log_messages)


@pytest.mark.asyncio
async def test_add_wallet_new_key_retries_create_account_with_rebuild(
    mock_telegram, mock_horizon, router_app_context, setup_add_wallet_mocks
):
    """Create-account submit should be retried with a freshly rebuilt transaction."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 0
    mock_lock.__aenter__ = AsyncMock()
    mock_lock.__aexit__ = AsyncMock()
    mock_horizon.set_transaction_response(successful=False, error="tx_bad_seq")

    with patch("routers.add_wallet.new_wallet_lock", mock_lock):
        await dp.feed_update(
            router_app_context.bot,
            create_callback_update(123, "AddWalletNewKey"),
        )

    transaction_requests = mock_horizon.get_requests("transactions")
    master_loads = [
        request
        for request in mock_horizon.get_requests("accounts")
        if request["account_id"] == setup_add_wallet_mocks.master_wallet.public_key
    ]
    assert len(transaction_requests) == 3
    assert len(master_loads) == 3


@pytest.mark.asyncio
async def test_add_wallet_new_key_releases_db_connection_before_lock_and_provisioning(
    mock_telegram, mock_session, router_app_context, setup_add_wallet_mocks
):
    """The pool connection must go back before the lock queue and Horizon.

    `count_free_wallets` and the master wallet read open a transaction on the
    handler session. Without the commit it stays checked out through the queue
    wait and every provisioning request (minutes when Horizon degrades).
    """
    events: list[str] = []
    mock_session.commit.side_effect = lambda: events.append("commit")

    mock_lock = MagicMock()
    mock_lock.waiting_count.return_value = 2
    mock_lock.__aenter__ = AsyncMock(side_effect=lambda: events.append("lock"))
    mock_lock.__aexit__ = AsyncMock()

    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context, mock_session))
    dp.include_router(add_wallet_router)

    with (
        patch("routers.add_wallet.new_wallet_lock", mock_lock),
        patch(
            "routers.add_wallet.ensure_provisioned",
            AsyncMock(side_effect=lambda **kwargs: events.append("provision")),
        ) as mock_provision,
    ):
        await dp.feed_update(
            router_app_context.bot,
            create_callback_update(123, "AddWalletNewKey"),
        )

    # Reads (free-wallet count, master wallet) are committed before the queue
    # wait; the only later commit is the wallet INSERT.
    assert events == ["commit", "lock", "commit", "provision"]
    master = mock_provision.await_args.kwargs["master_wallet"]
    assert master == MasterWallet(
        public_key=setup_add_wallet_mocks.master_wallet.public_key,
        secret=setup_add_wallet_mocks.ctx.encryption_service.decrypt.return_value,
    )
    assert "wallet_repository" not in mock_provision.await_args.kwargs
    assert "your position in the queue is 2" in get_all_texts(mock_telegram)


@pytest.mark.asyncio
async def test_add_wallet_read_only_flow(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Test adding a Read-Only wallet."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    # 1. Click RO
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "AddWalletReadOnly")
    )
    assert await dp.storage.get_state(state_key) == StateAddWallet.sending_public

    # 2. Send Public Key
    await dp.feed_update(
        router_app_context.bot,
        create_message_update(user_id, "GPUBLIC", update_id=2, message_id=2),
    )

    # Verify UC call
    setup_add_wallet_mocks.add_wallet_uc.execute.assert_called_once()

    # Should show balance
    all_texts = get_all_texts(mock_telegram)
    assert "your_balance" in all_texts


@pytest.mark.asyncio
async def test_add_wallet_read_only_error_without_msg_does_not_crash(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Read-only add errors should not assume an FSM prompt message exists."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "AddWalletReadOnly")
    )
    setup_add_wallet_mocks.add_wallet_uc.execute.side_effect = RuntimeError(
        "duplicate defaults"
    )

    await dp.feed_update(
        router_app_context.bot,
        create_message_update(user_id, "GPUBLIC", update_id=2, message_id=2),
    )

    req = get_latest_msg(mock_telegram)
    assert req is not None
    assert "bad_key" in req["data"]["text"]


@pytest.mark.asyncio
async def test_add_ton_wallet_flow(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Test creating a new TON wallet."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    await dp.feed_update(
        router_app_context.bot, create_callback_update(123, "AddTonWallet")
    )

    # Verify TON gen
    router_app_context.ton_service.generate_wallet.assert_called_once()

    # Verify UC call
    setup_add_wallet_mocks.add_wallet_uc.execute.assert_called_once()

    req = get_latest_msg(mock_telegram)
    assert "send_good" in req["data"]["text"]


@pytest.mark.asyncio
async def test_add_wallet_no_password_persists_pin_type_zero(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Selecting NoPassword should persist wallet protection type as 0."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "NoPassword")
    )

    setup_add_wallet_mocks.change_password_uc.execute.assert_called_once_with(
        user_id=user_id,
        old_pin=str(user_id),
        new_pin=str(user_id),
        pin_type=0,
    )
    assert setup_add_wallet_mocks.change_password_uc.execute.await_count == 1


@pytest.mark.asyncio
async def test_add_wallet_password_sets_password_state(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Selecting Password should move flow to password setup state."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "Password")
    )

    assert await dp.storage.get_state(state_key) == PinState.ask_password_set
    data = await dp.storage.get_data(state_key)
    assert data.get("pin_type") == 2

    req = get_latest_msg(mock_telegram)
    if req is None:
        raise AssertionError("Expected send message for password prompt")
    assert "send_password" in req["data"]["text"]


@pytest.mark.asyncio
async def test_add_wallet_pin_sets_pin_state(
    mock_telegram, router_app_context, setup_add_wallet_mocks
):
    """Selecting PIN should move flow to PIN setup state."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(add_wallet_router)

    user_id = 123
    state_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    router_app_context.stellar_service.get_user_account = AsyncMock(
        return_value=MagicMock(
            account=MagicMock(
                account_id="GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
            )
        )
    )
    await dp.storage.set_data(state_key, {"user_lang": "en"})

    await dp.feed_update(router_app_context.bot, create_callback_update(user_id, "PIN"))

    assert await dp.storage.get_state(state_key) == PinState.set_pin
    data = await dp.storage.get_data(state_key)
    assert data.get("pin_type") == 1
